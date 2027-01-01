/**
 * 说明列 / 来源列 / 判定型勾稽徽标的挂载用例（spec formula-center-generalization-and-coverage 任务 11.3，R11.1、R11.2）。
 *
 * 只读投影行：说明结尾的「（computePledgeRatio）」挪进悬浮「实现：computePledgeRatio」；
 * 来源是前端模块名（useD1PledgeCheck）时来源列显示「D1-12 页面计算」，模块名进悬浮；
 * 判定型勾稽（ok=false、diff=null）徽标显示「不一致」。
 * 挂载方式同 FormulaManagerDialog.surfacedCurrentValue.spec.ts（表格 / 列 / 提示框 / 标签换成直接渲染插槽的桩）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { computed, defineComponent, h, inject, provide, type ComputedRef } from 'vue'
import ElementPlus from 'element-plus'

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
const ElTag = defineComponent({
  name: 'ElTag', props: { type: String },
  setup(props, { slots }) { return () => h('span', { class: 'stub-tag', 'data-type': props.type ?? '' }, slots.default?.()) },
})

/** D1-12 质押比例：说明 / 来源取自 backend/data/formula_meta/d1.json 的 d1-12.pledge-ratio（经实例服务 _entry 映射） */
const pledgeRatio = {
  id: 'D1:D1-12:d1-12.pledge-ratio', row_code: 'D1-12', row_name: '质押比例',
  formula: '质押金额合计 ÷ D1-1 净值期末审定合计；净值为 0 或无数据 → N/A', formula_category: '计算',
  formula_description: '质押金额合计 ÷ 净值（computePledgeRatio）', formula_source: 'useD1PledgeCheck', readonly: true,
}
/** 判定型勾稽：只有是否一致，没有差额 */
const judgeCheck = {
  id: 'D1:D1-13:demo-check', row_code: 'D1-13', row_name: '抽凭例外是否超过容差', formula: '例外率 ≤ 5%',
  formula_category: 'logic_check', formula_description: '判定', formula_source: 'useD1SamplingVouching', readonly: true,
  check_status: { ok: false, diff: null },
}
/** 对照：来源不是模块名的只读行，来源列显示「只读说明」 */
const nonModuleSource = {
  id: 'BS-002', row_code: 'BS-002', row_name: '货币资金', formula: 'TB(1001)', formula_category: '取数',
  formula_description: '报表取数', formula_source: '报表规则映射(report_config BS-002)', readonly: true,
}

function create() {
  return shallowMount(FormulaManagerDialog, {
    props: { modelValue: false, rows: [], scope: 'report', projectId: 'project-1', year: 2025, templateType: 'soe' },
    global: {
      plugins: [ElementPlus], renderStubDefaultSlot: false,
      stubs: { ElTable, ElTableColumn, ElTooltip, ElDialog, ElTag },
    },
  })
}

function cellOf(w: ReturnType<typeof create>, label: string, rowCode: string) {
  const col = w.findAll('.stub-col').find(c => c.attributes('data-label') === label)
  expect(col, `没有「${label}」列`).toBeTruthy()
  const cell = col!.findAll('.stub-cell').find(c => c.attributes('data-row') === rowCode)
  expect(cell, `「${label}」列没有 ${rowCode}`).toBeTruthy()
  return cell!
}

async function mountWith(rows: any[]) {
  const w = create()
  await w.setProps({ modelValue: true })
  for (let i = 0; i < 4; i++) await flushPromises()
  const s = (w.vm as any).$.setupState
  s.allRowsMap.balance_sheet = rows
  s.selectedNodeKey = 'report_balance_sheet'
  s.formulaResults = {}
  s.hideReadonlyNotes = false
  await flushPromises()
  return w
}

describe('只读投影行：说明列 / 来源列 / 判定型徽标', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset()
    get.mockImplementation(async (url: string) => (String(url).includes('report-config/types') ? [] : {}))
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue([])
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    getNoteTree.mockReset(); getNoteTree.mockResolvedValue([])
  })

  it('只读投影不显示虚假的百分百配置率', async () => {
    const w = await mountWith([pledgeRatio])
    expect(w.get('.gt-fm-health-card').text()).toContain('报表公式配置覆盖率')
    expect(w.get('.gt-fm-health-card').text()).toContain('不适用')
    expect(w.get('.gt-fm-health-card').text()).not.toContain('0/0')
    expect(w.text()).toContain('显示 1 / 共 1 行')
    const tools = w.get('[data-testid="fm-more-tools"]')
    expect(tools.attributes('open')).toBeUndefined()
    expect(tools.text()).toContain('模板与设置')
    expect(tools.find('.gt-fm-apply-btn').exists()).toBe(false)
    w.unmount()
  })

  it('说明列去掉结尾的「（computePledgeRatio）」，悬浮写「实现：computePledgeRatio」', async () => {
    const w = await mountWith([pledgeRatio])
    const span = cellOf(w, '说明', 'D1-12').find('span')
    expect(span.text()).toBe('质押金额合计 ÷ 净值')
    expect(span.text()).not.toContain('（computePledgeRatio）')
    expect(span.attributes('title')).toContain('实现：computePledgeRatio')
    w.unmount()
  })

  it('来源是模块名 ⇒ 来源列显示「D1-12 页面计算」，悬浮写模块名；来源不是模块名显示「只读说明」', async () => {
    const w = await mountWith([pledgeRatio, nonModuleSource])
    const span = cellOf(w, '来源', 'D1-12').find('span')
    expect(span.text()).toBe('D1-12 页面计算')
    expect(span.attributes('title')).toBe('模块：useD1PledgeCheck')
    const other = cellOf(w, '来源', 'BS-002').find('span')
    expect(other.text()).toBe('只读说明')
    expect(other.attributes('title')).toContain('只读')
    w.unmount()
  })

  it('公式行明确展示编辑范围，未执行时不把空值显示成零', async () => {
    const w = await mountWith([{
      id: 'report-rule', row_code: 'BS-003', row_name: '应收款', formula: 'TB(1122)', formula_category: 'auto_calc',
    }, pledgeRatio])
    expect(cellOf(w, '操作', 'BS-003').text()).toContain('报表模板')
    expect(cellOf(w, '计算值', 'BS-003').text()).toContain('未计算')
    expect(cellOf(w, '操作', 'D1-12').text()).toContain('只读')
    await w.setProps({ readOnly: true })
    expect(cellOf(w, '操作', 'BS-003').text()).toContain('当前只读')
    w.unmount()
  })

  it('判定型勾稽（ok=false、diff=null）徽标显示「不一致」', async () => {
    const w = await mountWith([judgeCheck])
    const badge = cellOf(w, '计算值', 'D1-13').find('[data-testid="surfaced-check-badge"]')
    expect(badge.exists()).toBe(true)
    const tag = badge.find('.stub-tag')
    expect(tag.text()).toBe('不一致')
    expect(tag.attributes('data-type')).toBe('danger')
    expect(badge.text()).not.toContain('差异')
    w.unmount()
  })

  it('本页全是只读投影时给出提示并禁用保存/应用', async () => {
    const w = await mountWith([pledgeRatio])
    expect(w.find('[data-testid="fm-no-editable-hint"]').exists()).toBe(true)
    expect(w.get('[data-testid="fm-save-all"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="fm-apply-auto"]').attributes('disabled')).toBeDefined()
    w.unmount()
  })
})
