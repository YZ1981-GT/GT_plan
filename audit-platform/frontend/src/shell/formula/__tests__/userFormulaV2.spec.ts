/**
 * Task 8 FE — function/category split guard.
 */

import { describe, expect, it } from 'vitest'

import { assertFunctionCategorySplit } from '@/shell/formula/userFormulaV2'
import { wpUserFormula } from '@/services/apiPaths/formula'

describe('Task 8: user formula v2 FE contract', () => {
  it('retired v2 path is no longer exported; legacy dict API remains', () => {
    expect(wpUserFormula.list('w1')).toBe('/api/workpapers/w1/user-formulas')
    expect('v2' in wpUserFormula).toBe(false)
  })

  it('rejects collapsed formulaFunction/ruleCategory and legacy formula_type', () => {
    expect(
      assertFunctionCategorySplit({
        formulaFunction: 'TB',
        ruleCategory: 'auto_calc',
      }).ok,
    ).toBe(true)
    expect(
      assertFunctionCategorySplit({
        formulaFunction: 'auto_calc',
        ruleCategory: 'auto_calc',
      }).ok,
    ).toBe(false)
    expect(
      assertFunctionCategorySplit({
        formulaFunction: 'TB',
        ruleCategory: 'auto_calc',
        formula_type: 'TB',
      }).ok,
    ).toBe(false)
  })
})
