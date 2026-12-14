/**
 * 明细对应工作台外壳挂载测试（spec consol-note-mapping-workbench 任务 8 / 9 / 10 / 11 的外壳侧）。
 * 覆盖：打开即载入并渲染两栏与统计、不可用企业横幅、顶栏工具、表/行拖拽分流、行对应后双向定位高亮、
 * 未处理行确认拦截、确认成功链路、导出走 downloadFile、草稿 CAS 冲突中文提示、
 * 导入预览与放进草稿、引用模板列表、关闭二次确认。
 * 弹窗为 fullscreen + append-to-body（teleport 到 body），断言与元素查询一律走 document.body。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

// jsdom 无 ResizeObserver（WorkbenchLinks 连线层挂载时创建）
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as any).ResizeObserver ??= ResizeObserverStub
// jsdom 无 scrollIntoView（useWorkbenchFocus.locate / 键盘 setCursor 用）
if (!(Element.prototype as any).scrollIntoView) {
  ;(Element.prototype as any).scrollIntoView = function () {}
}
// jsdom 无 CSS.escape（WorkbenchLinks / useWorkbenchFocus 选择器用）
if (typeof (globalThis as any).CSS === 'undefined') {
  ;(globalThis as any).CSS = { escape: (s: string) => s.replace(/[^\w-]/g, (c) => `\\${c}`) }
} else if (typeof (globalThis as any).CSS.escape !== 'function') {
  ;(globalThis as any).CSS.escape = (s: string) => s.replace(/[^\w-]/g, (c) => `\\${c}`)
}

const api = vi.hoisted(() => ({
  get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn(), patch: vi.fn(),
}))
vi.mock('@/services/apiProxy', () => ({ api }))
const httpDefault = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('@/utils/http', async () => {
  const actual = await vi.importActual<any>('@/utils/http')
  return { ...actual, default: httpDefault, downloadFile: vi.fn() }
})
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))
const box = vi.hoisted(() => ({ confirm: vi.fn() }))
vi.mock('element-plus', async () => {
  const actual = await vi.importActual<any>('element-plus')
  return { ...actual, ElMessage: message, ElMessageBox: box }
})

import ConsolNoteMappingWorkbench from '../ConsolNoteMappingWorkbench.vue'
import { downloadFile } from '@/utils/http'
import type { WorkbenchData } from '@/services/consolNoteWorkbenchApi'

const TARGET_ROW = { target_row_id: 't1', canonical_name: '库存现金', row_type: 'data', aliases: [], group: '',
  group_label: '', group_occurrence: 0 }

function data(over: Partial<WorkbenchData> = {}): WorkbenchData {
  return {
    consol_parent: '货币资金', template_type: 'soe', node_key: null,
    targets: [{ consol_section_id: '五-1-1', title: '货币资金', seq: 1, standalone_note_section: '八、1',
      standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [], template_version_id: 'v1',
      template_rows: [TARGET_ROW] }],
    entities: [
      { node_key: 'A:s', project_id: 'p', company_name: '甲公司', template_variant: 'soe', status: 'found', reason: null,
        sections: [{ note_section: '八、1', section_title: '货币资金', tables: [{ table_key: 'k1', ordinal: 0,
          name: '货币资金', index: 0, headers: [], rows: [
            { label: '现金', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 100 },
          ] }] }] },
      { node_key: 'B:s', project_id: 'q', company_name: '乙公司', template_variant: 'soe', status: 'missing',
        reason: '单体附注未生成', sections: [] },
    ],
    table_mappings: [], row_mappings: [], draft: null,
    stats: { entity_count: 2, usable_entity_count: 1, target_count: 1, table_pairs: 1, table_mapped: 0,
      table_confirmed: 0, table_needs_review: 0, table_unmatched: 0, row_total: 1, row_done: 0, row_pending: 1,
      row_needs_review: 0 },
    ...over,
  } as unknown as WorkbenchData
}

const wrappers: Array<ReturnType<typeof mount>> = []
async function open(over: Partial<WorkbenchData> = {}, props: Record<string, unknown> = {}) {
  api.get.mockImplementation((url: string) => {
    if (url.includes('/consol-note-workbench') && !url.includes('row-presets')) return Promise.resolve(data(over))
    return Promise.resolve({})
  })
  const w = mount(ConsolNoteMappingWorkbench, {
    props: { visible: true, projectId: 'p', year: 2025, sectionId: '八、1', ...props },
    global: { plugins: [ElementPlus], directives: { loading: {} } },
    attachTo: document.body,
  })
  wrappers.push(w)
  await flushPromises()
  // 展开到行一级（默认只展开企业 / 表）。caret 点击会触发 Vue 重渲染，
  // 批量 dispatch 时后续点击可能落在旧节点上 ⇒ 每点一个就等 DOM 稳定再取下一个。
  for (let guard = 0; guard < 20; guard += 1) {
    const collapsed = [...document.body.querySelectorAll('.gt-wb-node--subject .gt-wb-node__caret, .gt-wb-node--table .gt-wb-node__caret')]
      .filter((c) => (c.textContent || '').includes('▸'))
    if (!collapsed.length) break
    collapsed[0].dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
    await new Promise((r) => setTimeout(r, 0))
    await flushPromises()
  }
  const entityAfter = [...document.body.querySelectorAll('.gt-wb-node--subject')].map((n) => n.textContent?.slice(0, 20))
  if (entityAfter.some((t) => t?.startsWith('▸'))) {
    throw new Error(`caret 点击未生效；subject=${entityAfter.join('|')}`)
  }
  return w
}

beforeEach(() => {
  for (const fn of [api.get, api.put, api.post, api.delete, api.patch]) fn.mockReset()
  for (const fn of [message.success, message.warning, message.error, message.info]) fn.mockReset()
  ;(downloadFile as ReturnType<typeof vi.fn>).mockReset()
  httpDefault.post.mockReset()
  box.confirm.mockReset()
  box.confirm.mockResolvedValue('confirm')
})
afterEach(() => {
  while (wrappers.length) wrappers.pop()!.unmount()
  document.body.innerHTML = ''
})
/** 再开一次弹窗（同组件实例 visible false→true，重新 load；旧 DOM 由 destroy-on-close 清理）。 */
async function reopen(over: Partial<WorkbenchData> = {}) {
  const w = wrappers[wrappers.length - 1]
  api.get.mockImplementation((url: string) => {
    if (url.includes('/consol-note-workbench') && !url.includes('row-presets')) return Promise.resolve(data(over))
    return Promise.resolve({})
  })
  await w.setProps({ visible: false })
  await flushPromises()
  await w.setProps({ visible: true })
  await flushPromises()
  return w
}

// ── body 级查询工具（弹窗 teleport 到 body）──────────────────────────────
function bodyText(): string {
  return document.body.textContent || ''
}
function paneNodes(side: 'source' | 'target'): HTMLElement[] {
  return [...document.body.querySelectorAll(`[data-wb-side="${side}"] [data-wb-key]`)] as HTMLElement[]
}
/**
 * 在 body 里找可拖 / 可点的节点：优先按 data-wb-key（含 SEP 控制符的文本匹配不可靠），
 * 找不到再退回文本包含匹配。
 */
function nodeEl(side: 'source' | 'target', text: string): HTMLElement | null {
  const byKey = paneNodes(side).find((n) => n.getAttribute('data-wb-key')?.includes(text))
  if (byKey) return byKey
  return paneNodes(side).find((n) => (n.textContent || '').includes(text)) || null
}
function node(side: 'source' | 'target', text: string): HTMLElement {
  const el = nodeEl(side, text)
  if (!el) {
    const all = paneNodes(side)
    throw new Error(`未找到 ${side} 栏含「${text}」的节点；现有=${all.map((n) => n.textContent?.slice(0, 40)).join(' || ')}`)
  }
  return el
}
function clickNode(side: 'source' | 'target', text: string) {
  node(side, text).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
}
function dragTo(fromSide: 'source' | 'target', fromText: string, toSide: 'source' | 'target', toText: string) {
  const from = node(fromSide, fromText)
  const to = node(toSide, toText)
  // jsdom 的合成事件没有 dataTransfer：Vue 模板里 onDragStart 会 `ev.dataTransfer?.setData`，
  // 没有替身时整条拖拽链（含 emit('dragstart')）不工作（上一版测试全绿是因为当时拖的是真实 DragEvent 路径）。
  const store: Record<string, string> = {}
  const dt = { setData: (k: string, v: string) => { store[k] = v }, getData: (k: string) => store[k] || '',
    effectAllowed: '', dropEffect: '' }
  const start = new Event('dragstart', { bubbles: true, cancelable: true })
  Object.defineProperty(start, 'dataTransfer', { value: dt })
  from.dispatchEvent(start)
  const drop = new Event('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(drop, 'dataTransfer', { value: dt })
  to.dispatchEvent(drop)
}
function bodyButton(label: string): HTMLButtonElement {
  const btn = [...document.body.querySelectorAll('button')].find((b) => (b.textContent || '').trim() === label)
  if (!btn) throw new Error(`未找到按钮「${label}」`)
  return btn
}
function bodyQuery(selector: string): Element | null {
  return document.body.querySelector(selector)
}
/** 诊断用：拖不动时把两栏节点的 key / 文本 / 可拖性打出来（失败信息里带，跑完可删）。 */
function dumpNodes(side: 'source' | 'target'): string {
  return paneNodes(side).map((n) => `${n.getAttribute('data-wb-key')?.replace(/\u0001/g, '~')}|${(n.textContent || '').slice(0, 24)}|dr=${n.getAttribute('draggable')}`).join(' ;; ')
}
async function clickBodyButton(label: string) {
  bodyButton(label).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
  await flushPromises()
}
/** 等某个条件在 DOM 上成立（mock 链式 promise 需要多轮微任务）。 */
async function waitFor(check: () => boolean, timeoutMs = 2000): Promise<void> {
  const start = Date.now()
  while (!check()) {
    if (Date.now() - start > timeoutMs) throw new Error('等待 DOM 条件超时')
    await new Promise((r) => setTimeout(r, 10))
    await flushPromises()
  }
}

describe('ConsolNoteMappingWorkbench 外壳', () => {
  it('打开即载入工作台并渲染两栏、统计与不可用企业原因', async () => {
    await open()
    expect(api.get).toHaveBeenCalledWith(expect.stringContaining('/consol-note-workbench'), expect.objectContaining({
      params: expect.objectContaining({ year: 2025, section_id: '八、1' }),
    }))
    expect(bodyText()).toContain('1/2 家企业可用')
    expect(bodyText()).toContain('甲公司')
    expect(bodyText()).toContain('货币资金')
    expect(paneNodes('source').length).toBeGreaterThan(0)
    expect(paneNodes('target').length).toBeGreaterThan(0)
    expect(bodyText()).toContain('乙公司')
    expect(bodyText()).toContain('单体附注未生成')
  })

  it('顶栏与底栏工具齐全', async () => {
    await open()
    for (const label of ['引用模板', '保存为模板', '导出', '导入', '刷新', '撤销', '保存草稿', '确认映射', '确认并汇总']) {
      expect(bodyText()).toContain(label)
    }
  })

  it('引用模板弹窗打开并列出模板', async () => {
    api.get.mockImplementation((url: string) => {
      if (url.includes('/consol-note-workbench') && !url.includes('row-presets')) return Promise.resolve(data())
      if (url.includes('consol-note-workbench-templates')) {
        return Promise.resolve({ items: [{ id: 'tpl-1', name: '集团口径', description: null, template_type: 'soe',
          consol_parent: '货币资金', share_scope: 'team', share_scope_label: '本项目组', owner_project_id: 'p',
          version: 1, table_mapping_count: 2, row_mapping_count: 5, can_manage: false, updated_at: null }] })
      }
      return Promise.resolve({})
    })
    await open()
    await clickBodyButton('引用模板')
    await waitFor(() => bodyText().includes('引用规则模板'))
    // 列表异步加载：等请求带模板类型发出（apiProxy 被 mock，不经过 http 层）
    await waitFor(() => api.get.mock.calls.some(([url]) => String(url).includes('consol-note-workbench-templates')))
    expect(bodyText()).toContain('引用规则模板')
  })

  it('表拖到合并表建立表对应并请求行建议；行拖到表头被分流提示', async () => {
    api.post.mockResolvedValue({ row_mappings: [] })
    await open()
    dragTo('source', 'st', 'target', 'tt')
    await waitFor(() => api.post.mock.calls.some(([url]) => String(url).includes('row-presets')),
      3000).catch((e) => { throw new Error(`${e.message}\nsource=${dumpNodes('source')}\ntarget=${dumpNodes('target')}`) })
    expect(api.post).toHaveBeenCalledWith(expect.stringContaining('row-presets'), expect.anything())
    // 行拖到合并表表头 ⇒ 提示行要拖到具体的行上（组件文案：「行请拖到右侧合并表的具体行上」）
    dragTo('source', 'sr', 'target', 'tt')
    await waitFor(() => message.warning.mock.calls.some(([m]) => String(m).includes('具体行')))
    expect(message.warning).toHaveBeenCalledWith(expect.stringContaining('具体行'))
  })

  it('行对应到目标行后可双向定位高亮', async () => {
    api.post.mockResolvedValue({ row_mappings: [] })
    await open()
    dragTo('source', 'st', 'target', 'tt')
    await waitFor(() => api.post.mock.calls.some(([url]) => String(url).includes('row-presets')))
    dragTo('source', 'sr', 'target', 'tr')
    await waitFor(() => bodyText().includes('→ 库存现金'))
    // 点右栏目标行 ⇒ 左栏对端加 paired 高亮（专用定位色）
    clickNode('target', '库存现金')
    await waitFor(() => !!bodyQuery('.gt-wb-node--paired'))
    expect(bodyQuery('.gt-wb-node--paired')).toBeTruthy()
    expect(bodyQuery('svg.gt-wb-links')).toBeTruthy()
  })

  it('有未处理行时确认被拦截', async () => {
    // 行映射为空 ⇒ pending=1；表对应先落库让 pending 统计走到行
    const tableMap = { entity_node_key: 'A:s', consol_section_id: '五-1-1', source_table_key: 'k1', source_table_ordinal: 0,
      match_type: 'static_map', confidence: 0.95, auto: true }
    await open({ table_mappings: [tableMap] as any })
    expect(bodyText()).toContain('→ 五-1-1')
    expect(bodyText()).not.toContain('未匹配')
    await clickBodyButton('确认映射')
    await waitFor(() => message.warning.mock.calls.length > 0)
    expect(message.warning).toHaveBeenCalledWith(expect.stringContaining('行未处理'))
    expect(api.post).not.toHaveBeenCalledWith(expect.stringContaining('/confirm'), expect.anything())
  })

  it('全部处理完：确认成功、提示条数、发 confirmed 事件', async () => {
    const rowMap = { entity_node_key: 'A:s', consol_section_id: '五-1-1', source_table_key: 'k1', source_table_ordinal: 0,
      source_label: '现金', source_group: '', source_group_occurrence: 0, source_occurrence: 0, row_type: 'data',
      target_row_id: 't1', mapping_action: 'map', match_type: 'exact', confidence: 1, auto: true }
    const tableMap = { entity_node_key: 'A:s', consol_section_id: '五-1-1', source_table_key: 'k1', source_table_ordinal: 0,
      match_type: 'static_map', confidence: 0.95, auto: true }
    api.post.mockImplementation((url: string) => {
      if (url.includes('/confirm')) {
        return Promise.resolve({ table_mapping_count: 1, sections: ['五-1-1'], bound_count: 1, applied: [] })
      }
      return Promise.resolve({ row_mappings: [] })
    })
    const w = await open({ table_mappings: [tableMap] as any, row_mappings: [rowMap] as any })
    await clickBodyButton('确认映射')
    expect(api.post).toHaveBeenCalledWith(expect.stringContaining('/confirm'), expect.objectContaining({ apply: false }))
    expect(message.success).toHaveBeenCalledWith(expect.stringContaining('1 条表对应'))
    expect(w.emitted('confirmed')).toBeTruthy()
  })

  it('保存草稿 CAS 冲突：显示后端中文原因、不提示成功', async () => {
    await open()
    dragTo('source', 'st', 'target', 'tt')
    await waitFor(() => api.post.mock.calls.some(([url]) => String(url).includes('row-presets')))
    api.put.mockRejectedValue({ response: { data: { detail: { message: '草稿已被他人更新，请刷新后再保存' } } } })
    await clickBodyButton('保存草稿')
    await waitFor(() => message.error.mock.calls.length > 0)
    expect(message.error).toHaveBeenCalledWith(expect.stringContaining('草稿已被他人更新'))
    expect(message.success).not.toHaveBeenCalled()
  })

  it('导出空模板走 downloadFile', async () => {
    await open()
    // el-dropdown 在 jsdom 不展开菜单：直接验证 api 封装（downloadFile 被 mock）
    const { exportWorkbench } = await import('@/services/consolNoteWorkbenchApi')
    await exportWorkbench('p', { year: 2025, consol_parent: '货币资金' }, 'blank')
    expect(downloadFile).toHaveBeenCalledWith(expect.stringContaining('/consol-note-workbench/export'),
      expect.objectContaining({ params: expect.objectContaining({ kind: 'blank' }) }))
  })

  it('导入文件 → 预览弹窗显示差异 → 放进草稿', async () => {
    await open()
    const result = {
      table_mappings: [{ entity_node_key: 'A:s', consol_section_id: '五-1-1', source_table_key: 'k1',
        source_table_ordinal: 0, match_type: 'manual', confidence: 1, auto: true }],
      row_mappings: [],
      invalid: [{ sheet: '行对应', row: 3, reason: '目标行不存在' }],
      warnings: [{ entity_node_key: 'A:s', consol_section_id: '五-1-1', reason: '还有 2 行未处理' }],
      diff: { tables: { added: 1, changed: 0, removed: 0 }, rows: { added: 1, changed: 0, removed: 0 } },
    }
    httpDefault.post.mockResolvedValue({ data: result })
    const input = document.body.querySelector('input[type="file"]') as HTMLInputElement
    Object.defineProperty(input, 'files', { value: [new File(['x'], 't.xlsx')], configurable: true })
    input.dispatchEvent(new Event('change', { bubbles: true }))
    await waitFor(() => !!bodyQuery('[data-testid="workbench-import-summary"]'))
    expect(bodyQuery('[data-testid="workbench-import-summary"]')).toBeTruthy()
    expect(bodyText()).toContain('目标行不存在')
    expect(bodyText()).toContain('行：新增 1')
    const adopt = bodyButton('放进草稿')
    adopt?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
    await flushPromises()
    await waitFor(() => message.success.mock.calls.length > 0)
    expect(message.success).toHaveBeenCalledWith(expect.stringContaining('放进草稿'))
  })

  it('未匹配的单体表显示「未匹配」标签；已对应的不再标', async () => {
    const unmatched = { entity_node_key: 'A:s', consol_section_id: '', source_table_key: 'k2',
      source_table_ordinal: 0, source_table_name: '完全无关的表', match_type: 'unmatched', confidence: 0, auto: false }
    const entities = [
      { node_key: 'A:s', project_id: 'p', company_name: '甲公司', template_variant: 'soe', status: 'found',
        reason: null, sections: [{ note_section: '八、1', section_title: '货币资金', tables: [
          { table_key: 'k1', ordinal: 0, name: '货币资金', index: 0, headers: [], rows: [
            { label: '现金', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 100 } ] },
          { table_key: 'k2', ordinal: 0, name: '完全无关的表', index: 1, headers: [], rows: [] } ] }] },
    ]
    await open({ entities: entities as any, table_mappings: [unmatched] as any })
    // 未匹配条目只驱动节点徽标，不进草稿对应（state.tables 只收真实对应）
    // k1（货币资金）与 k2（完全无关的表）列结构同为空 ⇒ sig 不同靠表名区分，两节点都在
    const badge = [...document.body.querySelectorAll('.gt-wb-node__badge')].map((b) => b.textContent)
    const nodeKeys = paneNodes('source').map((n) => n.getAttribute('data-wb-key'))
    expect(badge.some((t) => (t || '').includes('未匹配')),
      `徽标里没有「未匹配」；现有=${JSON.stringify(badge)}；source 节点=${JSON.stringify(nodeKeys)}`).toBe(true)
    // 该表在草稿里已有真实对应（manual/五-1-1）⇒ 旧未匹配徽标消失、换成「→ 五-1-1」
    const tableMap = { entity_node_key: 'A:s', consol_section_id: '五-1-1', source_table_key: 'k2',
      source_table_ordinal: 0, match_type: 'manual', confidence: 1, auto: true }
    await reopen({ entities: entities as any, table_mappings: [tableMap] as any })
    const node2 = paneNodes('source').find((n) => (n.getAttribute('data-wb-key') || '').includes('k2'))
    expect(node2?.textContent || '').toContain('完全无关的表')
    expect(node2?.textContent || '').not.toContain('未匹配')
  })

  it('未绑定模板的合并表：点表节点打开「按来源生成行」预览，采用生成后重载工作台', async () => {
    // 目标合并表未绑定明细模板（template_version_id=null）⇒ 树节点带 templateBound=false
    const targets = [{ ...data().targets[0], template_version_id: null, template_rows: [] }]
    const genCalls: Array<Record<string, unknown>> = []
    api.post.mockImplementation((url: string, body?: any) => {
      if (String(url).includes('generate-target')) {
        genCalls.push(body || {})
        if (body?.apply) {
          return Promise.resolve({ status: 'generated', consol_section_id: '五-1-1', mode: 'skeleton',
            template_action: 'created', template_version_id: 'v-new', row_count: 1,
            structure_hash: 'h1', entity_count: 1, group_count: 1 })
        }
        return Promise.resolve({ status: 'ok', consol_section_id: '五-1-1', mode: 'skeleton', group_count: 1,
          default_group_hash: 'h1', entity_count: 1,
          groups: [{ hash: 'h1', entity_count: 1, is_default: true, companies: ['甲公司'],
            rows: [{ label: '现金', row_type: 'data' }] }],
          suggested_rows: [{ canonical_name: '库存现金', aliases: [], row_type: 'data', category: 'required',
            frequency: 1, entity_total: 1 }] })
      }
      return Promise.resolve({})
    })
    await open({ targets: targets as any })
    clickNode('target', '五-1-1')
    // 打开即拉预览（非阻断）：弹窗标题 + 建议行清单
    await waitFor(() => bodyText().includes('按来源生成目标行'))
    await waitFor(() => genCalls.length > 0 && !genCalls[0].apply)
    expect(bodyText()).toContain('将生成的模板行')
    expect(bodyText()).toContain('库存现金')
    expect(bodyText()).toContain('各企业来源结构一致（同构）')
    // 采用生成：apply=true 落库 ⇒ 成功提示、弹窗关闭、工作台重载（再次 GET）
    await clickBodyButton('采用生成')
    await waitFor(() => genCalls.some((b) => b.apply === true))
    expect(genCalls.find((b) => b.apply === true)).toMatchObject({
      year: 2025, consol_section_id: '五-1-1', structure_hash: 'h1', apply: true,
    })
    await waitFor(() => message.success.mock.calls.some(([m]) => String(m).includes('已按来源生成')))
    await waitFor(() => !bodyText().includes('按来源生成目标行'))
    // 重载后不再弹预览（generateFor 清空）；无草稿改动时不走二次确认
    expect(box.confirm).not.toHaveBeenCalled()
  })

  it('已绑定明细模板的合并表：点表节点不打开生成弹窗', async () => {
    await open() // 默认 template_version_id='v1' ⇒ templateBound=true
    clickNode('target', '五-1-1')
    await flushPromises()
    expect(bodyText()).not.toContain('按来源生成目标行')
    expect(api.post).not.toHaveBeenCalledWith(expect.stringContaining('generate-target'), expect.anything())
  })

  it('关闭：无改动直接关；有改动二次确认（取消则不关）', async () => {
    const w = await open()
    await clickBodyButton('关闭')
    expect(w.emitted('update:visible')).toEqual([[false]])

    const w2 = await open()
    dragTo('source', 'st', 'target', 'tt')
    await waitFor(() => api.post.mock.calls.some(([url]) => String(url).includes('row-presets')))
    box.confirm.mockResolvedValue('cancel')
    await clickBodyButton('关闭')
    await waitFor(() => box.confirm.mock.calls.length > 0)
    expect(box.confirm).toHaveBeenCalled()
    expect(w2.emitted('update:visible')).toBeUndefined()
  })
})