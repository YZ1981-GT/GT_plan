import { describe, expect, it } from 'vitest'
import { consolSheetRows } from '../formulaConsolSheetPresets'

describe('consolSheetRows', () => {
  it('按节点键生成静态行并映射公式字段', () => {
    const rows = consolSheetRows('consol_info')
    expect(rows[0]).toEqual({
      id: 'consol_info_0', row_code: 'CI-001', row_name: '子企业名称',
      formula: '', formula_category: '', formula_description: '',
    })
    const netAsset = consolSheetRows('consol_net_asset')
    expect(netAsset.length).toBeGreaterThan(20)
    expect(netAsset.some(r => r.formula && r.formula_category === 'auto_calc')).toBe(true)
  })

  it('未知节点返回空数组', () => {
    expect(consolSheetRows('not_exists')).toEqual([])
  })
})
