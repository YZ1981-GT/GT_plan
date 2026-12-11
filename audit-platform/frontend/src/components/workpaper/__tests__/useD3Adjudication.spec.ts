/**
 * useD3Adjudication —— D3-1 审定表按单一模型取数（spec d3-d4-formula-hub-linkage §3.1）。
 *
 * 原 Property 9（`adjustment:created` 会话累加到每个账龄行）已删：已审批调整由公式管理带入 D3-2 客户行，
 * 审定表从明细 SUMIF 现算；这里钉住「不再累加」与「未审取期末未审 Q、调整取 R / S、期初取 E / F / G」。
 */
import { describe, it, expect } from 'vitest'
import { nextTick, ref } from 'vue'
import { useD3Adjudication } from '../composables/useD3Adjudication'
import type { ChecklistResponse } from '../composables/useD3FormData'

const SEGMENTS = [
  { key: 'within1', label: '1年以内', dayFrom: 0, dayTo: 365 },
  { key: 'y1to2', label: '1-2年', dayFrom: 366, dayTo: 730 },
  { key: 'y2to3', label: '2-3年', dayFrom: 731, dayTo: 1095 },
  { key: 'over3', label: '3年以上', dayFrom: 1096, dayTo: null },
]

function createTestInstance(entries: Record<string, string> = {}) {
  const allResponses = ref<Map<string, ChecklistResponse>>(new Map(
    Object.entries(entries).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]),
  ))
  const debouncedSave = (itemId: string, data: Partial<ChecklistResponse>) => {
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
    allResponses.value.set(itemId, { ...existing, ...data } as ChecklistResponse)
  }
  const crossSheet = {
    natureAggregation: ref<Record<string, { prior: number; current: number }>>({}),
    agingSegments: ref(SEGMENTS),
  }
  const instance = useD3Adjudication({
    allResponses,
    wpId: ref('test-wp'),
    projectId: ref('test-project'),
    saveImmediate: async () => undefined,
    debouncedSave,
    crossSheet: crossSheet as any,
    isReadonly: ref(false),
  })
  return { instance, allResponses }
}

const detail = (rows: Array<Record<string, unknown>>) => JSON.stringify(rows)

describe('useD3Adjudication — 单一模型', () => {
  it('不再暴露会话级调整累加', () => {
    const { instance } = createTestInstance()
    expect('onAdjustmentCreated' in instance).toBe(false)
    expect('_eventAjeAccum' in instance).toBe(false)
  })

  it('adjustment:created 事件不改审定表', async () => {
    const { instance } = createTestInstance()
    window.dispatchEvent(new CustomEvent('adjustment:created', { detail: { wpCode: 'D3', entryType: 'AJE', amount: 500 } }))
    await nextTick()
    for (const section of instance.sections.value) {
      expect(section.subtotalRow.currentAje).toBe(0)
      expect(section.subtotalRow.currentAudited).toBe(0)
    }
  })

  it('按性质：期末未审取 Q、调整取 R / S、期初取 E / F / G，审定 = 明细期末审定（不双计）', async () => {
    const { instance } = createTestInstance({
      'D3-det-rows': detail([
        { nature: '其他', priorUnadjusted: 100, priorAdjustment: 5, priorReclass: -1, priorAudited: 104,
          endUnadjusted: 300, endAje: 20, endRje: -10, endAudited: 310,
          agingAudited: { within1: 310 }, agingPrior: { within1: 104 } },
      ]),
      // 审定表手工格在明细有行时不参与
      'D3-adj-nature-other-currentAje': '999',
    })
    await nextTick()
    const other = instance.sections.value[0].rows.find((r) => r.rowKey === 'other')!
    expect([other.priorUnadjusted, other.priorAje, other.priorRje, other.priorAudited]).toEqual([100, 5, -1, 104])
    expect([other.currentUnadjusted, other.currentAje, other.currentRje, other.currentAudited]).toEqual([300, 20, -10, 310])
    const aging = instance.sections.value[1].subtotalRow
    expect(aging.currentAudited).toBe(310)
    expect(aging.priorAudited).toBe(104)
    expect(instance.crossValidationDiff.value).toBe(0)
  })

  it('明细没有行时取审定表手工格', async () => {
    const { instance } = createTestInstance({
      'D3-adj-nature-other-priorUnadjusted': '7',
      'D3-adj-nature-other-currentAje': '3',
    })
    await nextTick()
    const other = instance.sections.value[0].rows.find((r) => r.rowKey === 'other')!
    expect(other.priorUnadjusted).toBe(7)
    expect(other.currentAje).toBe(3)
  })
})

describe('useD3Adjudication — 期初试算平衡表核对（审定表D3-1 E23 = E21 − E22）', () => {
  const rows = detail([
    { nature: '其他', priorUnadjusted: 104, priorAudited: 104, endUnadjusted: 310, endAudited: 310,
      agingAudited: { within1: 310 }, agingPrior: { within1: 104 } },
  ])

  it('公式推送未写入期初锚点 ⇒ 期初数与差异都为 null（不显示整额假差异）', () => {
    const { instance } = createTestInstance({ 'D3-det-rows': rows })
    expect(instance.trialBalanceAmountPrior.value).toBeNull()
    expect(instance.trialBalanceDiffPrior.value).toBeNull()
  })

  it('期初差异 = 账龄合计期初审定 − 期初试算平衡表数', () => {
    const { instance } = createTestInstance({ 'D3-det-rows': rows, 'D3-adj-trial-balance-amount-prior': '100' })
    expect(instance.trialBalanceAmountPrior.value).toBe(100)
    expect(instance.trialBalanceDiffPrior.value).toBe(4)
  })
})
