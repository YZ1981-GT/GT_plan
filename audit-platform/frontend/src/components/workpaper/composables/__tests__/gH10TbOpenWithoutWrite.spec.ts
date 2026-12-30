/**
 * 打开底稿不写库：G8~G14、H10 审定表挂载时从试算表取数只更新显示，挂载发布审定数只发事件
 * （spec page-4xx-and-open-without-write R2.1）。
 *
 * 原写法 onMounted → loadTrialBalanceFromApi → updateTrialBalance → debouncedSave，
 * G8/G11/H10 挂载还存 `*-1-adjudicated-amount` ⇒ 只是打开页签就写 2 条（医疗器械巡检 G11/G14/H10）。
 * 「刷新TB / 从 TB 取数」、编辑、发布照旧保存。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { WorkpaperRuntimeContextKey } from '../useWorkpaperScaffold'
import { G9_ACCOUNT_CODE } from '../g9Constants'
import { G10_ACCOUNT_CODE } from '../g10Constants'
import { G13_ADJUDICATION_ITEMS, isG13AdjRowInTotal } from '../g13Constants'
import { G13_AJE_ADJ_OVERLAY_ID } from '../g13AdjStorage'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/eventBus', () => ({ eventBus: { emit: vi.fn(), on: vi.fn(), off: vi.fn() } }))

const TB_AMOUNT = 1234.5
const ALL_CODES = ['1503', G9_ACCOUNT_CODE, G10_ACCOUNT_CODE, '6111', '6103', '6101', '6702', '6115']

vi.mock('@/services/trialBalanceRows', async (orig) => {
  const real: any = await orig()
  return {
    ...real,
    fetchTrialBalanceRows: vi.fn(async (_pid: string, q: { accountPrefix?: string } = {}) => {
      const codes = q.accountPrefix ? [q.accountPrefix] : ALL_CODES
      return {
        rows: codes.map((code) => ({
          standard_account_code: code,
          account_name: code,
          unadjusted_amount: TB_AMOUNT,
          direction: 'credit',
        })),
      }
    }),
  }
})

interface Case {
  code: string
  load: () => Promise<(opts: any) => any>
  /** 按钮怎么调取数（G12/G14 传 true 表示手动；其余缺省即手动） */
  manualArgs: unknown[]
  tbItem: string
  /** 挂载时本会发布审定数的（检查只发事件不保存） */
  adjudicatedItem?: string
}

const CASES: Case[] = [
  { code: 'G8', load: async () => (await import('../useG8Adjudication')).useG8Adjudication, manualArgs: [], tbItem: 'G8-adj-tb', adjudicatedItem: 'G8-1-adjudicated-amount' },
  { code: 'G9', load: async () => (await import('../useG9Adjudication')).useG9Adjudication, manualArgs: [], tbItem: 'G9-adj-tb' },
  { code: 'G10', load: async () => (await import('../useG10Adjudication')).useG10Adjudication, manualArgs: [], tbItem: 'G10-adj-tb' },
  { code: 'G11', load: async () => (await import('../useG11Adjudication')).useG11Adjudication, manualArgs: [], tbItem: 'G11-adj-tb', adjudicatedItem: 'G11-1-adjudicated-amount' },
  { code: 'G12', load: async () => (await import('../useG12Adjudication')).useG12Adjudication, manualArgs: [true], tbItem: 'G12-adj-tb' },
  { code: 'G13', load: async () => (await import('../useG13Adjudication')).useG13Adjudication, manualArgs: [], tbItem: 'G13-adj-tb', adjudicatedItem: 'G13-1-adjudicated-amount' },
  { code: 'G14', load: async () => (await import('../useG14Adjudication')).useG14Adjudication, manualArgs: [true], tbItem: 'G14-adj-tb' },
  { code: 'H10', load: async () => (await import('../useH10Adjudication')).useH10Adjudication, manualArgs: [], tbItem: 'H10-adj-tb', adjudicatedItem: 'H10-1-adjudicated-amount' },
]

async function mountAdj(useAdj: (opts: any) => any, allResponses = ref(new Map<string, any>())) {
  const debouncedSave = vi.fn((id: string, d: any) => {
    const prev = allResponses.value.get(id) ?? { item_id: id, conclusion: null, remark: null }
    allResponses.value.set(id, { ...prev, ...d, item_id: id })
  })
  let adj: any
  const Host = defineComponent({
    setup() {
      adj = useAdj({
        wpId: ref('wp1'),
        projectId: ref('p1'),
        allResponses,
        debouncedSave,
        isReadonly: ref(false),
      })
      return () => h('div')
    },
  })
  const wrapper = mount(Host, {
    global: { provide: { [WorkpaperRuntimeContextKey as symbol]: { year: 2025 } } },
  })
  await vi.advanceTimersByTimeAsync(3000)
  return { adj, debouncedSave, allResponses, wrapper }
}

const savedIds = (fn: ReturnType<typeof vi.fn>) => fn.mock.calls.map((c: any[]) => c[0])

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

describe.each(CASES)('$code 审定表打开', (c) => {
  it('挂载：试算表数进内存、0 次保存；挂载发布只发事件', async () => {
    const events: any[] = []
    const onEvt = (e: Event) => events.push((e as CustomEvent).detail)
    window.addEventListener('substantive:adjudicated', onEvt)
    const { eventBus } = await import('@/utils/eventBus')
    vi.mocked(eventBus.emit).mockClear()
    const { adj, debouncedSave, wrapper } = await mountAdj(await c.load())
    window.removeEventListener('substantive:adjudicated', onEvt)

    expect(savedIds(debouncedSave)).toEqual([])
    expect(adj.trialBalanceAmount.value).toBe(TB_AMOUNT)
    if (c.adjudicatedItem) {
      const emitted = events.length + vi.mocked(eventBus.emit).mock.calls.filter((x) => x[0] === 'substantive:adjudicated').length
      expect(emitted).toBeGreaterThan(0)
    }
    wrapper.unmount()
  })

})

// G13 页面没有取数按钮（只能手填试算表数），不在此列
describe.each(CASES.filter((c) => c.code !== 'G13'))('$code 取数按钮', (c) => {
  it('点「刷新TB / 从 TB 取数」照旧保存试算表数', async () => {
    const { adj, debouncedSave, wrapper } = await mountAdj(await c.load())
    await adj.loadTrialBalanceFromApi(...c.manualArgs)
    expect(savedIds(debouncedSave)).toContain(c.tbItem)
    wrapper.unmount()
  })
})

it('G13 手填试算表数照旧保存', async () => {
  const { useG13Adjudication } = await import('../useG13Adjudication')
  const { adj, debouncedSave, wrapper } = await mountAdj(useG13Adjudication)
  adj.updateTrialBalance(88)
  expect(savedIds(debouncedSave)).toContain('G13-adj-tb')
  wrapper.unmount()
})

describe('G13 合计变动', () => {
  const mainKey = G13_ADJUDICATION_ITEMS.find((d) => d.kind !== 'ofWhich' && isG13AdjRowInTotal(d.kind))!.rowKey

  it('数据载入引起的合计变动只发事件；本页签有过用户写之后才存审定合计', async () => {
    const { useG13Adjudication } = await import('../useG13Adjudication')
    const { adj, debouncedSave, allResponses, wrapper } = await mountAdj(useG13Adjudication)

    allResponses.value = new Map([[G13_AJE_ADJ_OVERLAY_ID, { item_id: G13_AJE_ADJ_OVERLAY_ID, remark: JSON.stringify({ [mainKey]: 100 }), conclusion: null }]])
    await vi.advanceTimersByTimeAsync(2000)
    expect(adj.totalRow.value.currentAudited).toBe(100)
    expect(savedIds(debouncedSave)).not.toContain('G13-1-adjudicated-amount')

    adj.updateAuditNote('说明')
    allResponses.value.set(G13_AJE_ADJ_OVERLAY_ID, { item_id: G13_AJE_ADJ_OVERLAY_ID, remark: JSON.stringify({ [mainKey]: 200 }), conclusion: null })
    await vi.advanceTimersByTimeAsync(2000)
    expect(savedIds(debouncedSave)).toContain('G13-1-adjudicated-amount')
    wrapper.unmount()
  })
})

describe('G11 / H10 编辑行仍保存审定合计', () => {
  it('G11 updateField → 保存 G11-1-adjudicated-amount', async () => {
    const { useG11Adjudication } = await import('../useG11Adjudication')
    const { adj, debouncedSave, wrapper } = await mountAdj(useG11Adjudication)
    const row = adj.dataRows.value.find((r: any) => r.rowKey !== 'total' && !String(r.rowKey).endsWith('_subtotal'))
    adj.updateField(row.rowKey, 'currentUnadjusted', 50)
    await vi.advanceTimersByTimeAsync(2000)
    expect(savedIds(debouncedSave)).toContain('G11-1-adjudicated-amount')
    wrapper.unmount()
  })

  it('H10 updateField → 保存 H10-1-adjudicated-amount', async () => {
    const { useH10Adjudication } = await import('../useH10Adjudication')
    const { adj, debouncedSave, wrapper } = await mountAdj(useH10Adjudication)
    const row = adj.dataRows.value.find((r: any) => r.rowKey !== 'total' && !r.isSubtotal)
    adj.updateField(row.rowKey, 'currentUnadjusted', 50)
    await vi.advanceTimersByTimeAsync(2000)
    expect(savedIds(debouncedSave)).toContain('H10-1-adjudicated-amount')
    wrapper.unmount()
  })
})
