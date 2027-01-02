import { describe, expect, it } from 'vitest'
import { countFormulaCategories, filterFormulaRows, rowNeedsFormula } from '../formulaRowFilter'

const rows = [
  { row_code: 'BS-002', row_name: '货币资金', formula: "TB('1001','期末余额')", formula_category: 'auto_calc' },
  { row_code: 'BS-003', row_name: '交易性金融资产', formula: "TB('1101','期末余额')", formula_category: 'logic_check' },
  { row_code: 'BS-004', row_name: '说明', formula: '只读说明文字', formula_category: '只读说明', readonly: true },
  { row_code: 'BS-005', row_name: '未配置行', formula: '', formula_category: '' },
  { row_code: 'BS-006', row_name: '流动资产：', formula: '', formula_category: '' },
  { row_code: 'BS-007', row_name: '合理性行', formula: 'X', formula_category: 'reasonability' },
]

describe('formulaRowFilter', () => {
  it('按搜索词过滤行编码/名称/公式', () => {
    expect(filterFormulaRows(rows, { search: '货币' }).map(r => r.row_code)).toEqual(['BS-002'])
    expect(filterFormulaRows(rows, { search: '1101' }).map(r => r.row_code)).toEqual(['BS-003'])
  })

  it('搜索也匹配条目 id、分类和说明', () => {
    const extra = { row_code: 'BS-008', row_name: '其他', formula: 'Y', id: 'note-sync', formula_category: '取数', formula_description: '从附注带入' }
    const all = [...rows, extra]
    expect(filterFormulaRows(all, { search: 'note-sync' }).map(r => r.row_code)).toEqual(['BS-008'])
    expect(filterFormulaRows(all, { search: '从附注' }).map(r => r.row_code)).toEqual(['BS-008'])
    expect(filterFormulaRows(all, { search: '取数' }).map(r => r.row_code)).toEqual(['BS-008'])
  })

  it('隐藏只读说明只剔除只读投影行', () => {
    expect(filterFormulaRows(rows, { hideReadonly: true }).map(r => r.row_code)).toEqual([
      'BS-002', 'BS-003', 'BS-005', 'BS-006', 'BS-007',
    ])
  })

  it('计算类型筛选与未配置筛选', () => {
    expect(filterFormulaRows(rows, { category: 'auto_calc' }).map(r => r.row_code)).toEqual(['BS-002'])
    expect(filterFormulaRows(rows, { category: 'logic_check' }).map(r => r.row_code)).toEqual(['BS-003'])
    expect(filterFormulaRows(rows, { category: 'reasonability' }).map(r => r.row_code)).toEqual(['BS-007'])
    expect(filterFormulaRows(rows, { category: 'no_formula' }).map(r => r.row_code)).toEqual(['BS-005'])
  })

  it('标题行不需要公式，分类计数正确', () => {
    expect(rowNeedsFormula({ row_name: '流动资产：' })).toBe(false)
    expect(rowNeedsFormula({ row_name: '其中：应收股利' })).toBe(false)
    expect(rowNeedsFormula({ row_name: '△买入返售金融资产' })).toBe(false)
    expect(rowNeedsFormula({ row_name: '交易性金融资产' })).toBe(true)
    expect(countFormulaCategories(rows)).toEqual({ auto_calc: 1, logic_check: 1, reasonability: 1 })
  })
})
