import http from 'node:http'
import crypto from 'node:crypto'
import { DEFAULTS, SERVICE_NAME, VERSION } from './constants.mjs'
import {
  InputError,
  evalPage,
  fetchPage,
  getCdpInfo,
  launchBrowser,
  pdfPage,
  runAutomation,
  screenshotPage,
} from './browser.mjs'

class HttpError extends Error {
  constructor(status, message) {
    super(message)
    this.name = 'HttpError'
    this.status = status
  }
}

function tokensEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false
  const left = Buffer.from(a)
  const right = Buffer.from(b)
  return left.length === right.length && crypto.timingSafeEqual(left, right)
}

function createLimiter(maxConcurrency, maxQueue) {
  let active = 0
  const queue = []
  const next = () => {
    while (active < maxConcurrency && queue.length > 0) {
      const task = queue.shift()
      task()
    }
  }
  return {
    run(fn) {
      return new Promise((resolve, reject) => {
        const start = async () => {
          active += 1
          try {
            resolve(await fn())
          } catch (err) {
            reject(err)
          } finally {
            active -= 1
            next()
          }
        }
        if (active < maxConcurrency) {
          void start()
          return
        }
        if (queue.length >= maxQueue) {
          reject(new HttpError(429, `浏览器并发已满（active=${active}, queued=${queue.length}）`))
          return
        }
        queue.push(start)
      })
    },
    stats() {
      return { active, queued: queue.length, maxConcurrency, maxQueue }
    },
  }
}

function sendJson(res, status, data, extraHeaders = {}) {
  const body = Buffer.from(JSON.stringify(data), 'utf8')
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': body.length,
    ...extraHeaders,
  })
  res.end(body)
}

function sendBuffer(res, status, buffer, contentType, extraHeaders = {}) {
  res.writeHead(status, {
    'Content-Type': contentType,
    'Content-Length': buffer.length,
    ...extraHeaders,
  })
  res.end(buffer)
}

function readBody(req, maxBytes) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let size = 0
    req.on('data', (chunk) => {
      size += chunk.length
      if (size > maxBytes) {
        reject(new HttpError(413, `请求体超过 ${maxBytes} 字节`))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => resolve(Buffer.concat(chunks)))
    req.on('error', (err) => reject(err))
  })
}

async function readJson(req, maxBytes) {
  const raw = await readBody(req, maxBytes)
  if (raw.length === 0) return {}
  try {
    const parsed = JSON.parse(raw.toString('utf8'))
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new InputError('请求体应为 JSON 对象')
    }
    return parsed
  } catch (err) {
    if (err instanceof InputError) throw err
    throw new InputError(`请求体不是合法 JSON：${err.message}`)
  }
}

function getRequestToken(req, url) {
  const auth = req.headers.authorization
  if (typeof auth === 'string' && auth.toLowerCase().startsWith('bearer ')) {
    return auth.slice(7).trim()
  }
  const headerToken = req.headers['x-api-token']
  if (typeof headerToken === 'string' && headerToken.trim()) return headerToken.trim()
  return url.searchParams.get('token') || null
}

function statusForError(err) {
  if (err instanceof HttpError) return err.status
  if (err instanceof InputError) return 400
  if (err?.status === 400 || err?.status === 413 || err?.status === 429) return err.status
  if (err?.name === 'TimeoutError' || /Timeout \d+ms exceeded/i.test(err?.message || '')) return 504
  if (/net::ERR_|ERR_NAME_NOT_RESOLVED|ERR_CONNECTION_REFUSED/i.test(err?.message || '')) return 502
  return 500
}

export async function startHeadlessServer(options = {}) {
  const host = options.host || DEFAULTS.httpHost
  const requestedPort = options.port == null ? DEFAULTS.httpPort : Number(options.port)
  const cdpPort = options.cdpPort === undefined ? DEFAULTS.cdpPort : Number(options.cdpPort)
  const token = String(options.token ?? process.env.GT_BROWSER_TOKEN ?? '')
  const maxConcurrency = Number(options.maxConcurrency || DEFAULTS.maxConcurrency)
  const maxQueue = Number(options.maxQueue || DEFAULTS.maxQueue)
  const maxBodyBytes = Number(options.maxBodyBytes || DEFAULTS.maxBodyBytes)
  const allowFile = Boolean(options.allowFile)
  const quiet = Boolean(options.quiet)
  const log = (...args) => { if (!quiet) console.log(...args) }

  const browser = await launchBrowser({
    cdpPort: Number.isFinite(cdpPort) && cdpPort > 0 ? cdpPort : 0,
    noSandbox: Boolean(options.noSandbox),
    executablePath: options.executablePath,
  })
  let cdpInfo = null
  try {
    cdpInfo = cdpPort > 0 ? await getCdpInfo(cdpPort) : null
  } catch (err) {
    await browser.close().catch(() => {})
    throw err
  }
  const browserVersion = browser.version()
  const startedAt = Date.now()
  const limiter = createLimiter(Math.max(1, maxConcurrency), Math.max(1, maxQueue))

  const handle = async (req, res) => {
    const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`)
    const corsHeaders = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-API-Token',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    }
    if (req.method === 'OPTIONS') {
      res.writeHead(204, corsHeaders)
      res.end()
      return
    }
    if (token) {
      const supplied = getRequestToken(req, url)
      if (!tokensEqual(supplied || '', token)) {
        sendJson(res, 401, { ok: false, error: '未授权：缺少或错误的 token' }, corsHeaders)
        return
      }
    }

    const route = `${req.method} ${url.pathname}`
    if (route === 'GET /health') {
      sendJson(res, 200, {
        ok: true,
        service: SERVICE_NAME,
        version: VERSION,
        uptimeMs: Date.now() - startedAt,
        browser: { version: browserVersion, headless: true },
        cdp: cdpInfo,
        concurrency: limiter.stats(),
      }, corsHeaders)
      return
    }
    if (route === 'GET /v1/cdp') {
      sendJson(res, 200, { ok: true, cdp: cdpInfo }, corsHeaders)
      return
    }

    const body = req.method === 'POST' ? await readJson(req, maxBodyBytes) : {}
    const opts = { ...body, allowFile: allowFile || Boolean(body.allowFile) }

    if (route === 'POST /v1/fetch') {
      const result = await fetchPage(browser, opts)
      sendJson(res, 200, { ok: true, ...result }, corsHeaders)
      return
    }
    if (route === 'POST /v1/eval') {
      const result = await evalPage(browser, opts)
      sendJson(res, 200, { ok: true, ...result }, corsHeaders)
      return
    }
    if (route === 'POST /v1/run') {
      const result = await runAutomation(browser, opts)
      sendJson(res, 200, { ok: true, ...result }, corsHeaders)
      return
    }
    if (route === 'POST /v1/screenshot') {
      const result = await screenshotPage(browser, opts)
      if (body.base64 === true) {
        sendJson(res, 200, {
          ok: true,
          mime: result.mime,
          bytes: result.buffer.length,
          base64: result.buffer.toString('base64'),
          url: result.url,
          title: result.title,
        }, corsHeaders)
        return
      }
      sendBuffer(res, 200, result.buffer, result.mime, {
        ...corsHeaders,
        'X-Page-Url': encodeURIComponent(result.url),
        'X-Page-Title': encodeURIComponent(result.title),
      })
      return
    }
    if (route === 'POST /v1/pdf') {
      const result = await pdfPage(browser, opts)
      if (body.base64 === true) {
        sendJson(res, 200, {
          ok: true,
          mime: result.mime,
          bytes: result.buffer.length,
          base64: result.buffer.toString('base64'),
          url: result.url,
          title: result.title,
        }, corsHeaders)
        return
      }
      sendBuffer(res, 200, result.buffer, result.mime, {
        ...corsHeaders,
        'X-Page-Url': encodeURIComponent(result.url),
        'X-Page-Title': encodeURIComponent(result.title),
      })
      return
    }
    sendJson(res, 404, {
      ok: false,
      error: `未知接口：${route}`,
      endpoints: ['GET /health', 'GET /v1/cdp', 'POST /v1/fetch', 'POST /v1/eval', 'POST /v1/run', 'POST /v1/screenshot', 'POST /v1/pdf'],
    }, corsHeaders)
  }

  const server = http.createServer((req, res) => {
    limiter.run(() => handle(req, res)).catch((err) => {
      const status = statusForError(err)
      if (!res.headersSent) {
        sendJson(res, status, { ok: false, error: err?.message || String(err) }, {
          'Access-Control-Allow-Origin': '*',
        })
      } else {
        res.end()
      }
      if (!quiet) console.error(`[${status}] ${req.method} ${req.url}: ${err?.message || err}`)
    })
  })

  await new Promise((resolve, reject) => {
    const onError = (err) => reject(err)
    server.once('error', onError)
    server.listen(requestedPort, host, () => {
      server.off('error', onError)
      resolve()
    })
  })
  const actualPort = server.address().port
  const displayHost = host === '0.0.0.0' || host === '::' ? '127.0.0.1' : host
  const baseUrl = `http://${displayHost}:${actualPort}`
  log(`[gt-headless-browser] HTTP API: ${baseUrl}`)
  if (cdpInfo) log(`[gt-headless-browser] CDP:      ${cdpInfo.http}${cdpInfo.ws ? ` (ws: ${cdpInfo.ws})` : ''}`)
  else log('[gt-headless-browser] CDP:      disabled')

  let closing = false
  const close = async () => {
    if (closing) return
    closing = true
    await new Promise((resolve) => {
      server.close(() => resolve())
      server.closeAllConnections?.()
    })
    await browser.close().catch(() => {})
  }

  return {
    server,
    port: actualPort,
    url: baseUrl,
    host,
    cdp: cdpInfo,
    browser,
    token,
    close,
  }
}
