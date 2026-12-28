#!/usr/bin/env node
import fs from 'node:fs/promises'
import path from 'node:path'
import { parseArgs } from 'node:util'
import { DEFAULTS, SERVICE_NAME, VERSION } from './constants.mjs'
import {
  InputError,
  fetchPage,
  launchBrowser,
  pdfPage,
  runAutomation,
  screenshotPage,
  writeFileEnsured,
} from './browser.mjs'
import { startHeadlessServer } from './server.mjs'

const HELP = `
${SERVICE_NAME} ${VERSION} — 无头浏览器（Chromium + Playwright，始终不显示浏览器窗口）

用法：
  gt-headless fetch <url> [选项]             抓取页面 HTML / 文本 / 链接
  gt-headless screenshot <url> <out.png>     页面截图
  gt-headless pdf <url> <out.pdf>            页面导出 PDF
  gt-headless run <script.json>              执行 JSON 自动化脚本
  gt-headless serve [选项]                   启动 HTTP API + CDP 服务

fetch 选项：
  --dump all|html|text|links   抓取内容，默认 all
  --selector <css>             额外提取匹配元素
  --wait <ms>                  页面加载后等待
  --wait-for-selector <css>    等待元素出现
  --wait-until <type>          load | domcontentloaded | networkidle | commit
  --width <px> --height <px>   视口，默认 1440x900
  --screenshot <file>          同时保存截图
  --pdf <file>                 同时保存 PDF
  --output <file>              结果 JSON 写入文件
  --timeout <ms>               超时，默认 30000
  --proxy <url>                代理，如 http://127.0.0.1:7897
  --allow-file                 允许 file:// URL

screenshot 选项：
  --full-page                  截整页
  --selector <css>             只截某个元素
  --type png|jpeg              默认 png
  --quality <0-100>            jpeg 质量
  --wait <ms> --wait-for-selector <css> --width <px> --height <px>

pdf 选项：
  --format <A4|Letter|...>     默认 A4
  --landscape                  横向
  --print-background           打印背景（默认开启）
  --wait <ms>

run 脚本格式：
  {
    "url": "https://example.com",
    "width": 1440,
    "height": 900,
    "steps": [
      { "action": "fill", "selector": "#q", "value": "hello" },
      { "action": "click", "selector": "#go" },
      { "action": "waitForSelector", "selector": "#result" },
      { "action": "eval", "expression": "document.title" },
      { "action": "screenshot", "path": "out/result.png" }
    ]
  }
  支持的 action：goto / wait / waitForSelector / click / fill / type / press /
  selectOption / eval / textContent / content / title / screenshot / pdf

serve 选项：
  --port <port>                HTTP 端口，默认 3100
  --host <host>                默认 127.0.0.1
  --cdp-port <port>            CDP 端口，默认 9222；0 表示关闭 CDP
  --token <token>              API 鉴权 token（也可用 GT_BROWSER_TOKEN）
  --max-concurrency <n>        并发数，默认 4
  --allow-file                 允许 file:// URL
  --no-sandbox                 容器内使用（Linux）
  --quiet                      减少日志

示例：
  node src/cli.mjs fetch https://example.com --dump text --wait 500
  node src/cli.mjs screenshot https://example.com out/example.png --full-page
  node src/cli.mjs pdf https://example.com out/example.pdf
  node src/cli.mjs run examples/automation.json
  node src/cli.mjs serve --port 3100 --cdp-port 9222
`.trim()

function printHelp() {
  console.log(HELP)
}

function numberOrUndefined(value) {
  if (value == null || value === '') return undefined
  const n = Number(value)
  return Number.isFinite(n) ? n : undefined
}

function buildViewport(values) {
  const width = numberOrUndefined(values.width)
  const height = numberOrUndefined(values.height)
  if (width == null && height == null) return undefined
  return {
    width: width ?? DEFAULTS.viewport.width,
    height: height ?? DEFAULTS.viewport.height,
  }
}

function commonPageOptions(values) {
  return {
    waitMs: numberOrUndefined(values.wait),
    waitForSelector: values['wait-for-selector'] || undefined,
    waitUntil: values['wait-until'] || undefined,
    timeoutMs: numberOrUndefined(values.timeout),
    viewport: buildViewport(values),
    proxy: values.proxy || undefined,
    allowFile: Boolean(values['allow-file']),
  }
}

async function runWithBrowser(values, fn) {
  const browser = await launchBrowser({ cdpPort: 0, noSandbox: Boolean(values['no-sandbox']) })
  try {
    return await fn(browser)
  } finally {
    await browser.close().catch(() => {})
  }
}

async function writeJsonIfRequested(outputPath, data) {
  if (outputPath) {
    const absolute = await writeFileEnsured(outputPath, `${JSON.stringify(data, null, 2)}\n`)
    return absolute
  }
  return null
}

async function main() {
  const parsed = parseArgs({
    allowPositionals: true,
    options: {
      help: { type: 'boolean', short: 'h' },
      version: { type: 'boolean', short: 'v' },
      dump: { type: 'string', default: 'all' },
      selector: { type: 'string' },
      wait: { type: 'string' },
      'wait-for-selector': { type: 'string' },
      'wait-until': { type: 'string' },
      width: { type: 'string' },
      height: { type: 'string' },
      timeout: { type: 'string' },
      screenshot: { type: 'string' },
      pdf: { type: 'string' },
      output: { type: 'string' },
      'full-page': { type: 'boolean' },
      type: { type: 'string' },
      quality: { type: 'string' },
      format: { type: 'string' },
      'print-background': { type: 'boolean' },
      landscape: { type: 'boolean' },
      proxy: { type: 'string' },
      'allow-file': { type: 'boolean' },
      'no-sandbox': { type: 'boolean' },
      port: { type: 'string' },
      host: { type: 'string' },
      'cdp-port': { type: 'string' },
      token: { type: 'string' },
      'max-concurrency': { type: 'string' },
      quiet: { type: 'boolean' },
    },
  })
  const { values, positionals } = parsed
  if (values.version) {
    console.log(VERSION)
    return
  }
  if (values.help || positionals.length === 0 || positionals[0] === 'help') {
    printHelp()
    return
  }

  const command = positionals[0]
  const args = positionals.slice(1)

  if (command === 'serve') {
    const port = numberOrUndefined(values.port) ?? DEFAULTS.httpPort
    const cdpPort = numberOrUndefined(values['cdp-port']) ?? DEFAULTS.cdpPort
    const instance = await startHeadlessServer({
      port,
      host: values.host || DEFAULTS.httpHost,
      cdpPort,
      token: values.token || process.env.GT_BROWSER_TOKEN || '',
      maxConcurrency: numberOrUndefined(values['max-concurrency']) ?? DEFAULTS.maxConcurrency,
      allowFile: Boolean(values['allow-file']),
      noSandbox: Boolean(values['no-sandbox']),
      quiet: Boolean(values.quiet),
    })
    const shutdown = async () => {
      await instance.close().catch(() => {})
      process.exit(0)
    }
    process.on('SIGINT', shutdown)
    process.on('SIGTERM', shutdown)
    console.log(`[gt-headless-browser] 已启动，Ctrl+C 退出`)
    return
  }

  if (command === 'fetch') {
    const url = args[0]
    if (!url) throw new InputError('fetch 需要 url')
    const opts = {
      ...commonPageOptions(values),
      url,
      dump: values.dump || 'all',
      selector: values.selector || undefined,
      screenshotPath: values.screenshot || undefined,
      pdfPath: values.pdf || undefined,
      fullPage: Boolean(values['full-page']),
      type: values.type || 'png',
      quality: numberOrUndefined(values.quality),
    }
    const result = await runWithBrowser(values, (browser) => fetchPage(browser, opts))
    const output = { ok: true, ...result }
    const saved = await writeJsonIfRequested(values.output, output)
    if (saved) console.log(JSON.stringify({ ok: true, output: saved }, null, 2))
    else console.log(JSON.stringify(output, null, 2))
    return
  }

  if (command === 'screenshot') {
    const url = args[0]
    const out = args[1]
    if (!url || !out) throw new InputError('screenshot 需要 <url> <out.png>')
    const opts = {
      ...commonPageOptions(values),
      url,
      selector: values.selector || undefined,
      fullPage: Boolean(values['full-page']),
      type: values.type || 'png',
      quality: numberOrUndefined(values.quality),
    }
    const result = await runWithBrowser(values, (browser) => screenshotPage(browser, opts))
    const savedTo = await writeFileEnsured(out, result.buffer)
    console.log(JSON.stringify({
      ok: true,
      path: savedTo,
      bytes: result.buffer.length,
      mime: result.mime,
      url: result.url,
      title: result.title,
    }, null, 2))
    return
  }

  if (command === 'pdf') {
    const url = args[0]
    const out = args[1]
    if (!url || !out) throw new InputError('pdf 需要 <url> <out.pdf>')
    const opts = {
      ...commonPageOptions(values),
      url,
      format: values.format || 'A4',
      landscape: Boolean(values.landscape),
      printBackground: values['print-background'] !== false,
    }
    const result = await runWithBrowser(values, (browser) => pdfPage(browser, opts))
    const savedTo = await writeFileEnsured(out, result.buffer)
    console.log(JSON.stringify({
      ok: true,
      path: savedTo,
      bytes: result.buffer.length,
      mime: result.mime,
      url: result.url,
      title: result.title,
    }, null, 2))
    return
  }

  if (command === 'run') {
    const scriptPath = args[0]
    if (!scriptPath) throw new InputError('run 需要 <script.json>')
    const absoluteScript = path.resolve(scriptPath)
    let script
    try {
      script = JSON.parse(await fs.readFile(absoluteScript, 'utf8'))
    } catch (err) {
      throw new InputError(`读取脚本失败：${err.message}`)
    }
    if (!script || typeof script !== 'object' || Array.isArray(script)) {
      throw new InputError('脚本内容应为 JSON 对象')
    }
    const opts = {
      ...script,
      timeoutMs: script.timeoutMs ?? numberOrUndefined(values.timeout),
      viewport: script.viewport ?? buildViewport(values),
      proxy: script.proxy ?? values.proxy,
      allowFile: Boolean(script.allowFile) || Boolean(values['allow-file']),
    }
    const result = await runWithBrowser(values, (browser) => runAutomation(browser, opts))
    const output = { ok: true, script: absoluteScript, ...result }
    const saved = await writeJsonIfRequested(values.output, output)
    if (saved) console.log(JSON.stringify({ ok: true, output: saved }, null, 2))
    else console.log(JSON.stringify(output, null, 2))
    return
  }

  throw new InputError(`未知命令：${command}（可用：fetch / screenshot / pdf / run / serve）`)
}

main().catch((err) => {
  if (err instanceof InputError) {
    console.error(`错误：${err.message}`)
  } else {
    console.error(`错误：${err?.message || err}`)
  }
  process.exitCode = 1
})
