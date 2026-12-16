/**
 * D6-3「减值准备明细与审定表核对」比 D6-1 坏账准备小计（扣减列示于其他非流动资产之前的数）。
 *
 * D6-1 坏账准备区块按 D6-3 明细汇总，原先比扣减后的「合计」，有扣减行时差异恒等于扣减额、
 * 页面一直报差异（2026-12-16 公式中心推广批 1 发现）。
 */
import { describe, it, expect } from 'vitest'
import { ref } from 'vue'
import { useD6CrossSheet } from '../useD6CrossSheet'
import { createEmptyRow, recalcImpairmentRow, useD6ImpairmentDetail } from '../useD6ImpairmentDetail'

const J = (v: unknown) => JSON.stringify(v)

/** 与页面保存口径一致：行先经 recalcImpairmentRow 重算再落库 */
function savedRows() {
  return [
    recalcImpairmentRow({ ...createEmptyRow('single'), itemName: '甲公司', priorUnadjusted: 100, provision: 50 }),
    recalcImpairmentRow({ ...createEmptyRow('group'), itemName: '账龄组合', priorUnadjusted: 200, provision: 30, reversal: 10 }),
  ]
}

function setup(extra: Record<string, string> = {}) {
  const remarks: Record<string, string> = { 'D6-3-rows': J(savedRows()), ...extra }
  const map = new Map(Object.entries(remarks).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))
  const allResponses = ref(map) as any
  const crossSheet = useD6CrossSheet({ allResponses })
  const detail = useD6ImpairmentDetail({
    allResponses, crossSheet, saveImmediate: async () => {}, debouncedSave: () => {},
    wpId: ref('wp-d6'), projectId: ref('p-1'),
  })
  return { crossSheet, detail }
}

describe('D6-3 减值准备明细与 D6-1 坏账准备核对', () => {
  it('有「列示于其他非流动资产」扣减行时，明细与小计一致，不报差异', () => {
    const { crossSheet, detail } = setup({ 'D6-1-adj-block2-deduction-currentUnadjusted': '40' })
    expect(detail.totalRow.value.endAudited).toBe(370)
    expect(crossSheet.blockTotals.value.block2).toEqual({ subtotal: 370, deduction: 40, total: 330 })
    expect(detail.reconciliation.value).toEqual({ d63Total: 370, d61Total: 370, diff: 0 })
  })

  it('D6-1 坏账准备被手工改成与明细不一致时，差异等于改动额', () => {
    // 单项行期末未审手工改为 999（明细算出 150），小计 = 999 + 220
    const { crossSheet, detail } = setup({
      'D6-1-adj-block2-deduction-currentUnadjusted': '40',
      'D6-1-adj-block2-single-currentUnadjusted': '999',
    })
    expect(crossSheet.blockTotals.value.block2.subtotal).toBe(1219)
    expect(detail.reconciliation.value).toEqual({ d63Total: 370, d61Total: 1219, diff: -849 })
  })
})
