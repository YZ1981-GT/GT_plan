/**
 * D1-11 与审定表核对（D-4，2026-12-15）：关联方票据只是全部票据的一部分，
 * 关联方期末余额合计 ≤ D1-1 原值期末审定合计即正常，超出 0.005 以上才标红；差额定义不变（合计 − 原值）。
 * 与后端 d1_extra_checks._related_party_check 同口径。
 */
import { describe, it, expect, vi } from 'vitest'
import { effectScope, ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn(), get: vi.fn() } }))

import { useD1RelatedPartyCheck } from '../useD1RelatedPartyCheck'

function run(closing: number) {
  const map = new Map<string, any>()
  const put = (k: string, v: unknown) => map.set(k, { item_id: k, remark: JSON.stringify(v), conclusion: null })
  put('D1-adj-rows', [{ rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'current-unadj': 1000 }])
  put('D1-rp-rows', [{ id: 'rp-1', partyName: '关联方甲', openingBalance: closing }])
  const scope = effectScope()
  const out = scope.run(() => useD1RelatedPartyCheck({
    allResponses: ref(map), wpId: ref('wp'), projectId: ref('p'), isReadonly: ref(true),
    saveImmediate: async () => {}, saveDebouncedText: () => {},
  }))!
  const result = {
    loaded: out.adjDataLoaded.value,
    book: out.adjClosingBalance.value,
    diff: out.reconDifference.value,
    exceeds: out.reconExceeds.value,
  }
  scope.stop()
  return result
}

describe('useD1RelatedPartyCheck.reconExceeds', () => {
  it('审定表原值合计读到 1000', () => {
    const r = run(0)
    expect(r.loaded).toBe(true)
    expect(r.book).toBeCloseTo(1000, 6)
  })

  it.each([
    [1000.01, true],
    [1000, false],
    [999.99, false],
    [120, false],
    [1000.004, false],
  ])('关联方合计 %s ⇒ 超出 = %s，差额 = 合计 − 原值', (closing, exceeds) => {
    const r = run(closing)
    expect(r.exceeds).toBe(exceeds)
    expect(r.diff).toBeCloseTo(closing - 1000, 6)
  })
})
