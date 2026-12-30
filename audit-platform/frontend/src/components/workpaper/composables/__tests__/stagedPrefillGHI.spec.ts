/**
 * G / H / I 组宿主接入「自动带入但还没保存」登记表（spec page-4xx-and-open-without-write R4.4）。
 *
 * 打开底稿不写库之后，预填 / 回填 / 迁移只放内存；宿主把带入值写进内存时登记，补存后注销，
 * 底稿标题栏据此提示并提供「保存带入的数据」。每个宿主断言：
 * ①打开（带预填数据）后 `stagedPrefillLabels(wpId)` 含它的标签，打开期间 0 次保存；
 * ②`saveStagedPrefill(wpId)` 发出含暂存值的保存，标签消失；③第一次用户写之后标签消失（能低成本覆盖的）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, effectScope, h as hRender, nextTick, ref } from 'vue'
import { flushPromises, mount, shallowMount } from '@vue/test-utils'

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), apiGet: vi.fn(), apiPost: vi.fn(), apiPut: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.apiGet, post: h.apiPost, put: h.apiPut } }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(() => Promise.resolve()) }),
  useRoute: () => ({ params: {}, query: {}, path: '/', name: 'wp' }),
}))
vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn(), prompt: vi.fn() },
}))

const TB_AMOUNT = 1234.5
vi.mock('@/services/trialBalanceRows', async (orig) => {
  const real: any = await orig()
  // G9（1519）/ G10（2101）不按前缀取，其余按科目前缀取
  const codes = ['1503', '1519', '2101', '6111', '6103', '6101', '6702', '6115']
  return {
    ...real,
    fetchTrialBalanceRows: vi.fn(async (_pid: string, q: { accountPrefix?: string } = {}) => ({
      rows: (q.accountPrefix ? [q.accountPrefix] : codes).map((code) => ({
        standard_account_code: code,
        account_name: code,
        unadjusted_amount: TB_AMOUNT,
        direction: 'credit',
      })),
    })),
  }
})

import { _clearStagedPrefill, saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'
import { WorkpaperRuntimeContextKey } from '../useWorkpaperScaffold'
import { useH1DepreciationAlloc } from '../useH1DepreciationAlloc'
import { useH8DepreciationAlloc } from '../useH8DepreciationAlloc'
import { useI1AmortizationAlloc } from '../useI1AmortizationAlloc'
import G12TabDisclosureListed from '../../g12-net-hedge-gains/core/G12TabDisclosureListed.vue'
import G12TabDisclosureSOE from '../../g12-net-hedge-gains/core/G12TabDisclosureSOE.vue'
import G13TabDisclosureListed from '../../g13-fair-value-changes/G13TabDisclosureListed.vue'
import G13TabDisclosureSOE from '../../g13-fair-value-changes/G13TabDisclosureSOE.vue'
import G14TabDisclosureListed from '../../g14-credit-impairment-loss/G14TabDisclosureListed.vue'
import G14TabDisclosureSOE from '../../g14-credit-impairment-loss/G14TabDisclosureSOE.vue'
import I3TabDisclosureListed from '../../i3/core/I3TabDisclosureListed.vue'
import I3TabDisclosureSoe from '../../i3/core/I3TabDisclosureSoe.vue'

const J = JSON.stringify

afterEach(() => {
  _clearStagedPrefill()
  vi.clearAllTimers()
  vi.useRealTimers()
})
beforeEach(() => {
  for (const fn of Object.values(h)) fn.mockReset()
  h.get.mockResolvedValue({ data: {} })
  h.put.mockResolvedValue({ data: {} })
  h.post.mockResolvedValue({ rows_synced: 1 })
  h.apiPost.mockResolvedValue({ rows_synced: 1 })
})

// ── G8~G14 / H10 审定表：打开页签从试算表取数只进内存 ────────────────────────────

const TB_CASES = [
  { code: 'G8', load: async () => (await import('../useG8Adjudication')).useG8Adjudication, tbItem: 'G8-adj-tb' },
  { code: 'G9', load: async () => (await import('../useG9Adjudication')).useG9Adjudication, tbItem: 'G9-adj-tb' },
  { code: 'G10', load: async () => (await import('../useG10Adjudication')).useG10Adjudication, tbItem: 'G10-adj-tb' },
  { code: 'G11', load: async () => (await import('../useG11Adjudication')).useG11Adjudication, tbItem: 'G11-adj-tb' },
  { code: 'G12', load: async () => (await import('../useG12Adjudication')).useG12Adjudication, tbItem: 'G12-adj-tb' },
  { code: 'G13', load: async () => (await import('../useG13Adjudication')).useG13Adjudication, tbItem: 'G13-adj-tb' },
  { code: 'G14', load: async () => (await import('../useG14Adjudication')).useG14Adjudication, tbItem: 'G14-adj-tb' },
  { code: 'H10', load: async () => (await import('../useH10Adjudication')).useH10Adjudication, tbItem: 'H10-adj-tb' },
]

async function mountAdj(useAdj: (opts: any) => any, initial: Array<[string, any]> = []) {
  const allResponses = ref(new Map<string, any>(initial))
  const debouncedSave = vi.fn((id: string, d: any) => {
    const prev = allResponses.value.get(id) ?? { item_id: id, conclusion: null, remark: null }
    allResponses.value.set(id, { ...prev, ...d, item_id: id })
  })
  let adj: any
  const Host = defineComponent({
    setup() {
      adj = useAdj({ wpId: ref('wp-adj'), projectId: ref('p1'), allResponses, debouncedSave, isReadonly: ref(false) })
      return () => hRender('div')
    },
  })
  const wrapper = mount(Host, { global: { provide: { [WorkpaperRuntimeContextKey as symbol]: { year: 2025 } } } })
  await vi.advanceTimersByTimeAsync(3000)
  return { adj, debouncedSave, wrapper }
}

const savedIds = (fn: ReturnType<typeof vi.fn>) => fn.mock.calls.map((c: any[]) => c[0])

describe.each(TB_CASES)('$code 审定表试算表取数', (c) => {
  beforeEach(() => { vi.useFakeTimers() })

  it('打开登记「审定表」、0 次保存；保存带入的数据发出试算表数后标签消失；卸载即注销', async () => {
    const { adj, debouncedSave, wrapper } = await mountAdj(await c.load())
    expect(savedIds(debouncedSave)).toEqual([])
    expect(adj.trialBalanceAmount.value).toBe(TB_AMOUNT)
    expect(stagedPrefillLabels('wp-adj')).toContain(`${c.code} 审定表`)

    await saveStagedPrefill('wp-adj')
    expect(debouncedSave).toHaveBeenCalledWith(c.tbItem, expect.objectContaining({ remark: String(TB_AMOUNT) }))
    expect(stagedPrefillLabels('wp-adj')).not.toContain(`${c.code} 审定表`)
    wrapper.unmount()
  })

  it('用户手填试算表数（与「刷新TB」同一保存入口）后标签消失', async () => {
    const { adj, debouncedSave, wrapper } = await mountAdj(await c.load())
    adj.updateTrialBalance(88)
    expect(savedIds(debouncedSave)).toContain(c.tbItem)
    expect(stagedPrefillLabels('wp-adj')).not.toContain(`${c.code} 审定表`)
    wrapper.unmount()
    expect(stagedPrefillLabels('wp-adj')).toEqual([])
  })

  it('已存的试算表数与取数一致：不算暂存', async () => {
    const stored: Array<[string, any]> = [[c.tbItem, { item_id: c.tbItem, remark: String(TB_AMOUNT), conclusion: null }]]
    const { debouncedSave, wrapper } = await mountAdj(await c.load(), stored)
    expect(savedIds(debouncedSave)).toEqual([])
    expect(stagedPrefillLabels('wp-adj')).not.toContain(`${c.code} 审定表`)
    wrapper.unmount()
  })
})

// ── G12 / G13 / G14 附注页签：挂载回填只改内存 ─────────────────────────────────────

const G_RESP: Record<'G12' | 'G13' | 'G14', Array<{ item_id: string; remark: string | null; conclusion: string | null }>> = {
  G12: [
    { item_id: 'G12-1-adjudicated-amount', conclusion: '1500', remark: null },
    { item_id: 'G12-adj-prior', remark: J({ net_hedge: { priorAudited: 800 }, item_fv: { priorAudited: 120 }, cf_reserve: { priorAudited: 30 } }), conclusion: null },
    {
      item_id: 'G12-hedge-detail-rows',
      remark: J([
        { rowKind: 'fv_allocation', instrumentFvCumulative: 100, salesPortion: 60, purchasePortion: 40 },
        { rowKind: 'amortization', hedgeAdjAmortization: 15 },
      ]),
      conclusion: null,
    },
  ],
  G13: [
    {
      item_id: 'G13-detail-rows',
      remark: J([{ belongAccount: 'G1', instrumentType: '股票', currentAudited: 300 }, { belongAccount: 'G9', instrumentType: '利率互换', currentAudited: -20 }]),
      conclusion: null,
    },
    { item_id: 'G13-adj-prior', remark: J({ trading_assets: { priorAudited: 200 } }), conclusion: null },
  ],
  G14: [
    { item_id: 'G14-detail-rows', remark: J([{ rowKey: 'ar', currentAudited: -500 }, { rowKey: 'other', currentAudited: -10 }]), conclusion: null },
    { item_id: 'G14-adj-prior', remark: J({ ar: { priorAudited: -300 } }), conclusion: null },
    { item_id: 'G14-1-adjudicated-amount', conclusion: '-510', remark: null },
  ],
}

const TAB_STUBS = {
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-input': {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue', 'change'],
    template: '<textarea v-if="type === \'textarea\'" class="stub-textarea" :value="modelValue" '
      + '@input="$emit(\'update:modelValue\', $event.target.value)" @change="$emit(\'change\', $event.target.value)" /><span v-else />',
  },
  'el-card': { template: '<div><slot name="header" /><slot /></div>' },
  'el-alert': true, 'el-table': true, 'el-table-column': true, 'el-switch': true, 'el-tag': true,
  'el-icon': true, 'el-tooltip': true, 'el-divider': true,
  GtIndexChip: true, GtReviewTrigger: true, GCycleDisclosureExtras: true, GCycleGuideStrip: true,
  G12CoreWorkflowChecklist: true, WpAmountInput: true,
}

const G_TAB_CASES = [
  ['G12', 'listed', G12TabDisclosureListed, 'G12 附注（上市）'],
  ['G12', 'soe', G12TabDisclosureSOE, 'G12 附注（国企）'],
  ['G13', 'listed', G13TabDisclosureListed, 'G13 附注（上市）'],
  ['G13', 'soe', G13TabDisclosureSOE, 'G13 附注（国企）'],
  ['G14', 'listed', G14TabDisclosureListed, 'G14 附注（上市）'],
  ['G14', 'soe', G14TabDisclosureSOE, 'G14 附注（国企）'],
] as const

describe('G12 / G13 / G14 附注页签', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] }) })

  function mountTab(code: 'G12' | 'G13' | 'G14', variant: string, Comp: unknown) {
    const debouncedSave = vi.fn()
    const allResponses = new Map(G_RESP[code].map((x) => [x.item_id, { ...x }]))
    const w = mount(Comp as any, {
      props: { wpId: `wp-${code}`, projectId: 'p1', allResponses, isReadonly: false, debouncedSave, applicableStandards: [`${variant}_standalone`] },
      global: { stubs: TAB_STUBS },
    })
    return { w, debouncedSave }
  }

  it.each(G_TAB_CASES)('%s %s：打开登记、0 次保存；保存带入的数据整块保存回填行后标签消失', async (code, variant, Comp, label) => {
    const { w, debouncedSave } = mountTab(code, variant, Comp)
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(debouncedSave, '打开即保存').not.toHaveBeenCalled()
    expect(stagedPrefillLabels(`wp-${code}`)).toEqual([label])

    await saveStagedPrefill(`wp-${code}`)
    const rowsCall = debouncedSave.mock.calls.find(([id]) => id === `${code}-disclosure-${variant}`)
    expect(rowsCall, '保存带入的数据未保存披露行').toBeDefined()
    const saved = JSON.parse(String(rowsCall![1]?.remark)) as Array<{ currentAmount: number; priorAmount: number }>
    expect(saved.some((r) => r.currentAmount !== 0 || r.priorAmount !== 0)).toBe(true)
    expect(stagedPrefillLabels(`wp-${code}`)).toEqual([])
    w.unmount()
  })

  it.each(G_TAB_CASES)('%s %s：用户改附注说明（整块保存）后标签消失', async (code, variant, Comp) => {
    const { w } = mountTab(code, variant, Comp)
    await flushPromises()
    expect(stagedPrefillLabels(`wp-${code}`)).toHaveLength(1)
    await w.find('textarea.stub-textarea').setValue('用户改的说明')
    await flushPromises()
    expect(stagedPrefillLabels(`wp-${code}`)).toEqual([])
    w.unmount()
  })
})

// ── G1 国企 / G2 附注：没有已存行时挂载灌数只改内存（底稿 id 取自 Runtime Boundary） ───────────

const G1_ADJ_STORE = J({
  'cost-trading-debt': { closingUnadjusted: 100, openingUnadjusted: 80 },
  'fv-trading-debt': { closingUnadjusted: 10, openingUnadjusted: 5 },
  'cost-designated-debt': { closingUnadjusted: 20, openingUnadjusted: 15 },
})
const G2_SOURCES: Array<[string, string]> = [
  ['G2-1-rows', J({ 'gross-collective': { closingUnadjusted: 1500, openingUnadjusted: 800 }, 'provision-collective': { closingUnadjusted: 30, openingUnadjusted: 10 } })],
  ['G2-2-detail-rows', J([{ investType: '定期存款', closingAudited: 1000, openingAudited: 600 }])],
]

const G_DIS_CASES = [
  ['G1 国企', async () => (await import('../useG1DisclosureSoe')).useG1DisclosureSoe, [['G1-1-rows', G1_ADJ_STORE]], 'G1-note-soe-rows', 'G1 附注（国企）'],
  ['G2 上市', async () => (await import('../useG2DisclosureListed')).useG2DisclosureListed, G2_SOURCES, 'G2-note-listed-rows', 'G2 附注（上市）'],
  ['G2 国企', async () => (await import('../useG2DisclosureSoe')).useG2DisclosureSoe, G2_SOURCES, 'G2-note-soe-rows', 'G2 附注（国企）'],
] as const

describe('G1 国企 / G2 附注灌数', () => {
  async function mountDis(load: () => Promise<any>, sources: ReadonlyArray<readonly [string, string]>, wpId: string | null = 'wp-g') {
    const useDis = await load()
    const save = vi.fn()
    const map = new Map(sources.map(([id, remark]) => [id, { item_id: id, remark, conclusion: null }]))
    let dis!: any
    const w = mount(defineComponent({
      setup() {
        dis = useDis({ allResponses: ref(map), debouncedSave: save, isReadonly: ref(false) })
        return () => null
      },
    }), wpId ? { global: { provide: { [WorkpaperRuntimeContextKey as symbol]: { wpId: ref(wpId) } } } } : {})
    await nextTick()
    return { w, dis, save }
  }

  it.each(G_DIS_CASES)('%s：打开登记、0 次保存；保存带入的数据整表保存灌数后标签消失', async (_n, load, sources, rowsKey, label) => {
    const { w, save } = await mountDis(load, sources)
    expect(save, '打开即保存').not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-g')).toEqual([label])
    await saveStagedPrefill('wp-g')
    expect(save.mock.calls.map((c) => c[0])).toEqual([rowsKey])
    expect(String(save.mock.calls[0][1].remark)).toMatch(/"endAmount":[1-9]/)
    expect(stagedPrefillLabels('wp-g')).toEqual([])
    w.unmount()
  })

  it.each(G_DIS_CASES)('%s：用户从审定表 / 明细刷新（整表保存）后标签消失', async (_n, load, sources) => {
    const { w, dis } = await mountDis(load, sources)
    expect(stagedPrefillLabels('wp-g')).toHaveLength(1)
    if (typeof dis.refreshFromSources === 'function') dis.refreshFromSources()
    else dis.refreshFromAdjudication()
    expect(stagedPrefillLabels('wp-g')).toEqual([])
    w.unmount()
  })

  it('已有已存行：挂载不灌数、不登记', async () => {
    const [, load, sources, rowsKey] = G_DIS_CASES[1]
    const stored = [...sources, [rowsKey, J({ classRows: [], overdueRows: [], eclRows: [] })] as const]
    const { w, save } = await mountDis(load, stored)
    expect(save).not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-g')).toEqual([])
    w.unmount()
  })
})

// ── I3 附注：挂载 applyAutoFill 只登记、不发出 ─────────────────────────────────────

const I3_AUTOFILL = { disc_goodwill_original: 1000, disc_goodwill_impairment: 100, disc_goodwill_current_impairment: 20 }

describe('I3 附注页签', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] }) })

  function mountI3(Comp: unknown, variant: string) {
    return mount(Comp as any, {
      props: {
        wpId: 'wp-i3', projectId: 'p1', allResponses: new Map(), isReadonly: false,
        applicableStandards: [`${variant}_standalone`], crossSheetAutoFill: I3_AUTOFILL,
      },
      global: { stubs: { ...TAB_STUBS, 'el-collapse': false, 'el-collapse-item': false } },
    })
  }

  it.each([
    ['listed', I3TabDisclosureListed, 'I3 附注（上市）'],
    ['soe', I3TabDisclosureSoe, 'I3 附注（国企）'],
  ] as const)('I3 %s：打开登记、0 次保存；保存带入的数据补发回填矩阵后标签消失；改说明也会带走', async (variant, Comp, label) => {
    const w = mountI3(Comp, variant)
    await flushPromises()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(w.emitted('save') ?? [], '打开即保存').toEqual([])
    expect(stagedPrefillLabels('wp-i3')).toEqual([label])

    await saveStagedPrefill('wp-i3')
    const saves = (w.emitted('save') ?? []).map((args) => String(args[0]))
    expect(saves).toContain(`I3-disc-${variant}-book-value-matrix`)
    expect(saves).toContain(`I3-disc-${variant}-impairment-matrix`)
    expect(new Set(saves).size, saves.join(', ')).toBe(saves.length)
    expect(stagedPrefillLabels('wp-i3')).toEqual([])
    w.unmount()

    // 另开一次：用户第一次保存（改一段说明）先补发登记项，标签随之消失
    const w2 = mountI3(Comp, variant)
    await flushPromises()
    expect(stagedPrefillLabels('wp-i3')).toEqual([label])
    await w2.find('textarea.stub-textarea').setValue('用户写的说明')
    await flushPromises()
    expect((w2.emitted('save') ?? []).map((args) => String(args[0]))).toContain(`I3-disc-${variant}-book-value-matrix`)
    expect(stagedPrefillLabels('wp-i3')).toEqual([])
    w2.unmount()
  })

  it('整张底稿只读（Runtime Boundary）：保存带入的数据不补发', async () => {
    const { useI3Disclosure } = await import('../useI3Disclosure')
    const onSave = vi.fn()
    let disc!: any
    const w = mount(defineComponent({
      setup() {
        disc = useI3Disclosure(ref('wp-i3'), ref('p1'), ref(new Map()), {
          variant: ref('listed'), crossSheetAutoFill: ref(I3_AUTOFILL), onSave,
        })
        return () => null
      },
    }), { global: { provide: { [WorkpaperRuntimeContextKey as symbol]: { readonly: ref(true) } } } })
    disc.applyAutoFill({ persist: false })
    expect(stagedPrefillLabels('wp-i3')).toEqual(['I3 附注（上市）'])
    await saveStagedPrefill('wp-i3')
    expect(onSave).not.toHaveBeenCalled()
    w.unmount()
  })
})

// ── H1-1 分类预填 / H10-3 调整分录聚合 ───────────────────────────────────────────

const amounts = (n: number) => ({ begin: n, debit: 0, credit: 0, end: n, unadjusted: n })

describe('H1-1 分类预填', () => {
  async function setup() {
    const { useH1Adjudication } = await import('../useH1Adjudication')
    const { H1_FA_CATEGORIES } = await import('../h1CategoryClassify')
    const onSave = vi.fn()
    const cat = String(H1_FA_CATEGORIES[0])
    const categoryPrefill = ref({
      categories: [{ category: cat, cost: amounts(1000), dep: amounts(200), impair: amounts(0) }],
      totals: { cost1601: 1000, dep1602: 200, impair1603: 0 },
    })
    const scope = effectScope()
    const adj: any = scope.run(() => useH1Adjudication(ref('wp-h1'), ref('p1'), ref(new Map()) as any, {
      categoryPrefill: categoryPrefill as any, onSave, isReadonly: ref(false),
    }))
    await nextTick()
    const costRow = () => adj.costRows.value.find((r: any) => r.category === cat && !r.isSubtotal)
    return { adj, onSave, costRow, stop: () => scope.stop() }
  }

  it('打开登记、0 次保存；保存带入的数据三块行清单一起保存（含预填）后标签消失', async () => {
    const { onSave, costRow, stop } = await setup()
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-h1')).toEqual(['H1-1 审定表'])
    await saveStagedPrefill('wp-h1')
    const saved = Object.fromEntries(onSave.mock.calls.map((c: any[]) => [c[0], c[1]]))
    expect(Object.keys(saved)).toEqual(expect.arrayContaining(['H1-1-cost-rows', 'H1-1-dep-rows', 'H1-1-impair-rows']))
    expect(saved['H1-1-cost-rows'].find((r: any) => r.category === costRow().category).unadjusted).toBe(1000)
    expect(stagedPrefillLabels('wp-h1')).toEqual([])
    stop()
    expect(stagedPrefillLabels('wp-h1')).toEqual([])
  })

  it('第一次编辑（整块保存）后标签消失', async () => {
    const { adj, costRow, stop } = await setup()
    adj.updateCell('cost', costRow().rowId, 'aje', 5)
    expect(stagedPrefillLabels('wp-h1')).toEqual([])
    stop()
  })
})

describe('H10-3 调整分录聚合', () => {
  const ROWS = [{ id: 'a1', entryType: 'AJE', summary: '处置固定资产', debitAmount: 100, creditAmount: 0 }]

  async function setup() {
    const { useH10Adjustment, H10_ADJ_OVERLAY_ID } = await import('../useH10Adjustment')
    const debouncedSave = vi.fn()
    const allResponses = ref(new Map<string, any>([
      ['H10-adjustment-rows', { item_id: 'H10-adjustment-rows', remark: J(ROWS), conclusion: null }],
    ]))
    let adj!: any
    const w = mount(defineComponent({
      setup() {
        adj = useH10Adjustment({ allResponses, debouncedSave, isReadonly: ref(false) })
        return () => null
      },
    }), { global: { provide: { [WorkpaperRuntimeContextKey as symbol]: { wpId: ref('wp-h10') } } } })
    await nextTick()
    return { adj, w, debouncedSave, overlayId: H10_ADJ_OVERLAY_ID }
  }

  it('打开登记、0 次保存；保存带入的数据按正常回写保存 overlay 与审定表调整后标签消失', async () => {
    const { w, debouncedSave, overlayId } = await setup()
    expect(debouncedSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-h10')).toEqual(['H10-3 调整分录'])
    await saveStagedPrefill('wp-h10')
    const ids = debouncedSave.mock.calls.map((c: any[]) => c[0])
    expect(ids).toEqual(expect.arrayContaining([overlayId, 'H10-adj-rows']))
    const overlay = JSON.parse(debouncedSave.mock.calls.find((c: any[]) => c[0] === overlayId)![1].remark)
    expect(overlay.currentAje).not.toBe(0)
    expect(stagedPrefillLabels('wp-h10')).toEqual([])
    w.unmount()
  })

  it('第一次编辑分录（整块保存）后标签消失', async () => {
    const { adj, w } = await setup()
    adj.updateRow(adj.rows.value[0].rowId, { remark: '改' })
    expect(stagedPrefillLabels('wp-h10')).toEqual([])
    w.unmount()
  })
})

// ── H1-13 / H8-9 / I1-9 分配表：打开时自动拉的对方底稿数、H8 旧比例结构迁移 ───────────────

const PULLED: any = {
  productionCost: { amount: 100, message: 'ok', matchedLabel: '甲', status: 'ok' },
  sellingExpense: { amount: 200, message: 'ok', matchedLabel: '乙', status: 'ok' },
}

function mapOf(entries: Record<string, unknown>): Map<string, any> {
  const m = new Map<string, any>()
  for (const [k, v] of Object.entries(entries)) m.set(k, { item_id: k, conclusion: null, remark: typeof v === 'string' ? v : J(v) })
  return m
}

type AllocSave = (id: string, v: any) => void
// 组合式函数须在 effect scope 内同步调用才会登记 ⇒ 静态导入，不在 scope.run 里 await
const ALLOC_CASES = [
  {
    name: 'H1-13', label: 'H1-13 折旧分配', key: 'H1-13-counterpart-amounts',
    make: (m: any, onSave: AllocSave, isReadonly: any) => useH1DepreciationAlloc(ref('wp-alloc'), ref('p'), m, { onSave, isReadonly }),
    userWrite: (api: any) => api.saveNote('说明'),
  },
  {
    name: 'H8-9', label: 'H8-9 折旧分配', key: 'H8-9-counterpart-amounts',
    make: (m: any, onSave: AllocSave, isReadonly: any) => useH8DepreciationAlloc({
      wpId: ref('wp-alloc'), projectId: ref('p'), allResponses: m, onSave, isReadonly,
    }),
    userWrite: (api: any) => api.savePriorAssessment('Y', '一致'),
  },
  {
    name: 'I1-9', label: 'I1-9 摊销分配', key: 'I1-9-counterpart-amounts',
    make: (m: any, onSave: AllocSave, isReadonly: any) => useI1AmortizationAlloc({ wpId: ref('wp-alloc'), allResponses: m, onSave, isReadonly }),
    userWrite: (api: any) => api.savePriorAssessment('Y', '一致'),
  },
]

function setupAlloc(c: (typeof ALLOC_CASES)[number], entries: Record<string, unknown> | ReturnType<typeof ref<Map<string, any>>> = {}, readonly = false) {
  const saved: Array<[string, any]> = []
  const scope = effectScope()
  const map = 'value' in (entries as object) ? entries : ref(mapOf(entries as Record<string, unknown>))
  const api: any = scope.run(() => c.make(map, (id, v) => { saved.push([id, v]) }, ref(readonly)))
  return { api, saved, stop: () => scope.stop() }
}

describe.each(ALLOC_CASES)('$name 对方底稿数', (c) => {
  it('打开时自动拉取：登记、0 次保存；保存带入的数据补存一次后标签消失', async () => {
    const { api, saved, stop } = setupAlloc(c)
    api.applyCounterpartPull(PULLED, { persist: false })
    expect(saved).toEqual([])
    expect(stagedPrefillLabels('wp-alloc')).toEqual([c.label])
    await saveStagedPrefill('wp-alloc')
    const snaps = saved.filter(([id]) => id === c.key)
    expect(snaps).toHaveLength(1)
    expect(snaps[0][1].productionCost).toBe(100)
    expect(stagedPrefillLabels('wp-alloc')).toEqual([])
    stop()
  })

  it('第一次用户写补存后标签消失', () => {
    const { api, saved, stop } = setupAlloc(c)
    api.applyCounterpartPull(PULLED, { persist: false })
    c.userWrite(api)
    expect(saved[0][0]).toBe(c.key)
    expect(stagedPrefillLabels('wp-alloc')).toEqual([])
    stop()
  })

  it('只读：保存带入的数据不补存', async () => {
    const { api, saved, stop } = setupAlloc(c, {}, true)
    api.applyCounterpartPull(PULLED, { persist: false })
    await saveStagedPrefill('wp-alloc')
    expect(saved).toEqual([])
    stop()
  })

  it('重新载入（库里已有，别处存过）：以库为准，标签消失', async () => {
    const map = ref(mapOf({}))
    const { api, saved, stop } = setupAlloc(c, map)
    api.applyCounterpartPull(PULLED, { persist: false })
    expect(stagedPrefillLabels('wp-alloc')).toEqual([c.label])
    map.value = mapOf({ [c.key]: { _pulledAt: '2026-01-01T00:00:00Z', productionCost: 7 } })
    await nextTick()
    expect(stagedPrefillLabels('wp-alloc')).toEqual([])
    expect(saved).toEqual([])
    stop()
  })
})

describe('H8-9 旧比例结构迁移', () => {
  const LEGACY = [{ expenseType: '管理费用', allocRatio: 1, allocAmount: 500 }]

  it('打开迁移：登记、0 次保存；保存带入的数据存新结构后标签消失', async () => {
    const { saved, stop } = setupAlloc(ALLOC_CASES[1], { 'H8-9-alloc-rows': LEGACY })
    expect(saved).toEqual([])
    expect(stagedPrefillLabels('wp-alloc')).toEqual(['H8-9 折旧分配'])
    await saveStagedPrefill('wp-alloc')
    const rows = saved.filter(([id]) => id === 'H8-9-alloc-rows')
    expect(rows).toHaveLength(1)
    expect(rows[0][1].every((r: any) => 'category' in r)).toBe(true)
    expect(stagedPrefillLabels('wp-alloc')).toEqual([])
    stop()
  })
})

// ── H1-2 四表种子：宿主打开时只放进本地 Map ─────────────────────────────────────

const H1_FOUR_TABLE = {
  enabled: true,
  detail: {
    rows: [{
      category: '房屋及建筑物',
      source_codes: ['1601.01'],
      cost: { begin: 1000, debit: 100, credit: 0, end: 1100 },
      dep: { begin: 200, debit: 0, credit: 50, end: 250 },
      impair: { begin: 0, debit: 0, credit: 0, end: 0 },
    }],
    totals: { cost: 1100, dep: 250, impair: 0 },
  },
}

describe('H1-2 四表种子（GtH1FixedAssets 宿主）', () => {
  async function mountHost() {
    const GtH1FixedAssets = (await import('../../GtH1FixedAssets.vue')).default
    const w = shallowMount(GtH1FixedAssets as any, {
      props: {
        wpId: 'wp-h1fa', projectId: 'p1', sheetName: 'H1-2',
        htmlData: { allResponses: { 'H1-1-audit-note': { remark: '说明' } }, h1_four_table_prefill: H1_FOUR_TABLE },
      },
      global: { stubs: { 'el-skeleton': true, 'el-segmented': true, 'el-tag': true } },
    })
    await flushPromises()
    return w
  }
  const putItems = () => h.put.mock.calls.flatMap((c: any[]) => (c[1]?.items ?? []) as Array<{ item_id: string; remark: string }>)

  it('打开登记、0 次保存；保存带入的数据立即发出 H1-2 明细（含种子行）后标签消失', async () => {
    const w = await mountHost()
    expect(h.put, '打开即保存').not.toHaveBeenCalled()
    expect(stagedPrefillLabels('wp-h1fa')).toEqual(['H1-2 固定资产明细'])
    await saveStagedPrefill('wp-h1fa')
    const detail = putItems().find((it) => it.item_id === 'H1-2-rows')
    expect(detail, '未发出 H1-2 明细').toBeDefined()
    expect(JSON.parse(detail!.remark)[0]).toMatchObject({ category: '房屋及建筑物', costBeginUnadj: 1000 })
    expect(stagedPrefillLabels('wp-h1fa')).toEqual([])
    w.unmount()
  })

  it('H1-2 第一次编辑经宿主 saveResponse 整表保存后标签消失', async () => {
    const w = await mountHost()
    expect(stagedPrefillLabels('wp-h1fa')).toHaveLength(1)
    const saveResponse = (w.vm as any).$?.provides?.saveResponse as ((id: string, v: unknown) => void) | undefined
    expect(typeof saveResponse).toBe('function')
    saveResponse!('H1-2-rows', [{ assetName: '用户改过' }])
    expect(stagedPrefillLabels('wp-h1fa')).toEqual([])
    w.unmount()
  })
})
