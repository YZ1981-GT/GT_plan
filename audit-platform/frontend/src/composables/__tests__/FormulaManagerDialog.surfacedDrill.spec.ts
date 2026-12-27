/**
 * 公式中心只读投影行（D1 实例公式清单）的下钻与提示（spec d1-formula-center-value-and-binding-closure 任务 9.3，R4.6 / R7.1）。
 *
 * - 点击单值计算值 ⇒ 切到「数据链路」页签，FormulaHubPanel 的 target 为该行的 value_key（wp 域），前缀筛选清空；
 * - 点击「N 行」计算值 ⇒ 切到「数据链路」，FormulaHubPanel 收到 sourcePrefixes = value_summary.value_key_prefixes；
 * - 降级行显示「未读到本底稿，显示通用公式」标签；带 instance_key 的行缩进；勾稽徽标与「截至」；无勾稽绑定的逻辑审核显示「页面实时计算」。
 * 挂载方式同 components/formula/__tests__/FormulaManagerDialog.surfacedCurrentValue.spec.ts（表格 / 列 / 页签 / 标签换成直接渲染插槽的桩），
 * FormulaHubPanel 换成只声明 props 的桩，便于断言传入值。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { computed, defineComponent, h, inject, provide, type ComputedRef } from 'vue'
import ElementPlus from 'element-plus'
import { parseServerTime } from '@/utils/formatters'

const { get, put, post, msg, scopeLoad, scopeGetRows, acnrListSheets, acnrListCells, getNoteTree } = vi.hoisted(() => {
  const fn: any = vi.fn()
  fn.warning = vi.fn(); fn.success = vi.fn(); fn.info = vi.fn(); fn.error = vi.fn()
  return {
    get: vi.fn(), put: vi.fn(), post: vi.fn(), msg: fn,
    scopeLoad: vi.fn(), scopeGetRows: vi.fn(() => []),
    acnrListSheets: vi.fn(), acnrListCells: vi.fn(), getNoteTree: vi.fn(),
  }
})
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return { ...actual, ElMessage: msg }
})
vi.mock('@/services/apiProxy', () => ({ api: { get, put, post } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/components/formula/FormulaEditDialog.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/formula/FormulaHistoryTab.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/shared/SharedTemplatePicker.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/import/UnifiedImportDialog.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/services/auditPlatformApi', () => ({ getDisclosureNoteTree: getNoteTree }))
vi.mock('@/stores/displayPrefs', () => ({
  useDisplayPrefsStore: () => ({ fmtAmount: (v: unknown) => String(v ?? '') }),
}))
vi.mock('@/stores/addressRegistry', () => ({ useAddressRegistry: () => ({ loaded: false, tbAddresses: [] }) }))
vi.mock('@/composables/useFormulaScopeCatalog', async () => {
  const { ref } = await import('vue')
  return {
    useFormulaScopeCatalog: () => ({
      loadScope: scopeLoad, resolveSources: vi.fn(async () => undefined), getScopeRows: scopeGetRows,
      loadGlobal: vi.fn(async () => ({})), resolveScopeSources: vi.fn(async () => undefined), allRows: ref([]),
      totalCount: ref(0), loading: ref(false),
      globalGrouped: ref({ note: [], consol_note: [], consol_worksheet: [], consol_report: [], report: [], tb: [],
        workpaper: [] }),
    }),
    SCOPE_LABEL_MAP: {},
  }
})
vi.mock('@/services/acnr/useAcnr', () => ({
  useAcnr: () => ({
    listSheets: acnrListSheets, listCells: acnrListCells, resolve: vi.fn(), resolveFormula: vi.fn(),
    resolveUri: vi.fn(), resolveAddr: vi.fn(), resolveIndex: vi.fn(), resolveInstance: vi.fn(),
  }),
}))
vi.mock('@/services/apiPaths', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return { ...actual, linkageBus: {}, formulaAuditLog: { list: '/api/formula-audit-logs' } }
})

import FormulaManagerDialog from '@/components/formula/FormulaManagerDialog.vue'

const ROWS_KEY = Symbol('rows')
const ElTable = defineComponent({
  name: 'ElTable', props: { data: { type: Array, default: () => [] } },
  setup(props, { slots }) {
    provide(ROWS_KEY, computed(() => props.data as any[]))
    return () => h('div', { class: 'stub-table' }, slots.default?.())
  },
})
const ElTableColumn = defineComponent({
  name: 'ElTableColumn', props: { label: String, prop: String },
  setup(props, { slots }) {
    const rows = inject<ComputedRef<any[]>>(ROWS_KEY, computed(() => []))
    return () => h('div', { class: 'stub-col', 'data-label': props.label ?? '' }, rows.value.map((row, i) =>
      h('div', { class: 'stub-cell', 'data-row': row.row_code }, slots.default?.({ row, $index: i }))))
  },
})
const ElTooltip = defineComponent({
  name: 'ElTooltip',
  setup(_, { slots }) {
    return () => h('span', { class: 'stub-tooltip' }, [slots.default?.(), h('span', { class: 'stub-tooltip-content' },
      slots.content?.())])
  },
})
const ElDialog = defineComponent({
  name: 'ElDialog', setup(_, { slots }) { return () => h('div', { class: 'stub-dialog' }, slots.default?.()) },
})
/** 页签：只渲染默认插槽，当前页签由 v-model（activeCategory）控制 FormulaHubPanel 的 v-if */
const ElTabs = defineComponent({
  name: 'ElTabs', props: { modelValue: String },
  setup(props, { slots }) { return () => h('div', { class: 'stub-tabs', 'data-active': props.modelValue ?? '' }, slots.default?.()) },
})
const ElTabPane = defineComponent({
  name: 'ElTabPane', props: { name: String },
  setup(props, { slots }) { return () => h('div', { class: 'stub-tab-pane', 'data-name': props.name ?? '' }, slots.default?.()) },
})
const ElTag = defineComponent({
  name: 'ElTag', props: { type: String },
  setup(props, { slots }) { return () => h('span', { class: 'stub-tag', 'data-type': props.type ?? '' }, slots.default?.()) },
})
const FormulaHubPanel = defineComponent({
  name: 'FormulaHubPanel',
  props: {
    projectId: String, year: { type: Number, default: null }, canEdit: Boolean,
    target: { type: Object, default: null }, sourcePrefixes: { type: Array, default: null },
    wpId: { type: String, default: null }, wpCode: { type: String, default: null },
  },
  setup() { return () => h('div', { class: 'stub-hub-panel' }) },
})

const WP = '449c1fc8'
const VALUE_KEY = `wp:${WP}:D1-adj-rows:gross-bank:current-unadj`
const ROW_PREFIXES = [`wp:${WP}:D1-bd-ind-rows:`, `wp:${WP}:D1-bd-pf-rows:`]
const RUN_AT = '2026-12-13T08:30:00Z'
const surfaced = (row_code: string, extra: Record<string, unknown> = {}) => ({
  id: `D1:${row_code}:demo`, row_code, row_name: `项目 ${row_code}`, formula: 'D1-2 期末未审',
  formula_category: '取数', formula_description: '说明', formula_source: 'useD1AdjudicationModel', readonly: true,
  ...extra,
})

function create() {
  return shallowMount(FormulaManagerDialog, {
    props: { modelValue: false, rows: [], scope: 'report', projectId: 'project-1', year: 2025, templateType: 'soe' },
    global: {
      plugins: [ElementPlus], renderStubDefaultSlot: false,
      stubs: { ElTable, ElTableColumn, ElTooltip, ElDialog, ElTabs, ElTabPane, ElTag, FormulaHubPanel },
    },
  })
}
type Wrapper = ReturnType<typeof create>

async function mountWith(rows: any[]) {
  const w = create()
  await w.setProps({ modelValue: true })
  for (let i = 0; i < 4; i++) await flushPromises()
  const s = (w.vm as any).$.setupState
  s.allRowsMap.balance_sheet = rows
  s.selectedNodeKey = 'report_balance_sheet'
  s.formulaResults = {}
  // 「全部」默认隐藏只读说明（12-26 起）；本文件测的是投影行本身的展示，先全部放出来
  s.hideReadonlyNotes = false
  await flushPromises()
  return w
}

function cell(w: Wrapper, label: string, rowCode: string) {
  const col = w.findAll('.stub-col').find(c => c.attributes('data-label') === label)
  expect(col, `没有「${label}」列`).toBeTruthy()
  const c = col!.findAll('.stub-cell').find(x => x.attributes('data-row') === rowCode)
  expect(c, `「${label}」列没有 ${rowCode}`).toBeTruthy()
  return c!
}

function activeTab(w: Wrapper): string {
  return (w.vm as any).$.setupState.activeCategory
}

async function clickValue(w: Wrapper, rowCode: string) {
  const v = cell(w, '计算值', rowCode).find('[data-testid="surfaced-current-value"]')
  expect(v.exists(), `${rowCode} 的计算值不可点击`).toBe(true)
  await v.trigger('click')
  await flushPromises()
}

function hubPanel(w: Wrapper) {
  const p = w.findComponent(FormulaHubPanel)
  expect(p.exists(), '「数据链路」页签没有渲染 FormulaHubPanel').toBe(true)
  return p
}

describe('只读投影行：计算值下钻到「数据链路」', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset()
    get.mockImplementation(async (url: string) => (String(url).includes('report-config/types') ? [] : {}))
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue([])
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    getNoteTree.mockReset(); getNoteTree.mockResolvedValue([])
  })

  it('点击单值：切到 data_chain，target 为该行 value_key（wp 域），不带前缀筛选', async () => {
    const w = await mountWith([surfaced('D1-1', { current_value: 11000000, value_key: VALUE_KEY })])
    expect(activeTab(w)).toBe('all')
    expect(w.findComponent(FormulaHubPanel).exists()).toBe(false)
    await clickValue(w, 'D1-1')
    expect(activeTab(w)).toBe('data_chain')
    const p = hubPanel(w)
    expect(p.props('target')).toEqual({ domain: 'wp', key: VALUE_KEY, label: '项目 D1-1' })
    expect(p.props('sourcePrefixes')).toBeNull()
    w.unmount()
  })

  it('点击「N 行」：切到 data_chain，sourcePrefixes = value_key_prefixes', async () => {
    const w = await mountWith([surfaced('D1-4', { value_summary: { count: 3, value_key_prefixes: ROW_PREFIXES } })])
    const v = cell(w, '计算值', 'D1-4').find('[data-testid="surfaced-current-value"]')
    expect(v.text()).toBe('3 行')
    await clickValue(w, 'D1-4')
    expect(activeTab(w)).toBe('data_chain')
    const p = hubPanel(w)
    expect(p.props('sourcePrefixes')).toEqual(ROW_PREFIXES)
    expect(p.props('target')).toBeNull()
    w.unmount()
  })

  it('先点「N 行」再点单值：前缀筛选清空，target 换成单值', async () => {
    const w = await mountWith([
      surfaced('D1-4', { value_summary: { count: 2, value_key_prefixes: ROW_PREFIXES } }),
      surfaced('D1-1', { current_value: 5, value_key: VALUE_KEY }),
    ])
    await clickValue(w, 'D1-4')
    const s = (w.vm as any).$.setupState
    s.activeCategory = 'all'
    await flushPromises()
    await clickValue(w, 'D1-1')
    const p = hubPanel(w)
    expect(p.props('sourcePrefixes')).toBeNull()
    expect(p.props('target')).toMatchObject({ domain: 'wp', key: VALUE_KEY })
    w.unmount()
  })
})

describe('只读投影行：降级 / 缩进 / 勾稽提示', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset()
    get.mockImplementation(async (url: string) => (String(url).includes('report-config/types') ? [] : {}))
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue([])
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    getNoteTree.mockReset(); getNoteTree.mockResolvedValue([])
  })

  it('degraded 行在项目列显示「未读到本底稿，显示通用公式」；非降级行不显示', async () => {
    const w = await mountWith([surfaced('D1-1', { degraded: true }), surfaced('D1-2')])
    const tag = cell(w, '项目', 'D1-1').find('[data-testid="surfaced-degraded-tag"]')
    expect(tag.exists()).toBe(true)
    expect(tag.text()).toBe('未读到本底稿，显示通用公式')
    expect(tag.attributes('data-type')).toBe('info')
    expect(cell(w, '项目', 'D1-2').find('[data-testid="surfaced-degraded-tag"]').exists()).toBe(false)
    w.unmount()
  })

  it('带 instance_key 的行缩进，instance_key 本身不显示', async () => {
    const w = await mountWith([surfaced('D1-1', { instance_key: 'bank' }), surfaced('D1-2')])
    const name = cell(w, '项目', 'D1-1').find('span')
    expect(name.classes()).toContain('gt-fm-row-indent')
    expect(cell(w, '项目', 'D1-1').text()).not.toContain('bank')
    expect(cell(w, '项目', 'D1-2').find('span').classes()).not.toContain('gt-fm-row-indent')
    w.unmount()
  })

  it('check_status：一致 / 差异 30,000.00 / 未刷新 徽标与「截至」时间', async () => {
    const w = await mountWith([
      surfaced('D1-16', { formula_category: 'logic_check', check_status: { ok: false, diff: 30000, at: RUN_AT } }),
      surfaced('D1-1', { formula_category: 'logic_check', check_status: { ok: true, diff: 0, at: RUN_AT } }),
      surfaced('D1-4', { formula_category: 'logic_check', check_status: { ok: null, diff: null, at: null } }),
      surfaced('E1-1', { formula_category: 'logic_check', check_status: {
        status: 'not_executed', ok: null, diff: null, at: RUN_AT,
        reason_code: 'missing_tb_amount', reason: '尚无试算平衡表数',
      } }),
    ])
    const d = parseServerTime(RUN_AT)
    const p = (n: number) => String(n).padStart(2, '0')
    const at = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`

    const diff = cell(w, '计算值', 'D1-16').find('[data-testid="surfaced-check-badge"]')
    expect(diff.find('.stub-tag').text()).toBe('差异 30,000.00')
    expect(diff.find('.stub-tag').attributes('data-type')).toBe('danger')
    expect(diff.text()).toContain(`截至 ${at}`)

    const ok = cell(w, '计算值', 'D1-1').find('[data-testid="surfaced-check-badge"]')
    expect(ok.find('.stub-tag').text()).toBe('一致')
    expect(ok.find('.stub-tag').attributes('data-type')).toBe('success')
    expect(ok.text()).toContain(`截至 ${at}`)

    const none = cell(w, '计算值', 'D1-4').find('[data-testid="surfaced-check-badge"]')
    expect(none.find('.stub-tag').text()).toBe('未刷新')
    expect(none.find('.stub-tag').attributes('data-type')).toBe('info')
    expect(none.text()).not.toContain('截至')

    const insufficient = cell(w, '计算值', 'E1-1').find('[data-testid="surfaced-check-badge"]')
    expect(insufficient.find('.stub-tag').text()).toBe('数据不足')
    expect(insufficient.find('[data-testid="surfaced-check-detail"]').text()).toBe('尚无试算平衡表数')
    expect(insufficient.text()).toContain(`截至 ${at}`)

    for (const code of ['D1-16', 'D1-1', 'D1-4', 'E1-1']) {
      expect(cell(w, '计算值', code).find('[data-testid="surfaced-realtime-hint"]').exists()).toBe(false)
    }
    w.unmount()
  })

  it('logic_check 无 check_status：显示「页面实时计算」；非逻辑审核行不显示', async () => {
    const w = await mountWith([surfaced('D1-6', { formula_category: 'logic_check' }), surfaced('D1-2')])
    const hint = cell(w, '计算值', 'D1-6').find('[data-testid="surfaced-realtime-hint"]')
    expect(hint.exists()).toBe(true)
    expect(hint.text()).toBe('页面实时计算')
    expect(hint.attributes('title')).toContain('对应表')
    expect(cell(w, '计算值', 'D1-6').find('[data-testid="surfaced-check-badge"]').exists()).toBe(false)
    expect(cell(w, '计算值', 'D1-2').find('[data-testid="surfaced-realtime-hint"]').exists()).toBe(false)
    w.unmount()
  })

  // 2026-12-15：没有值的条目不再只显示「—」，显示后端 value_hint（为什么没有值 / 未识别种类去哪改）
  it('没有值的条目在计算值列显示后端说明：普通说明灰字，有未识别行时用警告标签；有值或逻辑审核行不显示说明', async () => {
    const w = await mountWith([
      surfaced('D1-3', { value_hint: { text: '页面计算', title: '后端不记录这条值：理由甲' } }),
      surfaced('D1-4', { value_hint: { text: '2 行未识别', title: '请在 D1-4 选择票据种类', warn: true } }),
      surfaced('D1-6', { formula_category: 'logic_check', value_hint: { text: '页面计算', title: '后端不记录这条值：文字判定' } }),
      surfaced('D1-2', { current_value: 5, value_hint: { text: '无记录' } }),
    ])
    const plain = cell(w, '计算值', 'D1-3').find('[data-testid="surfaced-value-hint"]')
    expect(plain.text()).toBe('页面计算')
    expect(plain.attributes('title')).toBe('后端不记录这条值：理由甲')
    expect(plain.classes()).not.toContain('stub-tag')
    expect(plain.element.closest('.gt-fm-surfaced-line')).not.toBeNull()

    const warn = cell(w, '计算值', 'D1-4').find('[data-testid="surfaced-value-hint"]')
    expect(warn.classes()).toContain('stub-tag')
    expect(warn.attributes('data-type')).toBe('warning')
    expect(warn.text()).toBe('2 行未识别')
    expect(warn.attributes('title')).toContain('请在 D1-4')

    // 逻辑审核行：说明不进值列，改作「页面实时计算」标签的悬浮
    expect(cell(w, '计算值', 'D1-6').find('[data-testid="surfaced-value-hint"]').exists()).toBe(false)
    expect(cell(w, '计算值', 'D1-6').find('[data-testid="surfaced-realtime-hint"]').attributes('title')).toBe('后端不记录这条值：文字判定')
    // 有值：照旧显示值，不显示说明
    expect(cell(w, '计算值', 'D1-2').find('[data-testid="surfaced-value-hint"]').exists()).toBe(false)
    expect(cell(w, '计算值', 'D1-2').find('[data-testid="surfaced-current-value"]').text()).toBe('5.00')
    w.unmount()
  })

  // 浏览器实测（任务 10.2）：单元格默认 nowrap + 超宽截断，与「—」/行名同行的提示与标签被整段截掉看不到 ⇒ 须各自独占一行
  it('计算值、勾稽徽标、实时计算提示、降级标签都包在独占一行的 gt-fm-surfaced-line 里', async () => {
    const w = await mountWith([
      surfaced('D1-6', { formula_category: 'logic_check', degraded: true }),
      surfaced('D1-16', { formula_category: 'logic_check', check_status: { ok: false, diff: 30000, at: RUN_AT } }),
      surfaced('D1-12', { current_values: [{ label: '甲', value: 1, value_key: VALUE_KEY }, { label: '乙', value: null, value_key: null }] }),
    ])
    const inLine = (code: string, col: string, tid: string) => {
      const el = cell(w, col, code).find(`[data-testid="${tid}"]`)
      expect(el.exists()).toBe(true)
      expect(el.element.closest('.gt-fm-surfaced-line')).not.toBeNull()
    }
    inLine('D1-6', '计算值', 'surfaced-realtime-hint')
    inLine('D1-6', '项目', 'surfaced-degraded-tag')
    inLine('D1-16', '计算值', 'surfaced-check-badge')
    inLine('D1-12', '计算值', 'surfaced-current-value')
    w.unmount()
  })
})


describe('E1 科目级值来源健康提示', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset()
    get.mockImplementation(async (url: string) => (String(url).includes('report-config/types') ? [] : {}))
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue([])
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    getNoteTree.mockReset(); getNoteTree.mockResolvedValue([])
  })

  it('同一科目的多行只显示一条 fresh 提示', async () => {
    const health = { status: 'fresh', text: 'E1 值来源已同步', reason: '当前 32 条来源与底稿数据一致' }
    const w = await mountWith([
      surfaced('E1-1', { source_health: health }),
      surfaced('E1-2', { source_health: health }),
    ])
    const alerts = w.findAll('[data-testid="fm-e1-source-health"]')
    expect(alerts).toHaveLength(1)
    expect(alerts[0].attributes('title')).toBe('E1 值来源已同步')
    expect(alerts[0].attributes('description')).toBe('当前 32 条来源与底稿数据一致')
    expect(alerts[0].attributes('type')).toBe('success')
    w.unmount()
  })
})
