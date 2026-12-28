import fs from 'node:fs/promises'
import path from 'node:path'
import { chromium } from 'playwright-core'
import { ACTIONS, DEFAULTS, WAIT_UNTIL } from './constants.mjs'

export class InputError extends Error {
  constructor(message) {
    super(message)
    this.name = 'InputError'
    this.status = 400
  }
}

export function clampInt(value, fallback, min, max) {
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.min(max, Math.max(min, Math.trunc(n)))
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export function normalizeTimeout(opts = {}) {
  return clampInt(opts.timeoutMs, DEFAULTS.timeoutMs, 100, DEFAULTS.maxTimeoutMs)
}

export function normalizeViewport(opts = {}) {
  const raw = opts.viewport && typeof opts.viewport === 'object' ? opts.viewport : opts
  const width = clampInt(raw.width, DEFAULTS.viewport.width, 100, 10_000)
  const height = clampInt(raw.height, DEFAULTS.viewport.height, 100, 10_000)
  return { width, height }
}

export function normalizeUrl(raw, { allowFile = false } = {}) {
  if (typeof raw !== 'string' || !raw.trim()) {
    throw new InputError('url 不能为空')
  }
  let url
  try {
    url = new URL(raw.trim())
  } catch {
    throw new InputError(`url 格式不正确：${raw}`)
  }
  const allowed = new Set(['http:', 'https:', 'data:', 'about:'])
  if (allowFile) allowed.add('file:')
  if (!allowed.has(url.protocol)) {
    throw new InputError(`不支持的 URL 协议：${url.protocol}（可用 http/https/data/about${allowFile ? '/file' : ''}）`)
  }
  return url.toString()
}

function normalizeProxy(proxy) {
  if (!proxy) return undefined
  if (typeof proxy === 'string') return { server: proxy }
  if (typeof proxy === 'object' && typeof proxy.server === 'string') {
    const out = { server: proxy.server }
    if (proxy.username) out.username = String(proxy.username)
    if (proxy.password) out.password = String(proxy.password)
    return out
  }
  throw new InputError('proxy 应为字符串或 { server, username?, password? }')
}

function normalizeHeaders(headers) {
  if (headers == null) return undefined
  if (typeof headers !== 'object' || Array.isArray(headers)) {
    throw new InputError('headers 应为对象')
  }
  const out = {}
  for (const [key, value] of Object.entries(headers)) {
    if (typeof key !== 'string' || !key.trim()) continue
    out[key] = String(value)
  }
  return out
}

function normalizeWaitUntil(value) {
  const waitUntil = value || 'load'
  if (!WAIT_UNTIL.has(waitUntil)) {
    throw new InputError(`waitUntil 只支持：${[...WAIT_UNTIL].join(', ')}`)
  }
  return waitUntil
}

export async function launchBrowser(options = {}) {
  const args = ['--disable-dev-shm-usage']
  if (options.noSandbox) {
    args.push('--no-sandbox', '--disable-setuid-sandbox')
  }
  const cdpPort = Number(options.cdpPort || 0)
  if (cdpPort > 0) {
    args.push(`--remote-debugging-port=${cdpPort}`)
    args.push('--remote-debugging-address=127.0.0.1')
  }
  if (options.headless === false) {
    throw new InputError('gt-headless-browser 只支持无头模式（不显示浏览器窗口）')
  }
  const browser = await chromium.launch({
    headless: true,
    executablePath: options.executablePath || undefined,
    args,
    timeout: clampInt(options.launchTimeoutMs, 60_000, 1000, 120_000),
  })
  return browser
}

export async function getCdpInfo(port) {
  if (!port) return null
  const base = `http://127.0.0.1:${port}`
  let lastError = null
  for (let i = 0; i < 80; i += 1) {
    try {
      const response = await fetch(`${base}/json/version`)
      if (response.ok) {
        const data = await response.json()
        return {
          http: base,
          ws: data.webSocketDebuggerUrl || null,
          browser: data.Browser || null,
          protocolVersion: data['Protocol-Version'] || null,
        }
      }
      lastError = new Error(`HTTP ${response.status}`)
    } catch (err) {
      lastError = err
    }
    await sleep(100)
  }
  throw new Error(`CDP 端点未就绪（${base}）：${lastError?.message || 'timeout'}`)
}

async function createContext(browser, opts = {}) {
  return browser.newContext({
    viewport: normalizeViewport(opts),
    ignoreHTTPSErrors: opts.ignoreHTTPSErrors !== false,
    locale: opts.locale ? String(opts.locale) : undefined,
    timezoneId: opts.timezoneId ? String(opts.timezoneId) : undefined,
    userAgent: opts.userAgent ? String(opts.userAgent) : undefined,
    proxy: normalizeProxy(opts.proxy),
    extraHTTPHeaders: normalizeHeaders(opts.headers),
    deviceScaleFactor: clampInt(opts.deviceScaleFactor, 1, 1, 4),
  })
}

async function preparePage(page, timeoutMs, opts = {}) {
  page.setDefaultTimeout(timeoutMs)
  page.setDefaultNavigationTimeout(timeoutMs)
  if (opts.autoDismissDialogs !== false) {
    page.on('dialog', (dialog) => {
      dialog.dismiss().catch(() => {})
    })
  }
}

export async function withPage(browser, opts, fn) {
  const timeoutMs = normalizeTimeout(opts)
  const context = await createContext(browser, opts)
  const page = await context.newPage()
  preparePage(page, timeoutMs, opts)
  try {
    return await fn(page, context)
  } finally {
    await context.close().catch(() => {})
  }
}

export async function gotoPage(page, rawUrl, opts = {}, allowFile = false) {
  const url = normalizeUrl(rawUrl, { allowFile })
  const timeout = normalizeTimeout(opts)
  const waitUntil = normalizeWaitUntil(opts.waitUntil)
  const response = await page.goto(url, { waitUntil, timeout })
  if (opts.waitMs != null) {
    await page.waitForTimeout(clampInt(opts.waitMs, 0, 0, DEFAULTS.maxWaitMs))
  }
  if (opts.waitForSelector) {
    await page.waitForSelector(String(opts.waitForSelector), { timeout })
  }
  return response
}

export async function extractPage(page, opts = {}) {
  const dumpRaw = opts.dump || 'all'
  if (typeof dumpRaw !== 'string') throw new InputError('dump 应为字符串：all / html / text / links')
  const dump = dumpRaw.trim().toLowerCase()
  const allowedDump = new Set(['all', 'html', 'text', 'links'])
  if (!allowedDump.has(dump)) throw new InputError('dump 只支持：all、html、text、links')
  const want = new Set(dump === 'all' ? ['html', 'text', 'links'] : [dump])
  const result = {
    url: page.url(),
    title: await page.title(),
  }
  if (want.has('html')) result.html = await page.content()
  if (want.has('text')) result.text = await page.evaluate(() => document.body?.innerText ?? '')
  if (want.has('links')) {
    result.links = await page.evaluate(() => Array.from(document.querySelectorAll('a[href]')).map((a) => ({
      text: (a.innerText || '').trim().slice(0, 500),
      href: a.href,
    })))
  }
  if (opts.selector != null) {
    const selector = String(opts.selector)
    if (!selector.trim()) throw new InputError('selector 不能为空')
    result.selector = await page.evaluate((sel) => {
      const nodes = Array.from(document.querySelectorAll(sel))
      return {
        selector: sel,
        count: nodes.length,
        items: nodes.slice(0, 200).map((node) => ({
          text: (node.innerText || '').trim().slice(0, 10_000),
          html: node.outerHTML.slice(0, 30_000),
          href: node.href || null,
        })),
      }
    }, selector)
  }
  return result
}

export async function captureScreenshot(page, opts = {}) {
  const type = String(opts.type || 'png').toLowerCase() === 'jpeg' || String(opts.type || '').toLowerCase() === 'jpg'
    ? 'jpeg'
    : 'png'
  const options = { type }
  if (type === 'jpeg') options.quality = clampInt(opts.quality, 80, 0, 100)
  if (opts.fullPage && !opts.selector) options.fullPage = true
  if (opts.omitBackground) options.omitBackground = true
  if (opts.animations === 'disabled') options.animations = 'disabled'
  if (opts.selector) {
    return page.locator(String(opts.selector)).first().screenshot(options)
  }
  return page.screenshot(options)
}

export async function capturePdf(page, opts = {}) {
  const options = {
    format: opts.format ? String(opts.format) : 'A4',
    printBackground: opts.printBackground !== false,
  }
  if (opts.landscape) options.landscape = true
  if (opts.preferCSSPageSize) options.preferCSSPageSize = true
  if (opts.margin && typeof opts.margin === 'object') {
    options.margin = {
      top: String(opts.margin.top ?? '0'),
      right: String(opts.margin.right ?? '0'),
      bottom: String(opts.margin.bottom ?? '0'),
      left: String(opts.margin.left ?? '0'),
    }
  }
  return page.pdf(options)
}

export async function writeFileEnsured(filePath, data) {
  const absolute = path.resolve(String(filePath))
  await fs.mkdir(path.dirname(absolute), { recursive: true })
  await fs.writeFile(absolute, data)
  return absolute
}

export async function fetchPage(browser, opts = {}) {
  if (opts.url == null) throw new InputError('缺少 url')
  return withPage(browser, opts, async (page) => {
    const response = await gotoPage(page, opts.url, opts, Boolean(opts.allowFile))
    const result = await extractPage(page, opts)
    result.status = response?.status() ?? null
    if (opts.screenshotPath) {
      const buffer = await captureScreenshot(page, opts)
      result.screenshotPath = await writeFileEnsured(opts.screenshotPath, buffer)
    }
    if (opts.pdfPath) {
      const buffer = await capturePdf(page, opts)
      result.pdfPath = await writeFileEnsured(opts.pdfPath, buffer)
    }
    return result
  })
}

export async function screenshotPage(browser, opts = {}) {
  if (opts.url == null) throw new InputError('缺少 url')
  return withPage(browser, opts, async (page) => {
    await gotoPage(page, opts.url, opts, Boolean(opts.allowFile))
    const buffer = await captureScreenshot(page, opts)
    const type = String(opts.type || 'png').toLowerCase() === 'jpeg' || String(opts.type || '').toLowerCase() === 'jpg'
      ? 'image/jpeg'
      : 'image/png'
    return {
      buffer,
      mime: type,
      url: page.url(),
      title: await page.title(),
    }
  })
}

export async function pdfPage(browser, opts = {}) {
  if (opts.url == null) throw new InputError('缺少 url')
  return withPage(browser, opts, async (page) => {
    await gotoPage(page, opts.url, opts, Boolean(opts.allowFile))
    const buffer = await capturePdf(page, opts)
    return {
      buffer,
      mime: 'application/pdf',
      url: page.url(),
      title: await page.title(),
    }
  })
}

export async function evalPage(browser, opts = {}) {
  if (typeof opts.expression !== 'string' || !opts.expression.trim()) {
    throw new InputError('缺少 expression')
  }
  return withPage(browser, opts, async (page) => {
    if (opts.url != null) await gotoPage(page, opts.url, opts, Boolean(opts.allowFile))
    const result = await page.evaluate(opts.expression)
    return {
      url: page.url(),
      title: await page.title(),
      result: result === undefined ? null : result,
    }
  })
}

function requireString(value, name, { allowEmpty = false } = {}) {
  if (typeof value !== 'string' || (!allowEmpty && !value.trim())) {
    throw new InputError(`${name} 应为非空字符串`)
  }
  return value
}

async function executeStep(page, step, defaultTimeoutMs, allowFile) {
  const action = step.action
  if (!ACTIONS.has(action)) {
    throw new InputError(`不支持的 action：${action}（支持：${[...ACTIONS].join(', ')}）`)
  }
  const timeout = clampInt(step.timeoutMs, defaultTimeoutMs, 100, DEFAULTS.maxTimeoutMs)
  switch (action) {
    case 'goto': {
      const response = await gotoPage(page, step.url, { ...step, timeoutMs: timeout }, allowFile)
      return { status: response?.status() ?? null, url: page.url() }
    }
    case 'wait': {
      const ms = clampInt(step.ms, 0, 0, DEFAULTS.maxWaitMs)
      await page.waitForTimeout(ms)
      return { waitedMs: ms }
    }
    case 'waitForSelector': {
      const selector = requireString(step.selector, 'selector')
      const state = step.state || 'visible'
      if (!['attached', 'detached', 'visible', 'hidden'].includes(state)) {
        throw new InputError('state 只支持 attached / detached / visible / hidden')
      }
      await page.waitForSelector(selector, { timeout, state })
      return { selector, state }
    }
    case 'click': {
      const selector = requireString(step.selector, 'selector')
      const button = step.button || 'left'
      if (!['left', 'right', 'middle'].includes(button)) throw new InputError('button 只支持 left / right / middle')
      await page.locator(selector).click({
        timeout,
        button,
        clickCount: clampInt(step.clickCount, 1, 1, 10),
      })
      return { selector }
    }
    case 'fill': {
      const selector = requireString(step.selector, 'selector')
      const value = step.value == null ? '' : String(step.value)
      await page.locator(selector).fill(value, { timeout })
      return { selector, value }
    }
    case 'type': {
      const selector = requireString(step.selector, 'selector')
      const text = step.text == null ? '' : String(step.text)
      await page.locator(selector).pressSequentially(text, {
        timeout,
        delay: clampInt(step.delayMs, 0, 0, 10_000),
      })
      return { selector, text }
    }
    case 'press': {
      const key = requireString(step.key, 'key')
      if (step.selector) {
        await page.locator(String(step.selector)).press(key, { timeout })
      } else {
        await page.keyboard.press(key)
      }
      return { key }
    }
    case 'selectOption': {
      const selector = requireString(step.selector, 'selector')
      const value = step.value
      if (value == null) throw new InputError('selectOption 缺少 value')
      await page.locator(selector).selectOption(value, { timeout })
      return { selector, value }
    }
    case 'eval': {
      const expression = requireString(step.expression, 'expression')
      const result = await page.evaluate(expression)
      return { result: result === undefined ? null : result }
    }
    case 'textContent': {
      const selector = requireString(step.selector, 'selector')
      const text = await page.locator(selector).first().textContent({ timeout })
      return { selector, text: text ?? '' }
    }
    case 'content': {
      if (step.selector) {
        const content = await page.locator(String(step.selector)).first().innerHTML({ timeout })
        return { selector: String(step.selector), content }
      }
      return { content: await page.content() }
    }
    case 'title':
      return { title: await page.title() }
    case 'screenshot': {
      const buffer = await captureScreenshot(page, step)
      const mime = String(step.type || 'png').toLowerCase() === 'jpeg' || String(step.type || '').toLowerCase() === 'jpg'
        ? 'image/jpeg'
        : 'image/png'
      const out = { mime, bytes: buffer.length }
      if (step.path) out.savedTo = await writeFileEnsured(step.path, buffer)
      if (step.base64 === true || !step.path) out.base64 = buffer.toString('base64')
      return out
    }
    case 'pdf': {
      const buffer = await capturePdf(page, step)
      const out = { mime: 'application/pdf', bytes: buffer.length }
      if (step.path) out.savedTo = await writeFileEnsured(step.path, buffer)
      if (step.base64 === true || !step.path) out.base64 = buffer.toString('base64')
      return out
    }
    default:
      throw new InputError(`不支持的 action：${action}`)
  }
}

export async function runAutomation(browser, opts = {}) {
  const steps = opts.steps == null ? [] : opts.steps
  if (!Array.isArray(steps)) throw new InputError('steps 应为数组')
  if (steps.length > DEFAULTS.maxSteps) throw new InputError(`steps 最多 ${DEFAULTS.maxSteps} 步`)
  if (opts.url == null && steps.length === 0) throw new InputError('缺少 url 或 steps')
  return withPage(browser, opts, async (page) => {
    const timeoutMs = normalizeTimeout(opts)
    const results = []
    if (opts.url != null) {
      const response = await gotoPage(page, opts.url, opts, Boolean(opts.allowFile))
      results.push({ index: -1, action: 'goto', status: response?.status() ?? null, url: page.url() })
    }
    for (let i = 0; i < steps.length; i += 1) {
      const step = steps[i]
      if (!step || typeof step !== 'object' || Array.isArray(step)) {
        throw new InputError(`steps[${i}] 应为对象`)
      }
      try {
        const result = await executeStep(page, step, timeoutMs, Boolean(opts.allowFile))
        results.push({ index: i, action: step.action, ...result })
      } catch (err) {
        if (err instanceof InputError) throw err
        const wrapped = new Error(`steps[${i}]（${step.action}）失败：${err?.message || err}`)
        wrapped.name = err?.name || 'Error'
        wrapped.stepIndex = i
        wrapped.action = step.action
        throw wrapped
      }
    }
    return {
      url: page.url(),
      title: await page.title(),
      results,
    }
  })
}
