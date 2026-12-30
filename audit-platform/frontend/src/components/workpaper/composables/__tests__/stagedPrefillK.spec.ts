/**
 * K 组 / N4 宿主接入「自动带入但还没保存」登记表（spec page-4xx-and-open-without-write R4.4）。
 *
 * 判据（每个宿主）：①打开（有带入数据）后 `stagedPrefillLabels(wpId)` 含它的标签，打开期间 0 次保存
 * ②`saveStagedPrefill(wpId)` 发出含暂存值的保存，标签消失 ③第一次用户写之后标签消失
 * ④没有带入数据（只有默认骨架 / 与已存值相同）不登记。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, reactive, ref } from 'vue'
import { flushPromises, mount, shallowMount, type VueWrapper } from '@vue/test-utils'

const debouncedSaveK3 = vi.hoisted(() => vi.fn())
const bringIn = vi.hoisted(() => ({ opts: null as any }))

vi.mock('element-plus', async () => ({
  ...(await vi.importActual<Record<string, unknown>>('element-plus')),
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn(), prompt: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(() => Promise.resolve({})), put: vi.fn() } }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(() => Promise.resolve()) }),
  useRoute: () => ({ params: {}, query: {}, path: '/', name: 'wp' }),
}))
vi.mock('@/components/workpaper/composables/useK3FormData', () => ({
  useK3FormData: () => ({ writebackTB: vi.fn(), debouncedSave: debouncedSaveK3 }),
}))
vi.mock('@/composables/useAuditContext', () => ({ useAuditContext: () => ({ year: ref(2025) }) }))
vi.mock('@/components/workpaper/composables/useAdjudicationBringIn', () => ({
  useAdjudicationBringIn: (opts: any) => {
    bringIn.opts = opts
    return {
      adjPull: { matches: ref([]), loading: ref(false), error: ref(null) },
      visible: ref(false), rowOptions: ref([]), open: vi.fn(), apply: vi.fn(),
    }
  },
}))

import { _clearStagedPrefill, saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'
import { flushPendingWrites } from '../../sync/pendingWrites'
import { useK1Adjudication } from '../useK1Adjudication'
import { useK1DisclosureListed } from '../useK1DisclosureListed'
import { useK1DisclosureSoe } from '../useK1DisclosureSoe'
import { K1_DISC_STORAGE_KEY, K1_SOE_DISC_STORAGE_KEY } from '../k1DisclosureModel'
import { useK2Adjudication } from '../useK2Adjudication'
import { useK7Adjudication } from '../useK7Adjudication'
import { useK8Adjudication } from '../useK8Adjudication'
import { useK9Adjudication } from '../useK9Adjudication'
import { useK10Adjudication } from '../useK10Adjudication'
import { useK11Adjudication } from '../useK11Adjudication'
import { useK12Adjudication } from '../useK12Adjudication'
import { useK13Adjudication } from '../useK13Adjudication'
import { useN4Adjudication } from '../useN4Adjudication'
import K1TabBadDebtCalc from '../../k1/impairment/K1TabBadDebtCalc.vue'
import K3TabAdjudication from '../../k3/core/K3TabAdjudication.vue'
import K12TabDisclosureListed from '../../k12/core/K12TabDisclosureListed.vue'
import K12TabDisclosureSoe from '../../k12/core/K12TabDisclosureSoe.vue'
import K13TabDisclosureListed from '../../k13/core/K13TabDisclosureListed.vue'
import K13TabDisclosureSoe from '../../k13/core/K13TabDisclosureSoe.vue'

const J = JSON.stringify
const WP = 'wp-k'

const scopes: Array<ReturnType<typeof effectScope>> = []
const wrappers: VueWrapper<any>[] = []

/** 在 effect scope 里实例化 composable（登记随 scope 注销） */
function inScope<T>(fn: () => T): { api: T; stop: () => void } {
  const scope = effectScope()
  scopes.push(scope)
  return { api: scope.run(fn)!, stop: () => scope.stop() }
}

function track<W extends VueWrapper<any>>(w: W): W {
  wrappers.push(w)
  return w
}

async function settle() {
  await nextTick()
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
}

function mapOf(entries: Record<string, string>): Map<string, any> {
  return new Map(Object.entries(entries).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))
}

afterEach(() => {
  for (const w of wrappers.splice(0)) w.unmount()
  for (const s of scopes.splice(0)) s.stop()
  _clearStagedPrefill()
  debouncedSaveK3.mockClear()
})

// ─── K1-1 审定表 ────────────────────────────────────────────────────────────

describe('K1 审定表（prefillOnOpen）', () => {
  const PREFILL = { receivable_total: { opening: 10, closing: 30, debit: 25, credit: 5 } }

  function setup() {
    const onSave = vi.fn()
    const allResponses = ref(new Map<string, any>())
    const { api, stop } = inScope(() => useK1Adjudication({ wpId: ref(WP), projectId: ref('p1'), allResponses, onSave }))
    const ids = () => onSave.mock.calls.map((c: any[]) => c[0])
    return { api, onSave, ids, stop }
  }

  it('打开带四表预填：登记「K1 审定表」、0 次保存；保存带入的数据后补存预填格并消失', async () => {
    const { api, onSave, ids, stop } = setup()
    api.prefillOnOpen(PREFILL)
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual(['K1 审定表'])
    await saveStagedPrefill(WP)
    expect(ids()).toEqual(expect.arrayContaining(['K1-1-receivable-r1-unadj', 'K1-1-audited-receivable']))
    expect(onSave.mock.calls.find((c: any[]) => c[0] === 'K1-1-receivable-r1-unadj')?.[1]).toEqual({ remark: '30' })
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
    expect(stagedPrefillLabels(WP)).toEqual([])
  })

  it('第一次用户写后提示消失', () => {
    const { api, stop } = setup()
    api.prefillOnOpen(PREFILL)
    expect(stagedPrefillLabels(WP)).toEqual(['K1 审定表'])
    api.writeRowField('receivable', 'r1', 'aje', 5)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('没有四表预填（只补默认组合名称）不提示', () => {
    const { api, onSave, stop } = setup()
    api.prefillOnOpen(null)
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })
})

// ─── K1-8 坏账准备测算 ──────────────────────────────────────────────────────

describe('K1 坏账准备测算（K1-8 测算合计）', () => {
  const CALC = J({
    version: 2,
    singleRows: [{ rowId: 's1', label: '甲公司', auditedBalance: 1000, lossRate: 0.1, bookProvision: 0 }],
  })

  async function mountCalc(entries: Record<string, string>) {
    const allResponses = mapOf(entries)
    const w = track(shallowMount(K1TabBadDebtCalc, {
      props: { wpId: WP, projectId: 'p1', allResponses, isReadonly: false },
      global: { stubs: { 'el-table': { template: '<div />' }, 'el-table-column': { template: '<div />' } } },
    }))
    await settle()
    const saves = () => (w.emitted('save') ?? []) as any[][]
    return { w, saves }
  }

  it('打开：合计只进内存并登记；保存带入的数据只补存测算合计，提示消失', async () => {
    const { saves } = await mountCalc({ 'K1-8-bad-debt-calc': CALC })
    expect(saves()).toEqual([])
    expect(stagedPrefillLabels(WP)).toEqual(['K1 坏账准备测算'])
    await saveStagedPrefill(WP)
    expect(saves()).toEqual([['K1-8-calc-provision-total', { remark: '100' }]])
    expect(stagedPrefillLabels(WP)).toEqual([])
  })

  it('用户保存测算后提示消失', async () => {
    const { w } = await mountCalc({ 'K1-8-bad-debt-calc': CALC })
    expect(stagedPrefillLabels(WP)).toEqual(['K1 坏账准备测算'])
    ;(w.vm as any).persist()
    expect(stagedPrefillLabels(WP)).toEqual([])
  })

  it('库里的合计与现算相同 / 测算表为空：不提示', async () => {
    await mountCalc({ 'K1-8-bad-debt-calc': CALC, 'K1-8-calc-provision-total': '100' })
    expect(stagedPrefillLabels(WP)).toEqual([])
    wrappers.splice(0).forEach((x) => x.unmount())
    await mountCalc({})
    expect(stagedPrefillLabels(WP)).toEqual([])
  })
})

// ─── K1 附注（上市 / 国企）首次取数 ─────────────────────────────────────────

describe.each([
  ['K1 附注（上市）', useK1DisclosureListed, K1_DISC_STORAGE_KEY],
  ['K1 附注（国企）', useK1DisclosureSoe, K1_SOE_DISC_STORAGE_KEY],
] as const)('%s（initialFillFromSources）', (label, useDisc, storageKey) => {
  const DETAIL = J([
    { id: 'd1', counterparty: '甲公司', nature: '保证金、押金', beginBalance: 300, endBalance: 500, badDebtProvision: 25, stage: 1 },
  ])

  function setup(entries: Record<string, string>) {
    const onSave = vi.fn()
    const { api, stop } = inScope(() => (useDisc as any)({
      wpId: ref(WP), projectId: ref('p1'), allResponses: ref(mapOf(entries)), isReadonly: ref(false), onSave,
    }))
    return { disc: api as any, onSave, stop }
  }

  it('源底稿有数：取数只进内存并登记；保存带入的数据整份保存，提示消失', async () => {
    const { disc, onSave, stop } = setup({ 'K1-2-detail-rows': DETAIL, 'K1-1-audited-baddebt': '25' })
    expect(disc.initialFillFromSources()).toBe(true)
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual([label])
    await saveStagedPrefill(WP)
    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0]).toBe(storageKey)
    expect(String(onSave.mock.calls[0][1])).toContain('甲公司')
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('第一次用户写后提示消失', () => {
    const { disc, stop } = setup({ 'K1-2-detail-rows': DETAIL })
    disc.initialFillFromSources()
    expect(stagedPrefillLabels(WP)).toEqual([label])
    disc.updateNoteSection('balanceChange', '本期新增')
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('源底稿全空（只换出空表骨架）：不提示', () => {
    const { disc, stop } = setup({})
    expect(disc.initialFillFromSources()).toBe(true)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })
})

// ─── K2-1 审定表 ────────────────────────────────────────────────────────────

describe('K2 审定表（四表预填 / 迁移只进内存）', () => {
  const PREFILL = [
    { name: '待摊费用', code: '1901.01', opening_balance: 100, closing_balance: 250 },
    { name: '待抵扣进项税', code: '1901.02', opening_balance: 0, closing_balance: 80 },
  ]

  function setup(prefill?: any[]) {
    const saved: Array<[string, string]> = []
    const { api, stop } = inScope(() => useK2Adjudication(ref(new Map()) as any, {
      prefill: ref(prefill) as any,
      wpId: ref(WP),
      isReadonly: ref(false),
      onSave: (id, v) => { saved.push([id, String(v)]) },
    }))
    return { api, saved, stop }
  }

  it('打开：登记「K2 审定表」、0 次保存；保存带入的数据补存行清单与预填值，提示消失', async () => {
    const { api, saved, stop } = setup(PREFILL)
    expect(saved).toEqual([])
    expect(stagedPrefillLabels(WP)).toEqual(['K2 审定表'])
    await saveStagedPrefill(WP)
    const r1 = api.rows.value[0].rowKey
    const keys = saved.map(([k]) => k)
    expect(keys).toEqual(expect.arrayContaining(['K2-1-rows', `K2-1-${r1}-unadj`]))
    expect(saved.find(([k]) => k === `K2-1-${r1}-unadj`)?.[1]).toBe('250')
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('第一次用户写后提示消失', () => {
    const { api, stop } = setup(PREFILL)
    expect(stagedPrefillLabels(WP)).toEqual(['K2 审定表'])
    api.updateField(api.rows.value[0].rowKey, 'aje', 5)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('没有预填：不提示', () => {
    const { stop } = setup(undefined)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })
})

// ─── K3-1 审定表（组件：预填格 + 审定合计） ─────────────────────────────────

describe('K3 审定表（K3TabAdjudication）', () => {
  const PREFILL = [
    { name: '押金', opening_balance: 10, closing_balance: 30 },
    { name: '往来款', opening_balance: 0, closing_balance: 70 },
  ]

  async function mountTab(prefill: typeof PREFILL | null) {
    const allResponses = reactive(new Map<string, any>())
    const w = track(shallowMount(K3TabAdjudication, {
      props: {
        wpId: WP, projectId: 'p1', allResponses,
        tbData: { unadjusted2241: 0, audited2241: 0 },
        prefill: prefill ?? undefined,
        isReadonly: false,
      },
      global: {
        provide: { openReviewDialog: () => {} },
        stubs: { 'el-table': { template: '<div />' }, 'el-table-column': { template: '<div />' } },
      },
    }))
    await nextTick()
    await nextTick()
    const savedIds = () => (w.emitted('save') ?? []).map((e: any[]) => e[0])
    const totalSaves = () => debouncedSaveK3.mock.calls.filter((c: any[]) => c[0] === 'K3-1-audited-total')
    return { w, savedIds, totalSaves }
  }

  it('打开：登记「K3 审定表」、0 次保存；保存带入的数据补存预填格与合计，提示消失', async () => {
    const { savedIds, totalSaves } = await mountTab(PREFILL)
    expect(savedIds()).toEqual([])
    expect(debouncedSaveK3).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual(['K3 审定表'])
    await saveStagedPrefill(WP)
    expect(savedIds()).toEqual(expect.arrayContaining(['K3-1-nature-count', 'K3-1-nature-r0-unadj', 'K3-1-nature-r1-unadj']))
    expect(totalSaves()).toEqual([['K3-1-audited-total', { remark: '100' }]])
    expect(stagedPrefillLabels(WP)).toEqual([])
  })

  it('预填在挂载之后才到：同样登记', async () => {
    const { w, savedIds } = await mountTab(null)
    expect(stagedPrefillLabels(WP)).toEqual([])
    await w.setProps({ prefill: PREFILL })
    await nextTick()
    await nextTick()
    expect(savedIds()).toEqual([])
    expect(stagedPrefillLabels(WP)).toEqual(['K3 审定表'])
  })

  it('第一次用户写（审计结论）后提示消失', async () => {
    const { w } = await mountTab(PREFILL)
    expect(stagedPrefillLabels(WP)).toEqual(['K3 审定表'])
    ;(w.vm as any).saveConclusion()
    expect(stagedPrefillLabels(WP)).toEqual([])
  })
})

// ─── K7~K13 审定表：预填建行 ────────────────────────────────────────────────

const PREFILL_ROWS = [
  { name: '项目甲', unadjustedDebit: 100, unadjustedCredit: 0 },
  { name: '项目乙', unadjustedDebit: 0, unadjustedCredit: 50 },
]

describe.each([
  ['K8', useK8Adjudication],
  ['K9', useK9Adjudication],
  ['K10', useK10Adjudication],
  ['K11', useK11Adjudication],
  ['K12', useK12Adjudication],
  ['K13', useK13Adjudication],
] as const)('%s 审定表（预填建行）', (code, useAdj) => {
  function setup(prefill: any[]) {
    const onSave = vi.fn()
    const { api, stop } = inScope(() => (useAdj as any)({
      allResponses: ref(new Map()), projectId: ref('p1'), wpId: ref(WP), isReadonly: ref(false),
      prefill: ref(prefill), onSave,
    }))
    return { adj: api as any, onSave, stop }
  }

  it(`打开：登记「${code} 审定表」、0 次保存；保存带入的数据存行清单与审定合计，提示消失`, async () => {
    const { onSave, stop } = setup(PREFILL_ROWS)
    await settle()
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual([`${code} 审定表`])
    await saveStagedPrefill(WP)
    const ids = onSave.mock.calls.map((c: any[]) => c[0])
    expect(ids).toEqual(expect.arrayContaining([`${code}-1-rows`, `${code}-1-audited-total`]))
    const rows = onSave.mock.calls.find((c: any[]) => c[0] === `${code}-1-rows`)?.[1]
    expect(J(rows)).toContain('项目甲')
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('切在线编辑前（写入屏障）也补存行清单，提示消失', async () => {
    const { onSave, stop } = setup(PREFILL_ROWS)
    await settle()
    await flushPendingWrites()
    expect(onSave.mock.calls.map((c: any[]) => c[0])).toContain(`${code}-1-rows`)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('第一次用户写后提示消失；没有预填不提示', async () => {
    const a = setup(PREFILL_ROWS)
    await settle()
    expect(stagedPrefillLabels(WP)).toEqual([`${code} 审定表`])
    a.adj.updateCell(a.adj.rows.value[0].rowKey, 'aje', 10)
    expect(stagedPrefillLabels(WP)).toEqual([])
    a.stop()
    const b = setup([])
    await settle()
    expect(stagedPrefillLabels(WP)).toEqual([])
    b.stop()
  })
})

describe('K7 审定表（预填建行）', () => {
  function setup(prefill: any[]) {
    const saveResponse = vi.fn().mockResolvedValue(undefined)
    const { api, stop } = inScope(() => useK7Adjudication({
      allResponses: ref(new Map()), prefill: ref(prefill), saveResponse, wpId: ref(WP), isReadonly: ref(false),
    }))
    return { adj: api as any, saveResponse, stop }
  }

  it('打开：登记「K7 审定表」、0 次保存；保存带入的数据存行清单与审定合计，提示消失', async () => {
    const { saveResponse, stop } = setup([{ name: '政府补助甲', opening_balance: 10, closing_balance: 30 }])
    await settle()
    expect(saveResponse).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual(['K7 审定表'])
    await saveStagedPrefill(WP)
    const ids = saveResponse.mock.calls.map((c: any[]) => c[0])
    expect(ids).toEqual(expect.arrayContaining(['K7-1-rows', 'K7-1-audited-total']))
    expect(String(saveResponse.mock.calls.find((c: any[]) => c[0] === 'K7-1-rows')?.[1]?.remark)).toContain('政府补助甲')
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('第一次用户写后提示消失；没有预填不提示', async () => {
    const a = setup([{ name: '政府补助甲', opening_balance: 10, closing_balance: 30 }])
    await settle()
    expect(stagedPrefillLabels(WP)).toEqual(['K7 审定表'])
    a.adj.updateCell(a.adj.rows.value[0].rowKey, 'aje', 5)
    expect(stagedPrefillLabels(WP)).toEqual([])
    a.stop()
    const b = setup([])
    await settle()
    expect(stagedPrefillLabels(WP)).toEqual([])
    b.stop()
  })

  it('宿主没传 wpId（拿不到只读标志）：切在线编辑前的写入屏障不补存，保持原行为', async () => {
    const saveResponse = vi.fn().mockResolvedValue(undefined)
    const { stop } = inScope(() => useK7Adjudication({
      allResponses: ref(new Map()), prefill: ref([{ name: '政府补助甲', opening_balance: 10, closing_balance: 30 }]), saveResponse,
    }))
    await settle()
    await flushPendingWrites()
    expect(saveResponse).not.toHaveBeenCalled()
    stop()
  })
})

// ─── N4 审定表：打开时静默带入四表 ──────────────────────────────────────────

describe('N4 审定表（pullFromTB persist:false）', () => {
  function setup() {
    const onSave = vi.fn()
    const allResponses = ref(new Map<string, any>())
    const { api, stop } = inScope(() => useN4Adjudication({
      allResponses, projectId: ref('p1'), wpId: ref(WP), isReadonly: ref(false), onSave,
    }))
    const cityTax = () => api.rows.value.find((x: any) => x.taxType === '城市维护建设税')!
    return { adj: api, onSave, allResponses, cityTax, stop }
  }

  it('静默带入：登记「N4 审定表」、0 次保存；保存带入的数据存行清单，提示消失', async () => {
    const { adj, onSave, stop } = setup()
    adj.pullFromTB({ prefill: { 城市维护建设税: 700 } }, { persist: false })
    expect(onSave).not.toHaveBeenCalled()
    expect(stagedPrefillLabels(WP)).toEqual(['N4 审定表'])
    await saveStagedPrefill(WP)
    const rows = onSave.mock.calls.find((c: any[]) => c[0] === 'N4-1-rows')?.[1]
    expect(rows.find((r: any) => r.taxType === '城市维护建设税')?.unadjusted).toBe(700)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('保存别的字段（行清单没存、allResponses 变化）后仍提示；第一次改格后消失', async () => {
    const { adj, allResponses, cityTax, stop } = setup()
    adj.pullFromTB({ prefill: { 城市维护建设税: 700 } }, { persist: false })
    allResponses.value = mapOf({ 'N4-1-audit-note': '说明' })
    await settle()
    expect(stagedPrefillLabels(WP)).toEqual(['N4 审定表'])
    adj.updateCell(cityTax().rowKey, 'aje', 1)
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })

  it('四表没有可带入的数：不提示', () => {
    const { adj, stop } = setup()
    adj.pullFromTB({ prefill: {} }, { persist: false })
    expect(stagedPrefillLabels(WP)).toEqual([])
    stop()
  })
})

// ─── K12 / K13 附注页签：挂载回填行 ─────────────────────────────────────────

const K_STUBS = {
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-card': { template: '<div><slot name="header" /><slot /></div>' },
  'el-input': {
    props: ['modelValue', 'type'],
    emits: ['update:modelValue', 'change'],
    template: '<textarea v-if="type === \'textarea\'" class="stub-textarea" :value="modelValue" '
      + '@input="$emit(\'update:modelValue\', $event.target.value)" @change="$emit(\'change\', $event.target.value)" /><span v-else />',
  },
  'el-table': true, 'el-table-column': true, 'el-icon': true, 'el-tooltip': true, 'el-tag': true, 'el-alert': true,
  WpAmountInput: true, GtIndexChip: true, GtReviewTrigger: true,
}

describe.each([
  ['K12 附注（上市）', 'listed', K12TabDisclosureListed, 'K12-1-rows', [{ name: '捐赠利得', audited: 800, priorAudited: 300 }], 1],
  ['K12 附注（国企）', 'soe', K12TabDisclosureSoe, 'K12-1-rows', [{ name: '捐赠利得', audited: 800, priorAudited: 300 }], 1],
  ['K13 附注（上市）', 'listed', K13TabDisclosureListed, 'K13-1-rows', [{ name: '罚款滞纳金支出', audited: 300 }, { name: '对外赔偿支出', audited: 10 }], 2],
  ['K13 附注（国企）', 'soe', K13TabDisclosureSoe, 'K13-1-rows', [{ name: '罚款滞纳金支出', audited: 300 }, { name: '对外赔偿支出', audited: 10 }], 2],
] as const)('%s', (label, variant, Comp, srcKey, srcRows, stagedCount) => {
  async function mountTab(extra: Record<string, string> = {}) {
    const allResponses = mapOf({ [srcKey]: J(srcRows), ...extra })
    const w = track(mount(Comp as any, {
      props: { wpId: WP, projectId: 'p1', allResponses, isReadonly: false, applicableStandards: [`${variant}_standalone`] },
      global: { stubs: K_STUBS },
    }))
    await flushPromises()
    const saves = () => (w.emitted('save') ?? []).map((args) => String(args[0]))
    return { w, saves }
  }

  it('打开：回填行只进内存并登记；保存带入的数据补存回填行，提示消失', async () => {
    const { saves } = await mountTab()
    expect(saves()).toEqual([])
    expect(stagedPrefillLabels(WP)).toEqual([label])
    await saveStagedPrefill(WP)
    expect(saves().length, saves().join(', ')).toBe(stagedCount)
    expect(new Set(saves()).size).toBe(stagedCount)
    expect(stagedPrefillLabels(WP)).toEqual([])
  })

  it('第一次用户写（附注说明）后提示消失', async () => {
    const { w } = await mountTab()
    expect(stagedPrefillLabels(WP)).toEqual([label])
    await w.find('textarea.stub-textarea').setValue('用户改的说明')
    await flushPromises()
    expect(stagedPrefillLabels(WP)).toEqual([])
  })
})

it('K12 附注（上市）：回填值与已存行相同 ⇒ 不提示', async () => {
  const allResponses = mapOf({
    'K12-1-rows': J([{ name: '捐赠利得', audited: 800, priorAudited: 300 }]),
    'K12-disc-listed-row-1': J({ currentAmount: 800, priorAmount: 300, nonRecurringAmount: 0, remark: '' }),
  })
  track(mount(K12TabDisclosureListed as any, {
    props: { wpId: WP, projectId: 'p1', allResponses, isReadonly: false, applicableStandards: ['listed_standalone'] },
    global: { stubs: K_STUBS },
  }))
  await flushPromises()
  expect(stagedPrefillLabels(WP)).toEqual([])
})
