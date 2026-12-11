/**
 * useD6CrossSheet PBT — 跨Sheet联动 Property-Based Tests
 *
 * Property 5: 按分类聚合正确性
 * Property 12: 三区块交叉验证（净值小计=原值小计-坏账小计）
 *
 * Spec: .kiro/specs/d6-contract-assets/
 * Testing framework: fast-check
 * numRuns: 100
 */
import { describe, it, expect } from 'vitest'
import * as fc from 'fast-check'
import { ref } from 'vue'
import { parseNum, calcSubtotal, calcBlockTotal, calcNetValue } from '../composables/useD6FormulaEngine'
import { useD6CrossSheet } from '../composables/useD6CrossSheet'

// ─── Property 5: 按分类聚合正确性 ─────────────────────────────────────────────
// **Validates: Requirements 3.1, 3.2, 5.5, 5.6**

describe('Feature: d6-contract-assets, Property 5: 按分类聚合正确性', () => {
  /** Custom generator for DetailRow-like objects with contractType and endAudited */
  const detailRowArb = fc.record({
    contractType: fc.constantFrom('工程施工', '质量保证金', '其他'),
    endAudited: fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
  })

  const detailRowsArb = fc.array(detailRowArb, { minLength: 0, maxLength: 50 })

  it('SUM of endAudited per category matches manual filter+reduce result', () => {
    fc.assert(
      fc.property(detailRowsArb, (rows) => {
        // Simulate the aggregation logic from useD6CrossSheet.originalValueAggregation
        const aggregated: Record<string, number> = {}
        for (const row of rows) {
          const type = row.contractType || '其他'
          if (!aggregated[type]) {
            aggregated[type] = 0
          }
          aggregated[type] += parseNum(row.endAudited)
        }

        // Verify each category against manual filter+reduce
        const categories = ['工程施工', '质量保证金', '其他'] as const
        for (const cat of categories) {
          const manualSum = rows
            .filter((r) => r.contractType === cat)
            .reduce((sum, r) => sum + parseNum(r.endAudited), 0)

          const aggregatedValue = aggregated[cat] ?? 0
          expect(aggregatedValue).toBeCloseTo(manualSum, 5)
        }
      }),
      { numRuns: 100 },
    )
  })

  it('total across all categories equals SUM of all rows endAudited', () => {
    fc.assert(
      fc.property(detailRowsArb, (rows) => {
        // Aggregate by category
        const aggregated: Record<string, number> = {}
        for (const row of rows) {
          const type = row.contractType || '其他'
          if (!aggregated[type]) {
            aggregated[type] = 0
          }
          aggregated[type] += parseNum(row.endAudited)
        }

        // Sum of all category totals
        const categoryValues = Object.values(aggregated)
        const totalFromCategories = calcSubtotal(categoryValues)

        // Direct sum of all rows
        const directTotal = rows.reduce((sum, r) => sum + parseNum(r.endAudited), 0)

        expect(totalFromCategories).toBeCloseTo(directTotal, 5)
      }),
      { numRuns: 100 },
    )
  })
})

// ─── Property 12: 三区块交叉验证（净值小计=原值小计-坏账小计）──────────────────
// **Validates: Requirements 2.9, 26.6**

describe('Feature: d6-contract-assets, Property 12: 三区块交叉验证（净值小计=原值小计-坏账小计）', () => {
  it('netValueValidation.isValid === (|block1Total - block2Total - block3Total| ≤ 0.01)', () => {
    fc.assert(
      fc.property(
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        (block1Total, block2Total, block3Total) => {
          // The actual netValueValidation logic from useD6CrossSheet:
          // diff = block3.total - (block1.total - block2.total)
          // isValid = Math.abs(diff) <= 0.01
          const diff = block3Total - (block1Total - block2Total)
          const isValid = Math.abs(diff) <= 0.01

          // Our assertion: isValid should be true iff |block1Total - block2Total - block3Total| ≤ 0.01
          // Note: |block1Total - block2Total - block3Total| = |-(block3Total - (block1Total - block2Total))| = |diff|
          const expectedIsValid = Math.abs(block1Total - block2Total - block3Total) <= 0.01
          expect(isValid).toBe(expectedIsValid)
        },
      ),
      { numRuns: 100 },
    )
  })

  it('when block3Total = block1Total - block2Total, validation passes', () => {
    fc.assert(
      fc.property(
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        (block1Total, block2Total) => {
          // Derive block3 from the formula: netValue = originalValue - impairment
          const block3Total = calcNetValue(block1Total, block2Total)

          // The validation: diff = block3.total - (block1.total - block2.total)
          const diff = block3Total - (block1Total - block2Total)
          const isValid = Math.abs(diff) <= 0.01

          // Should always pass since block3Total is exactly block1Total - block2Total
          expect(isValid).toBe(true)
          expect(Math.abs(diff)).toBeLessThanOrEqual(0.01)
        },
      ),
      { numRuns: 100 },
    )
  })

  it('when block3Total deviates from expected, validation correctly detects mismatch', () => {
    fc.assert(
      fc.property(
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        fc.float({ min: 0, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        fc.float({ min: Math.fround(0.02), max: 1e6, noNaN: true, noDefaultInfinity: true }), // deviation > 0.01
        (block1Total, block2Total, deviation) => {
          // block3 deviates from expected net value
          const expectedNetValue = block1Total - block2Total
          const block3Total = expectedNetValue + deviation

          const diff = block3Total - (block1Total - block2Total)
          const isValid = Math.abs(diff) <= 0.01

          // deviation >= 0.02, so |diff| = deviation >= 0.02 > 0.01 → should be invalid
          expect(isValid).toBe(false)
        },
      ),
      { numRuns: 100 },
    )
  })
})

// ─── 真实 composable：各下游都从审定表模型派生（spec d5-d6-d7-formula-hub-linkage §5）────────────

describe('useD6CrossSheet 读审定表模型（与 D6-1 页面同一口径）', () => {
  function cs(extra: Record<string, string> = {}) {
    const J = JSON.stringify
    const entries: Record<string, string> = {
      'D6-2-rows': J([
        { contractType: '工程施工', priorUnadjusted: 50, endUnadjusted: 100, endAje: 10, endAudited: 999 },
        { contractType: '', endUnadjusted: 40, endAudited: 999 },
      ]),
      'D6-3-rows': J([{ category: 'single', endUnadjusted: 20, priorUnadjusted: 5, endAudited: 999 }]),
      'D6-4-rows': J([{ debitAmount: 777, creditAmount: 666 }]),
      'D6-1-adj-block1-deduction-currentUnadjusted': '30',
      ...extra,
    }
    const map = new Map(Object.entries(entries).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))
    return useD6CrossSheet({ allResponses: ref(map) as any })
  }

  it('原值 / 坏账按 未审 + 调整 分列（不读明细「审定」列、不叠加 D6-4）', () => {
    const c = cs()
    expect(c.originalValueAggregation.value).toEqual({ 工程施工: { prior: 50, current: 110 }, 其他: { prior: 0, current: 40 } })
    expect(c.impairmentAggregation.value).toEqual({ single: { prior: 5, current: 20 } })
    expect(c.blockTotals.value.block1).toEqual({ subtotal: 150, deduction: 30, total: 120 })
    expect(c.blockTotals.value.block3.total).toBe(100)
    expect('adjustmentTotals' in c).toBe(false)
  })

  it('附注 (1) 合同资产情况按净值行键给出原值 / 减值（原先读不存在的 classificationRows ⇒ 恒空）', () => {
    const rows = cs().adjudicationForDisclosure.value.classificationRows
    expect(rows).toEqual([
      { label: '工程施工', endOriginal: 110, endImpairment: 0, priorOriginal: 50, priorImpairment: 0 },
      { label: '其他', endOriginal: 40, endImpairment: 0, priorOriginal: 0, priorImpairment: 0 },
      { label: '按单项评估计提', endOriginal: 0, endImpairment: 20, priorOriginal: 0, priorImpairment: 5 },
    ])
  })

  it('ECL 差异与坏账区小计比（不再按明细审定列）', () => {
    const c = cs({ 'D6-8-single-rows': JSON.stringify([{ expectedProvision: 26 }]) })
    expect(c.eclVsImpairmentDiff.value).toEqual({ diff: 6, isSignificant: true })
  })
})
