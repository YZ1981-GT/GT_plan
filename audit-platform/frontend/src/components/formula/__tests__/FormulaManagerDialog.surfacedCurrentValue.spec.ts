/**
 * 只读投影行（D1 实例公式清单）的 current_value 显示在「计算值」列（spec d1-formula-center-instance-driven 任务 8 · N2）。
 *
 * 原状：surfaced 行原样放进表格，「计算值」列只读 formulaResults[row_code‖id]，后端带回的 current_value 页面上看不到。
 * 现在：formulaResults 没有数值时回退显示 current_value（金额格式同本列），悬浮提示写值来源键；
 * formulaResults 有数值时仍以执行结果为准；没有 current_value 的行仍是「—」。
 * 挂载方式同 FormulaManagerDialog.trialFailureReason.spec.ts（表格 / 列 / 提示框换成直接渲染插槽的桩）。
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

const VALUE_KEY = 'wp:449c1fc8:D1-adj-rows:gross-bank:current-unadj'
const surfaced = (row_code: string, extra: Record<string, unknown> = {}) => ({
  id: `D1:${row_code}:demo`, row_code, row_name: '从 D1-2 带入原值 · 银行承兑汇票', formula: 'D1-2 期末未审',
  formula_category: '取数', formula_description: '说明', formula_source: 'useD1AdjudicationModel', readonly: true,
  ...extra,
})

function create() {
  return shallowMount(FormulaManagerDialog, {
    props: { modelValue: false, rows: [], scope: 'report', projectId: 'project-1', year: 2025, templateType: 'soe' },
    global: { plugins: [ElementPlus], renderStubDefaultSlot: false, stubs: { ElTable, ElTableColumn, ElTooltip, ElDialog } },
  })
}

function valueCell(w: ReturnType<typeof create>, rowCode: string) {
  const col = w.findAll('.stub-col').find(c => c.attributes('data-label') === '计算值')
  expect(col, '没有「计算值」列').toBeTruthy()
  const cell = col!.findAll('.stub-cell').find(c => c.attributes('data-row') === rowCode)
  expect(cell, `「计算值」列没有 ${rowCode}`).toBeTruthy()
  return cell!
}

async function mountWith(rows: any[], results: Record<string, unknown> = {}) {
  const w = create()
  await w.setProps({ modelValue: true })
  for (let i = 0; i < 4; i++) await flushPromises()
  const s = (w.vm as any).$.setupState
  s.allRowsMap.balance_sheet = rows
  s.selectedNodeKey = 'report_balance_sheet'
  s.formulaResults = results
  await flushPromises()
  return w
}

describe('只读投影行：计算值列回退显示 current_value', () => {
  beforeEach(() => {
    get.mockReset(); post.mockReset()
    get.mockImplementation(async (url: string) => (String(url).includes('report-config/types') ? [] : {}))
    scopeLoad.mockReset(); scopeLoad.mockResolvedValue([])
    acnrListSheets.mockReset(); acnrListSheets.mockResolvedValue([])
    acnrListCells.mockReset(); acnrListCells.mockResolvedValue([])
    getNoteTree.mockReset(); getNoteTree.mockResolvedValue([])
  })

  it('有 current_value、无执行结果：显示金额格式的当前值，悬浮提示写值来源键；0 显示 0.00', async () => {
    const w = await mountWith([
      surfaced('D1-1', { current_value: 11000000, value_key: VALUE_KEY }),
      surfaced('D1-12', { current_value: '0.0801' }),
      surfaced('D1-5', { current_value: 0 }),
    ])
    const big = valueCell(w, 'D1-1').find('[data-testid="surfaced-current-value"]')
    expect(big.exists()).toBe(true)
    expect(big.text()).toBe('11,000,000.00')
    expect(big.attributes('title')).toBe(`当前值 11000000；值来源：${VALUE_KEY}`)
    expect(valueCell(w, 'D1-12').text()).toBe('0.08')
    expect(valueCell(w, 'D1-12').find('[data-testid="surfaced-current-value"]').attributes('title')).toBe('当前值 0.0801')
    expect(valueCell(w, 'D1-5').text()).toBe('0.00')
    w.unmount()
  })

  it('没有 current_value（含 null / 空串）：默认作只读说明隐藏；取消「隐藏只读说明」后显示「—」', async () => {
    const w = await mountWith([surfaced('D1-2'), surfaced('D1-3', { current_value: null }), surfaced('D1-4', { current_value: '' })])
    const col = w.findAll('.stub-col').find(c => c.attributes('data-label') === '计算值')
    expect(col?.findAll('.stub-cell').length, '「全部」默认隐藏只读说明').toBe(0)
    ;(w.vm as any).$.setupState.hideReadonlyNotes = false
    await flushPromises()
    for (const code of ['D1-2', 'D1-3', 'D1-4']) {
      const cell = valueCell(w, code)
      expect(cell.find('[data-testid="surfaced-current-value"]').exists()).toBe(false)
      expect(cell.text()).toBe('—')
    }
    w.unmount()
  })

  it('执行结果有数值时优先显示执行结果，不用 current_value', async () => {
    const w = await mountWith([surfaced('D1-12', { current_value: 999 })], {
      'D1-12': { value: 5, trace: [{ type: 'TB', code: '1121', value: '5' }] },
    })
    const cell = valueCell(w, 'D1-12')
    expect(cell.find('[data-testid="surfaced-current-value"]').exists()).toBe(false)
    expect(cell.find('.stub-tooltip').text()).toContain('5.00')
    expect(cell.text()).not.toContain('999')
    w.unmount()
  })
})
