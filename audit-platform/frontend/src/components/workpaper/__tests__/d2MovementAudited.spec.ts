/**
 * D2 附注坏账准备变动表按审定口径（同 D1 变动表）：本期账项 / 重分类调整进「本期计提」，期初调整进「其他」
 * （国企表没有「其他」列 ⇒ 其他增减与期初调整也并入计提），期初审定 + 变动 = 期末审定。
 *
 * 原实现只取 D2-3 未审变动：有坏账准备审计调整时，上市表期末少了调整、国企表行内不平（期初 + 计提 − 转回 − 核销 ≠ 期末）。
 */
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { useD2DisclosureNote } from '../composables/useD2DisclosureNote'
import type { ChecklistResponse } from '../composables/useD2FormData'

function fixedRow(values: Record<string, number>): string {
  const v = { priorUnadjusted: 0, priorAje: 0, priorRje: 0, currentProvision: 0, currentOtherIncrease: 0,
    currentReversal: 0, currentWriteOff: 0, currentOtherDecrease: 0, currentAje: 0, currentRje: 0, ...values }
  const priorAudited = v.priorUnadjusted + v.priorAje + v.priorRje
  const currentAudited = v.priorUnadjusted + v.currentProvision + v.currentOtherIncrease - v.currentReversal
    - v.currentWriteOff - v.currentOtherDecrease + v.currentAje + v.currentRje
  return JSON.stringify([{ rowId: 'fixed-x', isFixed: true, label: '小计', ...v, priorAudited, currentAudited }])
}

function setup(variant: 'listed' | 'soe') {
  const map = new Map<string, ChecklistResponse>([
    ['D2-bd-individual-rows', { item_id: 'D2-bd-individual-rows', conclusion: null,
      remark: fixedRow({ priorUnadjusted: 100, currentProvision: 40, currentReversal: 5, currentWriteOff: 3, currentAje: 20 }) }],
    ['D2-bd-aging-rows', { item_id: 'D2-bd-aging-rows', conclusion: null,
      remark: fixedRow({ priorUnadjusted: 50, priorAje: 10, currentProvision: 30, currentOtherIncrease: 4,
        currentOtherDecrease: 1, currentRje: -6 }) }],
  ])
  return useD2DisclosureNote({ allResponses: ref(map), wpId: ref('wp'), projectId: ref('p'), variant, save: vi.fn(),
    isReadonly: ref(false) })
}

describe('D2 坏账准备变动表（审定口径）', () => {
  it('上市：计提含本期调整、其他含期初调整，期末 = D2-3 期末审定', () => {
    const api = setup('listed')
    const m = api.movementValues.value
    expect(m.provision).toBe(40 + 20 + 30 - 6)
    expect(m.other).toBe(4 - 1 - 10)
    // 期末审定：单项 100+40−5−3+20=152，账龄 50+30+4−1−6=77
    expect(api.movementEndBalance.value).toBe(152 + 77)
  })

  it('国企：逐类别行内平衡（期初审定 + 计提 − 转回 − 核销 = 期末审定）', () => {
    const rows = setup('soe').movementByCategory.value
    for (const r of rows) {
      expect(r.priorAmount + r.provisionAmount - r.reversalAmount - r.writeOffAmount).toBeCloseTo(r.endAmount, 6)
    }
    expect(rows[0]).toMatchObject({ priorAmount: 100, provisionAmount: 60, endAmount: 152 })
    expect(rows[1]).toMatchObject({ priorAmount: 60, provisionAmount: 30 + 4 - 1 - 6 - 10, endAmount: 77 })
  })
})
