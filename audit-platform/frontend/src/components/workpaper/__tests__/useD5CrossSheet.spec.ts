/**
 * useD5CrossSheet PBT — Property 5: 跨sheet按类别聚合正确性
 *
 * Feature: d5-receivables-financing, Property 5: 跨sheet按类别聚合正确性
 * Generator: custom DetailRow[] generator (category randomly '应收票据'/'应收账款')
 * Assertion: SUM by category === manual filter+reduce result
 * Use parseNum from useD5FormulaEngine
 *
 * **Validates: Requirements 3.1, 4.4**
 */
import { describe, it, expect } from 'vitest'
import * as fc from 'fast-check'
import { ref } from 'vue'
import { useD5CrossSheet } from '../composables/useD5CrossSheet'
import type { ChecklistResponse } from '../composables/useD5FormData'
import { parseNum } from '../composables/useD5FormulaEngine'

// ─── Generators ──────────────────────────────────────────────────────────────

const categoryArb = fc.constantFrom('应收票据', '应收账款')

const detailRowArb = fc.record({
  rowId: fc.uuid().map(u => `row-${u}`),
  category: categoryArb,
  itemName: fc.string({ minLength: 0, maxLength: 10 }),
  priorUnadjusted: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  priorAje: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  priorRje: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  priorAudited: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  ociImpairment: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  periodIncrease: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  periodDecrease: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endBalance: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  entityReclass: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endUnadjusted: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endAje: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endRje: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endAudited: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  endOciImpairment: fc.float({ min: -1e9, max: 1e9, noNaN: true }),
  remark: fc.string({ minLength: 0, maxLength: 10 }),
})

const detailRowsArb = fc.array(detailRowArb, { minLength: 0, maxLength: 20 })

// ─── Property-Based Test ─────────────────────────────────────────────────────

describe('useD5CrossSheet - Property-Based Tests', () => {
  /**
   * **Feature: d5-receivables-financing, Property 5: 跨sheet按类别聚合正确性**
   *
   * For any 明细表D5-2行数据集，按"类别"列(应收票据/应收账款)分组后，审定表D5-1对应行的
   * 期末审定 = 该组 期末未审 + 期末AJE + 期末RJE 之和（期初同理）—— 模板 SUMIF 的是未审与调整分列，
   * 不读明细的「审定」列（spec d5-d6-d7-formula-hub-linkage：原先读审定列再加调整，调整算两遍）。
   *
   * **Validates: Requirements 3.1, 4.4**
   */
  describe('Property 5: 跨sheet按类别聚合正确性', () => {
    it('categoryAggregation 等于按类别 SUMIF 未审 + 调整 + 重分类（不读审定列）', () => {
      fc.assert(
        fc.property(
          detailRowsArb,
          (rows) => {
            // Build the allResponses Map with D5-2-rows remark containing JSON
            const allResponses = ref<Map<string, ChecklistResponse>>(new Map())
            allResponses.value.set('D5-2-rows', {
              item_id: 'D5-2-rows',
              conclusion: null,
              remark: JSON.stringify(rows),
            })

            // Call useD5CrossSheet
            const { categoryAggregation } = useD5CrossSheet({ allResponses })

            // Manual calculation
            const notesRows = rows.filter(r => r.category === '应收票据')
            const accountsRows = rows.filter(r => r.category === '应收账款')

            // 与模板同序：先逐列 SUMIF，再 未审 + 调整 + 重分类
            const col = (rs: typeof rows, f: keyof (typeof rows)[number]) =>
              rs.reduce((sum, r) => sum + parseNum(r[f]), 0)
            const end = (rs: typeof rows) => col(rs, 'endUnadjusted') + col(rs, 'endAje') + col(rs, 'endRje')
            const begin = (rs: typeof rows) => col(rs, 'priorUnadjusted') + col(rs, 'priorAje') + col(rs, 'priorRje')
            const expectedNotesCurrent = end(notesRows)
            const expectedNotesPrior = begin(notesRows)
            const expectedAccountsCurrent = end(accountsRows)
            const expectedAccountsPrior = begin(accountsRows)

            // Assert
            const agg = categoryAggregation.value
            expect(agg.notesReceivable.current).toBeCloseTo(expectedNotesCurrent, 5)
            expect(agg.notesReceivable.prior).toBeCloseTo(expectedNotesPrior, 5)
            expect(agg.accountsReceivable.current).toBeCloseTo(expectedAccountsCurrent, 5)
            expect(agg.accountsReceivable.prior).toBeCloseTo(expectedAccountsPrior, 5)
          }
        ),
        { numRuns: 100 }
      )
    })
  })
})
