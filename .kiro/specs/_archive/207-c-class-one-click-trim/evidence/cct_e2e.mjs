// C 类一键裁剪浏览器实测（spec c-class-one-click-trim 复盘补强），结果见同目录 browser-e2e-2026-12-15.md。
// 独立无头 Chromium（不与其他会话共用浏览器）。先给程序行 D2-6至D2-13 做一次「其他原因」粗裁，核对没有生效的 C 类裁剪时
// 已裁内容照常显示；再按默认执行 C 类一键裁剪 → 逐张恢复 D2-5 → 整批撤销，每步核对底稿页签、程序表、程序裁剪页与接口；
// 最后撤掉那次粗裁，项目复原。
// 用法：node .kiro/specs/c-class-one-click-trim/evidence/cct_e2e.mjs [BASE]   默认 BASE=http://127.0.0.1:3030
// 只写隔离测试项目【测试】C类一键裁剪实测（PID 见下）：开始前要求它没有 C 类裁剪记录、D 循环程序行全部执行，否则不动手。
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..')
const require = createRequire(path.join(ROOT, 'audit-platform/frontend/package.json'))
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:3030'
const PID = '58ffd3c2-973b-4713-bf7c-083b033e50af'
const WP_D2 = '12dfc02b-b182-45ca-b5ea-e9f153865aa9'
const COARSE_ROW = 'D2-6至D2-13'
const COARSE_REASON = '【实测】其他原因粗裁（脚本结束时恢复）'
const OUT = path.join(ROOT, 'tmp_c_trim_followup', 'e2e', new URL(BASE).host.replace(/[:.]/g, '_'))
fs.mkdirSync(OUT, { recursive: true })

const report = { base: BASE, startedAt: new Date().toISOString(), steps: [], console: [], pageErrors: [], failedRequests: [] }
function step(name, ok, detail = {}) {
  report.steps.push({ name, ok, detail })
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name} ${JSON.stringify(detail).slice(0, 500)}`)
}

// ── 接口（经前端开发服务器的 /api 代理，与页面同源）──
let TOKEN = ''
async function api(method, p, body) {
  const res = await fetch(`${BASE}${p}`, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}) },
  })
  const text = await res.text()
  let json = null
  try { json = JSON.parse(text) } catch { /* 非 JSON */ }
  return { status: res.status, data: json && typeof json === 'object' && 'data' in json ? json.data : json, text }
}
const cClassActive = async () => (await api('GET', `/api/projects/${PID}/c-class-trim/status`)).data?.active
async function rowStatus() {
  const r = await api('GET', `/api/projects/${PID}/procedures/D`)
  const rows = Array.isArray(r.data) ? r.data : (r.data?.procedures ?? [])
  return Object.fromEntries(rows.map((p) => [p.wp_code || p.procedure_code, p.status]))
}
async function coarseTrim(target) {
  const entries = [{ kind: 'scope', cycle: 'D', wp_index_code: COARSE_ROW, target_status: target,
    ...(target === 'not_applicable' ? { skip_reason: COARSE_REASON } : {}) }]
  const pv = await api('POST', `/api/projects/${PID}/procedure-trim/preview`, { entries })
  if (pv.status !== 200) return { status: pv.status, text: pv.text.slice(0, 300) }
  const ap = await api('POST', `/api/projects/${PID}/procedure-trim/apply`,
    { entries, preview_id: pv.data.preview_id, request_id: randomUUID() })
  return { status: ap.status, text: ap.text.slice(0, 300) }
}
async function revertCClassByApi() {
  const pv = await api('POST', `/api/projects/${PID}/c-class-trim/preview`, { trim_keys: [], reason: '' })
  if (pv.status !== 200 || pv.data.unchanged) return pv.status
  const ap = await api('POST', `/api/projects/${PID}/c-class-trim/apply`, { trim_keys: [], reason: '',
    plan_digest: pv.data.plan_digest, preview_id: pv.data.preview_id, request_id: randomUUID() })
  return ap.status
}

// ── 页面 ──
const browser = await chromium.launch({ headless: true })
const context = await browser.newContext({ viewport: { width: 1600, height: 900 }, locale: 'zh-CN' })
const page = await context.newPage()
page.on('console', (m) => {
  if (m.type() === 'error' || m.type() === 'warning') report.console.push({ type: m.type(), text: m.text().slice(0, 600) })
})
page.on('pageerror', (e) => report.pageErrors.push(String(e).slice(0, 600)))
page.on('requestfailed', (r) => report.failedRequests.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`))
page.on('response', (r) => {
  if (r.url().includes('/api/') && r.status() >= 400) report.failedRequests.push(`${r.request().method()} ${r.url()} -> ${r.status()}`)
})
async function shot(name) { await page.screenshot({ path: path.join(OUT, `${name}.png`) }) }
async function switchState(testId) {
  return page.evaluate((id) => {
    const el = document.querySelector(`[data-testid="${id}"]`)
    return el ? { checked: el.classList.contains('is-checked'), text: el.textContent.trim() } : null
  }, testId)
}
async function messagesAfter(fn, ms = 1500) {
  const seen = new Set()
  const poll = setInterval(async () => {
    try { for (const t of await page.$$eval('.el-message', (els) => els.map((e) => e.textContent.trim()))) seen.add(t) } catch {}
  }, 100)
  try { await fn() } finally {
    await page.waitForTimeout(ms)
    clearInterval(poll)
  }
  for (const t of await page.$$eval('.el-message', (els) => els.map((e) => e.textContent.trim()))) seen.add(t)
  return [...seen]
}

/** 底稿页签：可见页签名、是否带「已裁剪」样式，以及「已裁剪 N 张」开关。 */
async function workpaperTabs() {
  await page.goto(`${BASE}/projects/${PID}/workpapers/${WP_D2}/edit`)
  await page.waitForSelector('.gt-wp-renderer__sheet-tabs .gt-wp-renderer__tab-name', { timeout: 120000 })
  await page.waitForTimeout(800)
  const tabs = await page.$$eval('.gt-wp-renderer__sheet-tabs .gt-wp-renderer__tab-label', (els) => els.map((e) => ({
    name: e.querySelector('.gt-wp-renderer__tab-name')?.textContent.trim() || '', trimmed: e.classList.contains('is-trimmed') })))
  return { tabs, names: tabs.map((t) => t.name), trimmed: tabs.filter((t) => t.trimmed).map((t) => t.name),
    toggle: await switchState('wp-trimmed-toggle') }
}
const has = (names, code) => names.some((n) => n.endsWith(code) || n.includes(`${code}（`) || n.includes(`${code} `))

/** D2A 程序表：开关状态、表格可见行里有多少「随底稿表裁剪」的派生行。 */
async function programConsole() {
  await page.locator('.gt-wp-renderer__sheet-tabs .el-tabs__item', { hasText: 'D2A' }).first().click()
  await page.waitForSelector('.gt-a-program-console .el-table__body-wrapper tr.el-table__row', { timeout: 60000 })
  await page.waitForTimeout(800)
  const rows = await page.$$eval('.gt-a-program-console .el-table__body-wrapper tbody > tr.el-table__row',
    (els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')))
  return { rows: rows.length, derived: rows.filter((t) => t.includes('随底稿表裁剪')).length, toggle: await switchState('apc-show-trimmed') }
}

/** 程序裁剪页（D 循环）：表格可见的程序行文本与「显示已裁剪」开关。 */
async function procedurePage() {
  await page.goto(`${BASE}/projects/${PID}/procedures`)
  await page.waitForSelector('.gt-proc-table-wrap tr.el-table__row', { timeout: 90000 })
  await page.waitForFunction(() => !document.querySelector('.gt-proc-table-wrap .el-loading-mask:not([style*="display: none"])'),
    null, { timeout: 60000 })
  await page.waitForTimeout(600)
  const rows = await page.$$eval('.gt-proc-table-wrap .el-table__body-wrapper tbody > tr.el-table__row',
    (els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')))
  return { rows, shows: (code) => rows.some((t) => t.includes(code)), toggle: await switchState('pt-show-trimmed') }
}

async function openDialog() {
  await page.getByTestId('open-c-class-trim').click()
  await page.waitForSelector('[data-testid="cct-account-D2"]', { timeout: 60000 })
  await page.waitForTimeout(500)
}
const accountCodes = () => page.$$eval('button[data-testid^="cct-account-"]',
  (els) => els.map((e) => e.getAttribute('data-testid').replace('cct-account-', '')))
async function confirmBox(button) {
  const box = page.locator('.el-message-box').filter({ visible: true })
  await box.waitFor({ state: 'visible', timeout: 60000 })
  const text = (await box.innerText()).replace(/\s+/g, ' ')
  await box.getByRole('button', { name: button }).click()
  return text
}

let coarseApplied = false
try {
  // ── 准备：登录、确认项目处于初始状态、做一次其他原因粗裁 ──
  const login = await api('POST', '/api/auth/login', { username: 'admin', password: 'admin123' })
  TOKEN = login.data?.access_token || login.data?.token || ''
  const before = await rowStatus()
  const ready = TOKEN && (await cClassActive()) === false && Object.values(before).every((s) => s === 'execute')
  step('准备：项目没有 C 类裁剪、D 循环程序行全部执行', ready, { login: login.status, rows: Object.keys(before).length })
  if (!ready) throw new Error('测试项目不在初始状态，停止（不改数据）')
  const ct = await coarseTrim('not_applicable')
  coarseApplied = ct.status === 200
  step(`准备：程序行 ${COARSE_ROW} 按其他原因粗裁`, coarseApplied && (await rowStatus())[COARSE_ROW] === 'not_applicable', ct)

  await page.goto(`${BASE}/login`)
  await page.getByPlaceholder('用户名').fill('admin')
  await page.getByPlaceholder('密码').fill('admin123')
  await page.getByRole('button', { name: '登录' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 60000 })

  // ── 1. 没有生效的 C 类裁剪：已裁内容照常显示 ──
  let wp = await workpaperTabs()
  step('无 C 类裁剪：底稿页签照常列出已裁的表（划线），开关默认打开', has(wp.names, 'D2-7') && wp.trimmed.length > 0
    && wp.toggle?.checked === true, { trimmed: wp.trimmed, toggle: wp.toggle, tabs: wp.names.length })
  let pc = await programConsole()
  step('无 C 类裁剪：程序表照常列出不适用行，开关默认打开', pc.derived > 0 && pc.toggle?.checked === true, pc)
  await shot('01-no-c-class')
  let pp = await procedurePage()
  step('无 C 类裁剪：程序裁剪页照常列出已保存的裁剪行', pp.shows(COARSE_ROW) && pp.toggle?.checked === true,
    { toggle: pp.toggle, rows: pp.rows.length })

  // ── 2. 弹窗：只看已生成底稿的科目 ──
  await openDialog()
  const only = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="cct-only-generated"]')
    return el ? { text: el.textContent.trim(), checked: el.classList.contains('is-checked') } : null
  })
  const shownAccounts = await accountCodes()
  const hint = await page.evaluate(() => document.querySelector('[data-testid="cct-hidden-accounts"]')?.textContent.trim() || '')
  step('弹窗：默认只看已生成底稿的科目，说明其余科目同样执行', only?.checked === true && only.text.includes('（4）')
    && shownAccounts.join(',') === 'D1,D2,E1,K8' && /另有 85 个科目未生成底稿/.test(hint), { only, shownAccounts, hint })
  await page.locator('[data-testid="cct-only-generated"]').click()
  await page.waitForTimeout(400)
  const allAccounts = await accountCodes()
  await page.locator('[data-testid="cct-only-generated"]').click()
  await page.waitForTimeout(400)
  step('弹窗：取消勾选列出全部 89 个科目', allAccounts.length === 89 && (await accountCodes()).length === 4, { all: allAccounts.length })
  const d2Locked = await page.locator('[data-testid="cct-account-D2"]').click().then(() => page.waitForTimeout(400))
    .then(() => page.locator('.gt-cct__sheets').innerText())
  step(`弹窗：${COARSE_ROW} 管的表显示其他原因、不能改`, d2Locked.includes(`随程序行 ${COARSE_ROW} 裁剪`), {})
  await shot('02-dialog')

  // ── 3. 按默认执行 ──
  let box = ''
  const applyMsgs = await messagesAfter(async () => {
    await page.getByTestId('cct-apply').click()
    box = await confirmBox('确认执行')
  }, 4000)
  const active1 = await cClassActive()
  const rows1 = await rowStatus()
  // 按默认勾选执行：确认框不应把其他原因已裁的表列成「默认保留，现改为裁剪」（首轮实测抓到的缺陷）
  step('按默认执行：成功，项目有生效的 C 类裁剪，D2-5 整行不适用', applyMsgs.some((m) => m.startsWith('C 类裁剪已完成'))
    && active1 === true && rows1['D2-5'] === 'not_applicable' && rows1[COARSE_ROW] === 'not_applicable'
    && !box.includes('现改为裁剪'), { box: box.slice(0, 300), applyMsgs, active1 })
  pp = await procedurePage()
  step('执行后：程序裁剪页默认隐藏已裁剪的行', !pp.shows('D2-5') && !pp.shows(COARSE_ROW) && pp.toggle?.checked === false,
    { toggle: pp.toggle, rows: pp.rows.length })
  wp = await workpaperTabs()
  step('执行后：底稿默认隐藏已裁页签（含其他原因裁掉的）', !has(wp.names, 'D2-5') && !has(wp.names, 'D2-7')
    && wp.toggle?.checked === false && /已裁剪 \d+ 张/.test(wp.toggle?.text || ''), { names: wp.names, toggle: wp.toggle })
  pc = await programConsole()
  step('执行后：程序表默认隐藏不适用行', pc.derived === 0 && pc.toggle?.checked === false, pc)
  await shot('03-applied')

  // ── 4. 逐张恢复 D2-5 ──
  await procedurePage()
  await openDialog()
  await page.locator('[data-testid="cct-account-D2"]').click()
  await page.locator('[data-testid="cct-switch-D2-5"]').click()
  await page.waitForTimeout(300)
  const restoreMsgs = await messagesAfter(async () => {
    await page.getByTestId('cct-apply').click()
    box = await confirmBox('确认执行')
  }, 4000)
  const rows2 = await rowStatus()
  step('逐张恢复 D2-5：只恢复这张表和管它的程序行', restoreMsgs.some((m) => m.includes('恢复 1 张底稿表'))
    && rows2['D2-5'] === 'execute' && rows2['D4-22至D4-32'] === 'not_applicable' && (await cClassActive()) === true,
  { box: box.slice(0, 300), restoreMsgs })
  wp = await workpaperTabs()
  step('恢复后：D2-5 页签回来，其余已裁页签仍隐藏', has(wp.names, 'D2-5') && !wp.trimmed.length && !has(wp.names, 'D2-7'),
    { names: wp.names, toggle: wp.toggle })
  await shot('04-restored-d2-5')

  // ── 5. 整批撤销 ──
  await procedurePage()
  await openDialog()
  const revertMsgs = await messagesAfter(async () => {
    await page.getByTestId('cct-revert').click()
    box = await confirmBox('确认撤销')
  }, 4000)
  const rows3 = await rowStatus()
  const plan3 = (await api('GET', `/api/projects/${PID}/c-class-trim/plan`)).data
  step('整批撤销：C 类裁剪全部复原，其他原因的粗裁不动', revertMsgs.some((m) => m.startsWith('C 类裁剪已完成'))
    && (await cClassActive()) === false && plan3?.applied?.count === 0 && rows3[COARSE_ROW] === 'not_applicable'
    && Object.entries(rows3).every(([code, s]) => code === COARSE_ROW || s === 'execute'), { box: box.slice(0, 300), revertMsgs })
  pp = await procedurePage()
  step('撤销后：程序裁剪页回到照常显示', pp.shows(COARSE_ROW) && pp.toggle?.checked === true, { toggle: pp.toggle })
  wp = await workpaperTabs()
  step('撤销后：底稿已裁页签回到照常显示', has(wp.names, 'D2-7') && has(wp.names, 'D2-5') && wp.toggle?.checked === true,
    { trimmed: wp.trimmed, toggle: wp.toggle })
  await shot('05-reverted')
} catch (err) {
  step('脚本异常', false, { error: String(err).slice(0, 800) })
  await shot('99-error').catch(() => {})
} finally {
  // 离开底稿页，让编辑锁按页面卸载时的 keepalive 请求释放（直接关浏览器不触发卸载，锁会留到过期，下一次运行就 409）
  await page.goto(`${BASE}/projects/${PID}/procedures`).catch(() => {})
  await page.waitForTimeout(1500)
  // 复原：撤掉残留的 C 类裁剪与那次粗裁（接口层，失败也要记下来）
  const revertStatus = TOKEN && (await cClassActive()) ? await revertCClassByApi() : 'not_needed'
  const coarseBack = coarseApplied ? await coarseTrim('execute') : { status: 'not_needed' }
  const after = TOKEN ? await rowStatus() : {}
  const locks = TOKEN ? (await api('GET', '/api/editing-locks/active?resource_type=workpaper')).data?.locks ?? [] : []
  const heldD2 = locks.filter((l) => String(l.resource_id) === WP_D2)
  step('复原：项目回到初始状态，D2 底稿编辑锁已释放', (await cClassActive()) === false
    && Object.values(after).every((s) => s === 'execute') && heldD2.length === 0, { revertStatus, coarseBack, heldD2 })
  report.finishedAt = new Date().toISOString()
  report.summary = { pass: report.steps.filter((s) => s.ok).length, fail: report.steps.filter((s) => !s.ok).length,
    consoleErrors: report.console.filter((c) => c.type === 'error').length, pageErrors: report.pageErrors.length }
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 1), 'utf8')
  console.log('SUMMARY', JSON.stringify(report.summary))
  await browser.close()
}
