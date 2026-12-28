import test from 'node:test'
import assert from 'node:assert/strict'
import http from 'node:http'
import net from 'node:net'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright-core'
import {
  fetchPage,
  launchBrowser,
  pdfPage,
  runAutomation,
  screenshotPage,
} from '../src/browser.mjs'
import { startHeadlessServer } from '../src/server.mjs'

const PAGE_HTML = `<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>无头浏览器测试</title></head>
<body>
  <h1 id="title">你好，无头浏览器</h1>
  <input id="name" />
  <button id="go" onclick="document.getElementById('out').textContent = 'Hello ' + document.getElementById('name').value">提交</button>
  <div id="out"></div>
  <a href="/hello">hello</a>
</body>
</html>`

function startFixture() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      if (req.url === '/page') {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
        res.end(PAGE_HTML)
        return
      }
      if (req.url === '/hello') {
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
        res.end(JSON.stringify({ hello: 'world' }))
        return
      }
      res.writeHead(404)
      res.end('not found')
    })
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, base: `http://127.0.0.1:${server.address().port}` })
    })
  })
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port
      server.close(() => resolve(port))
    })
  })
}

test('headless browser core: fetch / screenshot / pdf / automation', async (t) => {
  const fixture = await startFixture()
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), 'gt-headless-test-'))
  const browser = await launchBrowser({ cdpPort: 0 })
  t.after(async () => {
    await browser.close().catch(() => {})
    await new Promise((resolve) => fixture.server.close(resolve))
    await fs.rm(tmp, { recursive: true, force: true })
  })

  await t.test('fetch page', async () => {
    const result = await fetchPage(browser, {
      url: `${fixture.base}/page`,
      dump: 'all',
      selector: '#title',
    })
    assert.equal(result.status, 200)
    assert.equal(result.title, '无头浏览器测试')
    assert.match(result.text, /你好，无头浏览器/)
    assert.match(result.html, /<h1 id="title">/)
    assert.equal(result.links.length, 1)
    assert.equal(result.links[0].href, `${fixture.base}/hello`)
    assert.equal(result.selector.count, 1)
    assert.match(result.selector.items[0].text, /你好/)
  })

  await t.test('screenshot', async () => {
    const result = await screenshotPage(browser, {
      url: `${fixture.base}/page`,
      width: 1280,
      height: 720,
      fullPage: true,
    })
    assert.equal(result.mime, 'image/png')
    assert.ok(result.buffer.length > 1000)
    assert.deepEqual([...result.buffer.subarray(0, 4)], [0x89, 0x50, 0x4e, 0x47])
    assert.equal(result.title, '无头浏览器测试')
  })

  await t.test('pdf', async () => {
    const result = await pdfPage(browser, {
      url: `${fixture.base}/page`,
      format: 'A4',
    })
    assert.equal(result.mime, 'application/pdf')
    assert.ok(result.buffer.length > 1000)
    assert.equal(result.buffer.subarray(0, 4).toString(), '%PDF')
  })

  await t.test('automation steps', async () => {
    const shotPath = path.join(tmp, 'nested', 'result.png')
    const result = await runAutomation(browser, {
      url: `${fixture.base}/page`,
      width: 1280,
      height: 720,
      steps: [
        { action: 'fill', selector: '#name', value: '审计' },
        { action: 'click', selector: '#go' },
        { action: 'waitForSelector', selector: '#out', state: 'visible' },
        { action: 'textContent', selector: '#out' },
        { action: 'eval', expression: 'document.title' },
        { action: 'screenshot', path: shotPath },
      ],
    })
    const textStep = result.results.find((step) => step.action === 'textContent')
    const evalStep = result.results.find((step) => step.action === 'eval')
    const shotStep = result.results.find((step) => step.action === 'screenshot')
    assert.equal(textStep.text, 'Hello 审计')
    assert.equal(evalStep.result, '无头浏览器测试')
    assert.equal(shotStep.savedTo, shotPath)
    const stat = await fs.stat(shotPath)
    assert.ok(stat.size > 1000)
  })
})

test('HTTP API + CDP endpoint', async (t) => {
  const fixture = await startFixture()
  const cdpPort = await getFreePort()
  const instance = await startHeadlessServer({
    port: 0,
    host: '127.0.0.1',
    cdpPort,
    quiet: true,
  })
  t.after(async () => {
    await instance.close().catch(() => {})
    await new Promise((resolve) => fixture.server.close(resolve))
  })

  await t.test('health', async () => {
    const response = await fetch(`${instance.url}/health`)
    assert.equal(response.status, 200)
    const data = await response.json()
    assert.equal(data.ok, true)
    assert.equal(data.browser.headless, true)
    assert.equal(data.cdp.http, `http://127.0.0.1:${cdpPort}`)
    assert.match(data.cdp.ws || '', /^ws:\/\/127\.0\.0\.1:/)
  })

  await t.test('POST /v1/fetch', async () => {
    const response = await fetch(`${instance.url}/v1/fetch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: `${fixture.base}/page`, dump: 'text', selector: '#title' }),
    })
    assert.equal(response.status, 200)
    const data = await response.json()
    assert.equal(data.ok, true)
    assert.equal(data.title, '无头浏览器测试')
    assert.match(data.text, /你好/)
    assert.equal(data.selector.count, 1)
  })

  await t.test('POST /v1/screenshot returns png bytes', async () => {
    const response = await fetch(`${instance.url}/v1/screenshot`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: `${fixture.base}/page`, width: 1280, height: 720 }),
    })
    assert.equal(response.status, 200)
    assert.equal(response.headers.get('content-type'), 'image/png')
    const buffer = Buffer.from(await response.arrayBuffer())
    assert.ok(buffer.length > 1000)
    assert.deepEqual([...buffer.subarray(0, 4)], [0x89, 0x50, 0x4e, 0x47])
  })

  await t.test('POST /v1/run', async () => {
    const response = await fetch(`${instance.url}/v1/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: `${fixture.base}/page`,
        steps: [
          { action: 'fill', selector: '#name', value: 'API' },
          { action: 'click', selector: '#go' },
          { action: 'textContent', selector: '#out' },
          { action: 'eval', expression: 'document.title' },
        ],
      }),
    })
    assert.equal(response.status, 200)
    const data = await response.json()
    assert.equal(data.ok, true)
    assert.equal(data.results.find((step) => step.action === 'textContent').text, 'Hello API')
    assert.equal(data.results.find((step) => step.action === 'eval').result, '无头浏览器测试')
  })

  await t.test('CDP connectOverCDP works', async () => {
    const remote = await chromium.connectOverCDP(instance.cdp.http)
    try {
      const context = await remote.newContext()
      const page = await context.newPage()
      await page.goto(`${fixture.base}/page`, { waitUntil: 'load' })
      assert.equal(await page.title(), '无头浏览器测试')
      assert.match(await page.textContent('#title'), /你好/)
      await context.close()
    } finally {
      await remote.close().catch(() => {})
    }
  })
})

test('HTTP token auth', async (t) => {
  const instance = await startHeadlessServer({
    port: 0,
    host: '127.0.0.1',
    cdpPort: 0,
    token: 'test-token',
    quiet: true,
  })
  t.after(async () => {
    await instance.close().catch(() => {})
  })

  const denied = await fetch(`${instance.url}/health`)
  assert.equal(denied.status, 401)

  const allowed = await fetch(`${instance.url}/health`, {
    headers: { Authorization: 'Bearer test-token' },
  })
  assert.equal(allowed.status, 200)
  const data = await allowed.json()
  assert.equal(data.ok, true)
  assert.equal(data.cdp, null)
})
