// 合并附注明细对应工作台浏览器实测（spec consol-note-mapping-workbench 任务 12 收尾，结果见同目录 browser-e2e-2026-12-15.md）。
// 独立无头 Chromium（不与其他会话共享浏览器），真实鼠标拖放 / 真实按键 / 真实下载与上传，共 20 步。
// 用法：node .kiro/specs/consol-note-mapping-workbench/evidence/wb_e2e.mjs [BASE]   默认 BASE=http://127.0.0.1:3030
// 会写共享库：保存草稿（实测前请备份草稿载荷、实测后按备份恢复）、新建并软删除一个「【实测】…（可删）」规则模板；不点确认。
// 数据写死在下方 PID / ENT（重庆医药集团合并项目「应收账款」，下属企业重药控股安徽），换数据时改这两个常量与行名。
import { createRequire } from 'node:module'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..')
const require = createRequire(path.join(ROOT, 'audit-platform/frontend/package.json'))
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:3030'
const PID = '76fecd78-861e-45c9-a5fc-a5ae2dce16b5'
const TAG = new URL(BASE).host.replace(/[:.]/g, '_')
const OUT = path.join(ROOT, 'tmp_wb_e2e', TAG)
fs.mkdirSync(OUT, { recursive: true })
const TEMPLATE_NAME = `【实测】应收账款工作台规则-${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '')}（可删）`

const report = { base: BASE, startedAt: new Date().toISOString(), steps: [], console: [], pageErrors: [], failedRequests: [] }
function step(name, ok, detail = {}) {
  report.steps.push({ name, ok, detail })
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name} ${JSON.stringify(detail).slice(0, 400)}`)
}

const browser = await chromium.launch({ headless: true })
const context = await browser.newContext({ viewport: { width: 1707, height: 960 }, acceptDownloads: true, locale: 'zh-CN' })
const page = await context.newPage()
page.on('console', (m) => {
  if (m.type() === 'error' || m.type() === 'warning') report.console.push({ type: m.type(), text: m.text().slice(0, 600) })
})
page.on('pageerror', (e) => report.pageErrors.push(String(e).slice(0, 600)))
page.on('requestfailed', (r) => report.failedRequests.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`))
page.on('response', (r) => {
  if (r.url().includes('/api/') && r.status() >= 400) report.failedRequests.push(`${r.request().method()} ${r.url()} -> ${r.status()}`)
})

const SEP = '\u0001'
/** 给工作台全部节点打上可用 CSS 选的 data-e2e（key 里的 \u0001 换成 |），每步动作前重打。 */
async function mark() {
  await page.evaluate(() => {
    for (const n of document.querySelectorAll('[data-wb-key]')) n.setAttribute('data-e2e', n.getAttribute('data-wb-key').split('\u0001').join('|'))
  })
}
const sel = (key) => `[data-e2e="${key.split(SEP).join('|').replace(/"/g, '\\"')}"]`
const ENT = '913401005649827320:subsidiary'
const srcTable = (tableKey) => ['st', ENT, tableKey, 0].join(SEP)
const srcRow = (tableKey, label) => ['sr', ENT, tableKey, 0, label, '', 0].join(SEP)
async function nodeText(key) {
  await mark()
  const loc = page.locator(sel(key))
  return (await loc.count()) ? (await loc.first().innerText()).replace(/\s+/g, ' ').trim() : null
}
async function targetRowKey(sid, label) {
  return page.evaluate(([s, l]) => [...document.querySelectorAll(`[data-wb-key^="tr\u0001${s}\u0001"]`)]
    .find((n) => n.querySelector('.gt-wb-node__label')?.textContent.trim() === l)?.getAttribute('data-wb-key') || null, [sid, label])
}
async function tags() {
  return page.$$eval('.gt-wb__toolbar .el-tag', (els) => els.map((e) => e.textContent.trim()))
}
async function messagesAfter(fn, ms = 1500) {
  const seen = new Set()
  const poll = setInterval(async () => {
    try { for (const t of await page.$$eval('.el-message', (els) => els.map((e) => e.textContent.trim()))) seen.add(t) } catch {}
  }, 100)
  await fn()
  await page.waitForTimeout(ms)
  clearInterval(poll)
  for (const t of await page.$$eval('.el-message', (els) => els.map((e) => e.textContent.trim()))) seen.add(t)
  return [...seen]
}
async function drag(fromKey, toKey) {
  await mark()
  await page.locator(sel(fromKey)).first().dragTo(page.locator(sel(toKey)).first())
  await page.waitForTimeout(700)
}
async function cursor(side) {
  return page.evaluate((s) => document.querySelector(`.gt-wb-pane__body[data-wb-side="${s}"] .gt-wb-node--cursor .gt-wb-node__label`)?.textContent.trim() || null, side)
}
async function shot(name) { await page.screenshot({ path: path.join(OUT, `${name}.png`) }) }
async function waitWorkbenchLoaded() {
  await page.waitForFunction(() => !document.querySelector('.gt-wb__panes .el-loading-mask')
    && document.querySelectorAll('[data-wb-key]').length > 0, null, { timeout: 90000 })
  await page.waitForTimeout(600)
}

try {
  // ── 登录与打开工作台 ──
  await page.goto(`${BASE}/login`)
  await page.getByPlaceholder('用户名').fill('admin')
  await page.getByPlaceholder('密码').fill('admin123')
  await page.getByRole('button', { name: '登录' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 60000 })
  await page.goto(`${BASE}/projects/${PID}/consolidation`)
  await page.getByRole('tab', { name: '合并附注' }).click()
  await page.locator('[role="treeitem"]', { hasText: /^\s*5\.\s*应收账款/ }).locator('.el-tree-node__content').first().click()
  await page.locator('[role="treeitem"]', { hasText: /^\s*（1）按账龄披露应收账款/ }).locator('.el-tree-node__content').first().click()
  await page.getByTestId('consol-note-open-workbench').click()
  await page.getByTestId('consol-note-workbench').waitFor({ timeout: 60000 })
  await waitWorkbenchLoaded()
  const t0 = await tags()
  step('打开工作台：顶栏统计', t0.some((t) => t.startsWith('表对应 ')), { tags: t0,
    title: await page.locator('.gt-wb-dialog .el-dialog__title').innerText() })
  await shot('01-open')

  // ── 表拖拽建立表对应（真实鼠标）+ Ctrl+Z 撤销 ──
  const KEEP = '应收账款转移继续涉入形成的资产、负债的金额'
  const before = await nodeText(srcTable(KEEP))
  await drag(srcTable(KEEP), ['tt', '五-5-4'].join(SEP))
  const afterLink = await nodeText(srcTable(KEEP))
  const t1 = await tags()
  const paired1 = await page.$$eval('.gt-wb-node--paired', (els) => els.length)
  step('表拖拽：单体表 → 合并表建立表对应', /→ 五-5-4/.test(afterLink || '') && t1.some((t) => t.startsWith('表对应 10')),
    { before, afterLink, tags: t1, pairedNodes: paired1 })
  await shot('02-table-drag')
  await page.getByTestId('consol-note-workbench').focus()
  await page.keyboard.press('Control+z')
  await page.waitForTimeout(400)
  const afterUndo = await nodeText(srcTable(KEEP))
  step('Ctrl+Z 撤销表对应', /未匹配/.test(afterUndo || '') && (await tags()).some((t) => t.startsWith('表对应 9')), { afterUndo })

  // ── 行拖拽建立行对应（多行落同一目标 ⇒ 合并映射）──
  const AGE = '按账龄披露应收账款'
  const t23 = await targetRowKey('五-5-1', '2至3年')
  const t1y = await targetRowKey('五-5-1', '1年以内（含1年）')
  await drag(srcRow(AGE, '4至5年'), t23)
  const r45 = await nodeText(srcRow(AGE, '4至5年'))
  const r23 = await nodeText(srcRow(AGE, '2至3年'))
  step('行拖拽：来源行 → 目标行（同目标自动合并映射）', /→ 2至3年（合并）/.test(r45 || '') && /→ 2至3年（合并）/.test(r23 || ''),
    { r45, r23, target: await nodeText(t23) })

  // ── 跨表拖行 / 行拖到表头：中文提示并拒绝 ──
  const SINGLE = '期末单项计提坏账准备的应收账款'
  const crossMsgs = await messagesAfter(() => drag(srcRow(SINGLE, '亳州市中医院'), t1y))
  const crossRow = await nodeText(srcRow(SINGLE, '亳州市中医院'))
  step('跨表拖行被拒（中文提示，原对应不变）', crossMsgs.some((m) => m.includes('所在的单体表还没有对应到这张合并表')) && /→ 亳州市中医院/.test(crossRow || ''),
    { crossMsgs, crossRow })
  const toTableMsgs = await messagesAfter(() => drag(srcRow(AGE, '1至2年'), ['tt', '五-5-1'].join(SEP)))
  step('行拖到合并表标题：提示拖到具体行', toTableMsgs.some((m) => m.includes('行请拖到右侧合并表的具体行上')), { toTableMsgs })

  // ── 键盘：点选 → Tab → ↓ → Enter 对应 → Tab → I 忽略 → Delete 清除 → 确认被拦 → Ctrl+Z ──
  await mark()
  await page.locator(sel(srcRow(AGE, '5年以上'))).first().click()
  await page.keyboard.press('Tab')
  const activeAfterTab = await page.$eval('.gt-wb-pane--active .gt-wb-pane__title', (e) => e.textContent.trim())
  let guard = 0
  while ((await cursor('target')) !== '2至3年' && guard++ < 20) await page.keyboard.press('ArrowDown')
  const tgtCursor = await cursor('target')
  await page.keyboard.press('Enter')
  await page.waitForTimeout(500)
  const r5Linked = await nodeText(srcRow(AGE, '5年以上'))
  step('键盘 Tab 切栏 + ↓ 移动 + Enter 对应', activeAfterTab === '合并附注目标结构' && tgtCursor === '2至3年' && /→ 2至3年（合并）/.test(r5Linked || ''),
    { activeAfterTab, tgtCursor, steps: guard, r5Linked })
  await page.keyboard.press('Tab')
  await page.keyboard.press('i')
  await page.waitForTimeout(400)
  const r5Ignored = await nodeText(srcRow(AGE, '5年以上'))
  const ignoredLinks = await page.$$eval('svg.gt-wb-links path.gt-wb-link--ignored', (els) => els.length)
  step('键盘 I 标为忽略（忽略线只画到左栏边缘）', /忽略/.test(r5Ignored || '') && ignoredLinks >= 1, { r5Ignored, ignoredLinks })
  await page.keyboard.press('Delete')
  await page.waitForTimeout(400)
  const r5Cleared = await nodeText(srcRow(AGE, '5年以上'))
  const t2 = await tags()
  step('键盘 Delete 清除对应 ⇒ 未处理行计数', /未处理/.test(r5Cleared || '') && t2.some((t) => t === '未处理行 1'), { r5Cleared, tags: t2 })
  const blockMsgs = await messagesAfter(() => page.getByRole('button', { name: '确认映射' }).click())
  step('有未处理行时「确认映射」被拦截（不发请求）', blockMsgs.some((m) => m.includes('行未处理')), { blockMsgs })
  await page.getByTestId('consol-note-workbench').focus()
  await page.keyboard.press('Control+z')
  await page.keyboard.press('Control+z')
  await page.waitForTimeout(400)
  const r5Back = await nodeText(srcRow(AGE, '5年以上'))
  step('Ctrl+Z 两步回到对应状态', /→ 2至3年（合并）/.test(r5Back || ''), { r5Back })
  await shot('03-keyboard')

  // ── 连线与双向定位 ──
  const linkStats = await page.$$eval('svg.gt-wb-links path', (els) => ({ total: els.length,
    classes: [...new Set(els.map((e) => e.getAttribute('class')))] }))
  const t3up = await targetRowKey('五-5-1', '3年以上')
  await mark()
  await page.locator(sel(t3up)).first().click()
  await page.waitForTimeout(500)
  const pairedLeft = await page.$$eval('.gt-wb-pane__body[data-wb-side="source"] .gt-wb-node--paired .gt-wb-node__label', (els) => els.map((e) => e.textContent.trim()))
  step('点右栏目标行 ⇒ 左栏全部来源专用高亮', pairedLeft.includes('3至4年') && !pairedLeft.includes('4至5年'), { pairedLeft, linkStats })
  await mark()
  await page.locator(sel(srcTable(SINGLE))).first().click()
  await page.waitForTimeout(500)
  const pairedRight = await page.$$eval('.gt-wb-pane__body[data-wb-side="target"] .gt-wb-node--paired .gt-wb-node__label', (els) => els.map((e) => e.textContent.trim()))
  step('点左栏单体表 ⇒ 右栏对应合并表专用高亮', pairedRight.includes('期末单项计提坏账准备的应收账款'), { pairedRight })
  await shot('04-locate')

  // ── 保存草稿（CAS）──
  const saveMsgs = await messagesAfter(() => page.getByRole('button', { name: '保存草稿' }).click(), 2500)
  const saveDisabled = await page.getByRole('button', { name: '保存草稿' }).isDisabled()
  step('保存草稿', saveMsgs.includes('草稿已保存') && saveDisabled, { saveMsgs, saveDisabled })

  // ── 导出空模板 / 半成品（真实下载）──
  const files = {}
  for (const [kind, label] of [['blank', '导出空模板'], ['prefilled', '导出半成品（含当前对应）']]) {
    await page.getByRole('button', { name: '导出', exact: true }).click()
    const item = page.locator('.el-dropdown-menu__item', { hasText: label })
    await item.waitFor({ state: 'visible', timeout: 10000 })
    const [download] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), item.click()])
    const target = path.join(OUT, `export-${kind}.xlsx`)
    await download.saveAs(target)
    files[kind] = { suggested: download.suggestedFilename(), size: fs.statSync(target).size, path: target }
    await page.waitForTimeout(500)
  }
  step('导出空模板与半成品（中文文件名、xlsx 非空）', files.blank.size > 0 && files.prefilled.size > 0
    && /\.xlsx$/.test(files.blank.suggested) && /[\u4e00-\u9fa5]/.test(files.blank.suggested), files)

  // ── 导入半成品 ⇒ 差异预览 0 ⇒ 放进草稿 ──
  await page.setInputFiles('input.gt-wb__file', files.prefilled.path)
  const preview = page.locator('.el-dialog', { hasText: '导入预览' })
  await preview.waitFor({ state: 'visible', timeout: 60000 })
  const summary = await page.$$eval('[data-testid="workbench-import-summary"] .el-tag', (els) => els.map((e) => e.textContent.trim()))
  const invalidAlert = await preview.locator('.el-alert--error').count()
  await shot('05-import-preview')
  const adoptMsgs = await messagesAfter(() => preview.getByRole('button', { name: '放进草稿' }).click())
  step('导入半成品原样回导：差异全 0、无无效行、放进草稿', summary.includes('表：新增 0 / 变更 0 / 移除 0')
    && summary.includes('行：新增 0 / 变更 0 / 移除 0') && invalidAlert === 0 && adoptMsgs.some((m) => m.includes('导入的对应已放进草稿')),
  { summary, invalidAlert, adoptMsgs })

  // ── 保存为模板（本项目组）→ 引用模板 → 删除模板 ──
  await page.getByRole('button', { name: '保存为模板' }).click()
  const saveDlg = page.locator('.el-dialog', { hasText: '保存为规则模板' })
  await saveDlg.waitFor({ state: 'visible' })
  await saveDlg.getByPlaceholder('如：集团国企口径应收账款对应规则').fill(TEMPLATE_NAME)
  const scopeChecked = await saveDlg.locator('.el-radio.is-checked').innerText()
  const note = await saveDlg.locator('.gt-wbt__note').innerText()
  const tplSaveMsgs = await messagesAfter(() => saveDlg.getByRole('button', { name: '保存', exact: true }).click(), 2000)
  step('保存为模板（默认本项目组）', tplSaveMsgs.includes('模板已保存'), { scopeChecked, note: note.replace(/\s+/g, ' '), tplSaveMsgs })

  await page.getByRole('button', { name: '引用模板' }).click()
  const pickDlg = page.locator('.el-dialog', { hasText: '引用规则模板' }).filter({ visible: true })
  await pickDlg.waitFor({ state: 'visible' })
  const myRow = pickDlg.locator('.el-table__body-wrapper .el-table__row', { hasText: TEMPLATE_NAME })
  await myRow.waitFor({ state: 'visible', timeout: 20000 })
  const rowText = (await myRow.innerText()).replace(/\s+/g, ' ')
  await myRow.getByRole('button', { name: '引用' }).click()
  const confirmBox = page.locator('.el-message-box', { hasText: '引用模板会按模板重新生成预设' })
  let confirmed = false
  if (await confirmBox.isVisible({ timeout: 3000 }).catch(() => false)) {
    await confirmBox.getByRole('button', { name: '继续' }).click()
    confirmed = true
  }
  await waitWorkbenchLoaded()
  const pickTags = await tags()
  step('引用模板：列表可见 → 引用 → 按模板生成预设', pickTags.includes('已引用模板'), { rowText, dirtyConfirm: confirmed, tags: pickTags })
  await shot('06-template-picked')

  await page.getByRole('button', { name: '引用模板' }).click()
  await pickDlg.waitFor({ state: 'visible' })
  await myRow.waitFor({ state: 'visible', timeout: 20000 })
  await myRow.getByRole('button', { name: '删除' }).click()
  const delBox = page.locator('.el-message-box', { hasText: '删除模板' })
  await delBox.getByRole('button', { name: '删除' }).click()
  let stillThere = 1
  for (let i = 0; i < 10 && stillThere; i++) {
    await page.waitForTimeout(500)
    stillThere = await pickDlg.locator('.el-table__body-wrapper .el-table__row', { hasText: TEMPLATE_NAME }).count()
  }
  step('删除模板（所有者可删，删后列表不再显示）', stillThere === 0, { stillThere })
  await pickDlg.locator('.el-dialog__footer').getByRole('button', { name: '关闭', exact: true }).click()

  // ── 有未保存改动时关闭：二次确认，取消则不关 ──
  await drag(srcRow(AGE, '1至2年'), await targetRowKey('五-5-1', '1年以内（含1年）'))
  const wbClose = page.locator('.gt-wb__footer').getByRole('button', { name: '关闭', exact: true })
  await wbClose.click()
  const closeBox = page.locator('.el-message-box', { hasText: '有未保存的改动' })
  await closeBox.waitFor({ state: 'visible', timeout: 5000 })
  await closeBox.getByRole('button', { name: '继续编辑' }).click()
  await page.waitForTimeout(400)
  const stillOpen = await page.getByTestId('consol-note-workbench').isVisible()
  await wbClose.click()
  await closeBox.waitFor({ state: 'visible', timeout: 5000 })
  await closeBox.getByRole('button', { name: '关闭', exact: true }).click()
  await page.waitForTimeout(800)
  const closed = !(await page.getByTestId('consol-note-workbench').isVisible().catch(() => false))
  step('未保存改动关闭：二次确认（取消不关 / 确认关闭）', stillOpen && closed, { stillOpen, closed })
} catch (err) {
  step('脚本异常', false, { error: String(err).slice(0, 800) })
  await shot('99-error').catch(() => {})
} finally {
  report.finishedAt = new Date().toISOString()
  report.templateName = TEMPLATE_NAME
  report.summary = { pass: report.steps.filter((s) => s.ok).length, fail: report.steps.filter((s) => !s.ok).length,
    consoleErrors: report.console.filter((c) => c.type === 'error').length, pageErrors: report.pageErrors.length }
  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 1), 'utf8')
  console.log('SUMMARY', JSON.stringify(report.summary))
  await browser.close()
}
