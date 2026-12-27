/**
 * useL4Subsequent.publishInterestCalculated → L8 利息汇聚（前端类型债清零 B02 顺带修复的真缺陷）
 *
 * 缺陷：L4-7 后续计量「发布利息费用」只发 totalInterestExpense / currentPeriodInterest，
 * 而事件契约（Events['l4:interest-calculated']）与 L8 订阅方读的是 periodInterest ?? totalInterest
 * ⇒ L8 财务费用收到的 L4 利息恒为 0。修复：载荷补齐契约字段（旧字段保留）。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { ref, effectScope, type EffectScope } from 'vue'

vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn(async () => []), post: vi.fn(async () => ({})), put: vi.fn(async () => ({})) },
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn(async () => 'confirm') },
}))

import { useL4FormData } from '../useL4FormData'
import { useL4Subsequent, type L4SubsequentBondParams } from '../useL4Subsequent'
import { useL8CrossSheet } from '../useL8CrossSheet'
import type { ChecklistResponse } from '../useL8FormData'

const BOND: L4SubsequentBondParams = {
  bondName: '测试债券',
  initialCost: 95_000,
  faceValue: 100_000,
  couponRate: 0.05,
  eir: 0.0617,
  periods: 3,
}

describe('L4-7 发布利息费用 → L8 利息汇聚', () => {
  // 每例新建：已 stop 的 scope 调 run 会静默跳过回调（断言根本不执行）
  let scope: EffectScope
  beforeEach(() => { scope = effectScope() })
  afterEach(() => { scope.stop() })

  it('L8 收到的 L4 利息 = L4-7 本期利息费用（修复前恒为 0）', () => {
    const result = scope.run(() => {
      const l8 = useL8CrossSheet(ref(new Map<string, ChecklistResponse>()))
      const formData = useL4FormData({ wpId: ref('wp-l4'), projectId: ref('proj-1') })
      const sub = useL4Subsequent(formData, ref('installment'), ref([BOND]))
      sub.publishInterestCalculated()
      return { l8, sub }
    })
    expect(result).toBeDefined()
    const { l8, sub } = result!
    expect(sub.currentPeriodInterest.value).toBeGreaterThan(0)
    expect(l8.interestFromLCycle.value.l4).toBeCloseTo(sub.currentPeriodInterest.value, 2)
  })

  it('载荷含契约字段 totalInterest / periodInterest，旧字段仍保留', async () => {
    const { eventBus } = await import('@/utils/eventBus')
    const seen: unknown[] = []
    const handler = (p: unknown) => { seen.push(p) }
    eventBus.on('l4:interest-calculated', handler)
    try {
      const sub = scope.run(() => {
        const formData = useL4FormData({ wpId: ref('wp-l4'), projectId: ref('proj-1') })
        const s = useL4Subsequent(formData, ref('bullet'), ref([BOND]))
        s.publishInterestCalculated()
        return s
      })
      expect(sub).toBeDefined()
      expect(seen).toHaveLength(1)
      expect(seen[0]).toMatchObject({
        wpCode: 'L4',
        totalInterest: sub!.totalInterestExpense.value,
        periodInterest: sub!.currentPeriodInterest.value,
        totalInterestExpense: sub!.totalInterestExpense.value,
        currentPeriodInterest: sub!.currentPeriodInterest.value,
      })
    } finally {
      eventBus.off('l4:interest-calculated', handler)
    }
  })
})
