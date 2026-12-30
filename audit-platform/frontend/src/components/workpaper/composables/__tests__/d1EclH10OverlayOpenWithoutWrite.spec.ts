/**
 * 打开底稿不写库：D1-15 ECL 合计、H10-3 调整分录聚合（overlay）打开时只放内存
 * （spec page-4xx-and-open-without-write R2.1 / R2.2）。
 *
 * 医疗器械巡检：打开 D1 写了三条 `D1-ecl-total-*`（值 0）；打开 H10-3 写了 `H10-adj-overlay` 与 `H10-adj-rows`。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

const ids = (fn: ReturnType<typeof vi.fn>) => fn.mock.calls.flatMap((c: any[]) => (c[0] as any[]).map((it) => it.item_id))

describe('D1-15 ECL 合计', () => {
  async function setup() {
    const { useD1EclCalc } = await import('../useD1EclCalc')
    const saveImmediate = vi.fn()
    const debouncedSave = vi.fn()
    const rows = [{ id: 'r1', debtor: '甲', balance: 1000, lossRate: 0.1, actualProvision: 50 }]
    const allResponses = ref(new Map<string, any>([
      ['D1-ecl-portfolio-rows', { item_id: 'D1-ecl-portfolio-rows', remark: JSON.stringify(rows), conclusion: null }],
    ]))
    const scope = effectScope()
    const ecl: any = scope.run(() => useD1EclCalc({
      allResponses, wpId: ref('wp1'), projectId: ref('p1'), saveImmediate, debouncedSave, isReadonly: ref(false),
    }))
    ecl.hydrate()
    await nextTick()
    await vi.advanceTimersByTimeAsync(3000)
    return { ecl, saveImmediate, debouncedSave, stop: () => scope.stop() }
  }

  it('打开（hydrate）后合计变化不保存', async () => {
    const { saveImmediate, debouncedSave, stop } = await setup()
    expect(saveImmediate).not.toHaveBeenCalled()
    expect(debouncedSave).not.toHaveBeenCalled()
    stop()
  })

  it('第一次用户写（改审计说明）后补存当时的三条合计', async () => {
    const { ecl, saveImmediate, stop } = await setup()
    ecl.auditNote.value = '说明'
    ecl.saveAuditNote()
    await vi.advanceTimersByTimeAsync(3000)
    expect(ids(saveImmediate)).toEqual(expect.arrayContaining([
      'D1-ecl-total-should-provision', 'D1-ecl-total-actual-provision', 'D1-ecl-total-difference',
    ]))
    stop()
  })

  it('改行：行与合计都保存', async () => {
    const { ecl, saveImmediate, stop } = await setup()
    ecl.updateRow('portfolio', 0, 'balance', 2000)
    await vi.advanceTimersByTimeAsync(3000)
    expect(ids(saveImmediate)).toEqual(expect.arrayContaining(['D1-ecl-portfolio-rows', 'D1-ecl-total-should-provision']))
    stop()
  })
})

describe('H10-3 调整分录聚合', () => {
  async function setup(rows: unknown[]) {
    const { useH10Adjustment, H10_ADJ_OVERLAY_ID } = await import('../useH10Adjustment')
    const debouncedSave = vi.fn()
    const allResponses = ref(new Map<string, any>([
      ['H10-adjustment-rows', { item_id: 'H10-adjustment-rows', remark: JSON.stringify(rows), conclusion: null }],
    ]))
    const events: unknown[] = []
    const onEvt = (e: Event) => events.push((e as CustomEvent).detail)
    window.addEventListener('h10:adjustment-writeback', onEvt)
    const scope = effectScope()
    const adj: any = scope.run(() => useH10Adjustment({ allResponses, debouncedSave, isReadonly: ref(false) }))
    await nextTick()
    window.removeEventListener('h10:adjustment-writeback', onEvt)
    return { adj, debouncedSave, allResponses, events, overlayId: H10_ADJ_OVERLAY_ID, stop: () => scope.stop() }
  }

  const ROWS = [{ id: 'a1', entryType: 'AJE', summary: '处置固定资产', debitAmount: 100, creditAmount: 0 }]

  it('打开：overlay / 审定表调整放进本地 Map，不保存、不发回写事件', async () => {
    const { debouncedSave, allResponses, events, overlayId, stop } = await setup(ROWS)
    expect(debouncedSave).not.toHaveBeenCalled()
    expect(events).toEqual([])
    expect(allResponses.value.get(overlayId)?.remark).toBeTruthy()
    expect(allResponses.value.get('H10-adj-rows')?.remark).toBeTruthy()
    stop()
  })

  it('打开之后分录被外部改（如在线编辑带回）：照旧保存并发事件', async () => {
    const { debouncedSave, allResponses, stop } = await setup(ROWS)
    allResponses.value.set('H10-adjustment-rows', {
      item_id: 'H10-adjustment-rows', conclusion: null,
      remark: JSON.stringify([{ ...ROWS[0], debitAmount: 300 }]),
    })
    await nextTick()
    expect(debouncedSave.mock.calls.map((c: any[]) => c[0])).toEqual(expect.arrayContaining(['H10-adj-overlay', 'H10-adj-rows']))
    stop()
  })
})
