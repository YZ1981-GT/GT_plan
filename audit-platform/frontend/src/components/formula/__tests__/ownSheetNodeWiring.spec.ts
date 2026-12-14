/**
 * ownSheetNodeWiring.spec.ts — 后端声明的独立节点（坐标目录里没有的表）接入左树与打开定位
 * （spec formula-center-generalization-and-coverage 任务 15.3 前置；D2「截止测试」单独成节点，用户 2026-12-14 决定）
 *
 * 真挂载 FormulaManagerDialog。`GET /formulas` 的替身按后端契约回 `own_nodes` / `own_node_current`
 * （`wp_surfaced_presets.own_nodes_block`：页签名经科目页签解析，含「截止」⇒ 截止测试）。
 * 节点名只来自响应，组件里不写表名 ⇒ 本文件换一个节点名（「验收测试」）也要能建出节点。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import FormulaManagerDialog from '@/components/formula/FormulaManagerDialog.vue'

const { get, scopeLoad, scopeGetRows, acnrListSheets, acnrListCells, addressState, own } = vi.hoisted(() => ({
  get: vi.fn(),
  scopeLoad: vi.fn(),
  scopeGetRows: vi.fn(() => []),
  acnrListSheets: vi.fn(),
  acnrListCells: vi.fn(),
  addressState: { loaded: false, tbAddresses: [] },
  own: { code: '截止测试', declare: true },
}))

vi.mock('@/services/apiProxy', () => ({ api: { get } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/components/formula/FormulaEditDialog.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/formula/FormulaHistoryTab.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/shared/SharedTemplatePicker.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/import/UnifiedImportDialog.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/services/auditPlatformApi', () => ({ getDisclosureNoteTree: vi.fn(async () => []) }))
vi.mock('@/stores/displayPrefs', () => ({
  useDisplayPrefsStore: () => ({ fmtAmount: (v: unknown) => String(v ?? '') }),
}))
vi.mock('@/stores/addressRegistry', () => ({
  useAddressRegistry: () => ({
    get loaded() { return addressState.loaded },
    get tbAddresses() { return addressState.tbAddresses },
  }),
}))
vi.mock('@/composables/useFormulaScopeCatalog', () => ({
  useFormulaScopeCatalog: () => ({
    loadScope: scopeLoad,
    resolveSources: vi.fn(async () => undefined),
    getScopeRows: scopeGetRows,
    loadGlobal: vi.fn(async () => ({})),
    resolveScopeSources: vi.fn(async () => undefined),
  }),
  SCOPE_LABEL_MAP: {},
}))
vi.mock('@/services/acnr/useAcnr', () => ({
  useAcnr: () => ({
    listSheets: acnrListSheets,
    listCells: acnrListCells,
    resolve: vi.fn(),
    resolveFormula: vi.fn(),
    resolveUri: vi.fn(),
    resolveAddr: vi.fn(),
    resolveIndex: vi.fn(),
    resolveInstance: vi.fn(),
  }),
}))
vi.mock('@/services/apiPaths', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return { ...actual, linkageBus: {}, formulaAuditLog: { list: '/api/formula-audit-logs' } }
})

/** ACNR 目录里 D2 只有编码表（没有截止测试、也没有附注），故意乱序 */
const ACNR_D = [
  { addr_id: 'D2/D2-13', domain: 'wp', cycle: 'D', parent_wp_code: 'D2', sheet_code: 'D2-13', sheet_name: '业务模式D2-13', display_label: 'D2-13 业务模式' },
  { addr_id: 'D2/D2-1', domain: 'wp', cycle: 'D', parent_wp_code: 'D2', sheet_code: 'D2-1', sheet_name: '应收账款审定表D2-1', display_label: 'D2-1 审定表' },
  { addr_id: 'D2/D2-2', domain: 'wp', cycle: 'D', parent_wp_code: 'D2', sheet_code: 'D2-2', sheet_name: '应收账款明细表D2-2', display_label: 'D2-2 明细表' },
  { addr_id: 'D1/D1-1', domain: 'wp', cycle: 'D', parent_wp_code: 'D1', sheet_code: 'D1-1', sheet_name: '应收票据审定表D1-1', display_label: 'D1-1 审定表' },
]

function surfacedRow(id: string, sheet: string) {
  return { id, readonly: true, sheet_codes: [sheet], row_code: sheet, row_name: id, formula: 'x', formula_category: '计算' }
}

/** 后端 GET /formulas 替身：own_node_current 模拟科目页签解析（含「截止」⇒ 截止测试）。 */
function formulasResponse(config?: { params?: { sheet_name?: string } }) {
  const surfaced = [
    surfacedRow('D2:D2-1:a', 'D2-1'),
    surfacedRow('D2:D2-13:a', 'D2-13'),
    ...[1, 2, 3, 4, 5].map((i) => surfacedRow(`D2:${own.code}:c${i}`, own.code)),
    surfacedRow('D2:附注上市:n', 'D2-1'),
  ]
  const resp: Record<string, unknown> = { items: [], surfaced, extraction: { tierA: [], tierB: [] } }
  if (!own.declare) return resp
  resp.own_nodes = [{ sheet_code: own.code, label: own.code }]
  const name = config?.params?.sheet_name || ''
  if (name.includes('截止') || name === own.code) resp.own_node_current = own.code
  return resp
}

const OWN_IDS = [1, 2, 3, 4, 5].map((i) => `D2:截止测试:c${i}`)

function create(props: Record<string, unknown> = {}) {
  return shallowMount(FormulaManagerDialog, {
    props: {
      modelValue: false,
      rows: [],
      scope: 'workpaper',
      wpId: 'wp-d2',
      wpCode: 'D2',
      projectId: 'project-1',
      year: 2025,
      sheetName: '截止测试',
      hostSheetCodes: ['D2A', 'D2-1', 'D2-2', 'D2-13'],
      ...props,
    },
    global: { plugins: [ElementPlus], renderStubDefaultSlot: false },
  })
}

const state = (w: ReturnType<typeof create>) => (w.vm as any).$.setupState
const formulaCalls = () => get.mock.calls.filter((c) => String(c[0]) === '/api/workpapers/wp-d2/formulas')
const rowIds = (w: ReturnType<typeof create>) => (state(w).currentRows as any[]).map((r) => r.id)

async function open(props: Record<string, unknown> = {}) {
  const w = create(props)
  await w.setProps({ modelValue: true })
  await flushPromises()
  await flushPromises()
  return w
}

/** 全局底稿树里 D2 底稿节点的子节点 */
function d2Children(w: ReturnType<typeof create>): any[] {
  const wpRoot = (state(w).treeData as any[]).find((n) => n.key === 'workpaper')
  const cycle = wpRoot.children.find((c: any) => c.key === 'wp_cycle_d')
  return cycle.children.find((p: any) => p._wpCode === 'D2').children
}

describe('后端声明的独立节点：左树与定位', () => {
  beforeEach(() => {
    own.code = '截止测试'
    own.declare = true
    get.mockReset()
    get.mockImplementation(async (url: string, config?: any) => {
      if (String(url) === '/api/workpapers/wp-d2/formulas') return formulasResponse(config)
      if (String(url).includes('report-config/types')) return []
      return {}
    })
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    scopeGetRows.mockReset(); scopeGetRows.mockReturnValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue(ACNR_D)
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    addressState.loaded = false
    addressState.tbAddresses = []
  })

  it('从截止测试页签打开：按后端解析定位到独立节点，右栏只显该节点条目、无定位失败告警', async () => {
    const w = await open()

    expect(formulaCalls()).toEqual([['/api/workpapers/wp-d2/formulas', { params: { sheet_name: '截止测试' } }]])
    expect(state(w).selectedWpSheetCode).toBe('截止测试')
    expect(state(w).selectedNodeKey).toBe('wp_own_d2_截止测试')
    expect(state(w).selectedPath).toBe('底稿 > D2 > 截止测试')
    expect(state(w).wpSheetLocateMiss).toBe('')
    expect(rowIds(w)).toEqual(OWN_IDS)
    // 独立节点没有坐标目录地址：不去取 anchors
    expect(acnrListCells).not.toHaveBeenCalled()
    expect(state(w).leftPanelMode).toBe('current-sheet')
    w.unmount()
  })

  it('页签名不是独立节点（底稿目录）：仍退回全册视图，全册左栏把独立节点排在编码表之后', async () => {
    const w = await open({ sheetName: '底稿目录' })

    expect(state(w).selectedWpSheetCode).toBe('')
    expect(state(w).leftPanelMode).toBe('whole-workbook')
    expect(state(w).leftPanelWarning).toBe('')
    const tree = state(w).treeData as any[]
    expect(tree.map((n) => n._sheetCode)).toEqual(['D2-1', 'D2-2', 'D2-13', '截止测试'])
    const ownGroup = tree[3]
    expect(ownGroup.label).toBe('截止测试')
    expect(ownGroup.children).toEqual([])
    // 全册视图显示全部条目
    expect(rowIds(w)).toHaveLength(8)

    state(w).onTreeNodeClick(ownGroup)
    await flushPromises()
    expect(state(w).selectedWpSheetCode).toBe('截止测试')
    expect(rowIds(w)).toEqual(OWN_IDS)
    w.unmount()
  })

  it('全局浏览：独立节点挂在 D2 底稿下、编码表之后；选中只显该节点条目，D2-1 不再混入', async () => {
    const w = await open({ sheetName: '应收账款审定表D2-1' })
    // 坐标目录命中 D2-1：请求不带页签名（与改动前相同）
    expect(formulaCalls()).toEqual([['/api/workpapers/wp-d2/formulas']])
    expect(state(w).selectedWpSheetCode).toBe('D2-1')
    expect(rowIds(w)).toEqual(['D2:D2-1:a', 'D2:附注上市:n'])

    await state(w).enterGlobalBrowse()
    await flushPromises()
    const children = d2Children(w)
    expect(children.map((c) => c._sheetCode)).toEqual(['D2-1', 'D2-2', 'D2-13', '截止测试'])
    const ownNode = children[3]
    expect(ownNode.key).toBe('wp_own_d2_截止测试')
    expect(ownNode.label).toBe('截止测试')

    state(w).onTreeNodeClick(ownNode)
    await flushPromises()
    expect(state(w).selectedWpSheetCode).toBe('截止测试')
    expect(rowIds(w)).toEqual(OWN_IDS)
    w.unmount()
  })

  it('节点名只来自后端声明：换一个名字照样建节点（组件里不写死表名）', async () => {
    own.code = '验收测试'
    const w = await open({ sheetName: '验收测试' })
    expect(state(w).selectedWpSheetCode).toBe('验收测试')
    expect(rowIds(w)).toEqual([1, 2, 3, 4, 5].map((i) => `D2:验收测试:c${i}`))
    w.unmount()
  })

  it('后端没有声明独立节点：截止测试页签退回全册（带定位失败告警），左树只有坐标目录的页', async () => {
    own.declare = false
    const w = await open()

    expect(state(w).selectedWpSheetCode).toBe('')
    expect(state(w).wpSheetLocateMiss).toContain('截止测试')
    expect((state(w).treeData as any[]).map((n) => n._sheetCode)).toEqual(['D2-1', 'D2-2', 'D2-13'])

    await state(w).enterGlobalBrowse()
    await flushPromises()
    expect(d2Children(w).map((c) => c._sheetCode)).toEqual(['D2-1', 'D2-2', 'D2-13'])
    // 别的底稿（D1）子节点不受影响
    const cycle = (state(w).treeData as any[]).find((n) => n.key === 'workpaper').children.find((c: any) => c.key === 'wp_cycle_d')
    expect(cycle.children.find((p: any) => p._wpCode === 'D1').children.map((c: any) => c._sheetCode)).toEqual(['D1-1'])
    w.unmount()
  })
})
