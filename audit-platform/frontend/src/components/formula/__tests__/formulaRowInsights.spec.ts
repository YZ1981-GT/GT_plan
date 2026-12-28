import { describe, expect, it } from 'vitest'
import {
  formulaHealthDesc, formulaHealthPercent, formulaSuggestionsOf, surfacedCoverageSummaryOf,
} from '../formulaRowInsights'

const rows = [
  { row_code: 'BS-002', row_name: '货币资金', formula: 'TB(1001)', formula_category: 'auto_calc' },
  { row_code: 'BS-003', row_name: '应收', formula: '', formula_category: '', _upstream: { formula: 'TB(1122)', formula_category: 'auto_calc' } },
  { row_code: 'BS-004', row_name: '说明', formula: '只读说明', readonly: true },
  { row_code: 'BS-005', row_name: '流动资产：', formula: '' },
]

describe('formulaRowInsights', () => {
  it('健康度剔除只读投影与不需要公式的标题行', () => {
    expect(formulaHealthPercent(rows)).toBe(50)
    expect(formulaHealthDesc(rows)).toBe('1/2 已配置')
    expect(formulaHealthPercent([{ row_name: '流动资产：' }])).toBeNull()
  })

  it('建议公式只列上游有公式且当前为空的可编辑行', () => {
    const s = formulaSuggestionsOf(rows)
    expect(s).toHaveLength(1)
    expect(s[0]).toMatchObject({ row_code: 'BS-003', formula: 'TB(1122)', formula_type: 'auto_calc' })
  })

  it('覆盖度统计真实值与页面计算/无记录', () => {
    const data = [
      { formula: 'X', current_value: 10 },
      { formula: 'Y', value_hint: { text: '页面计算' } },
      { formula: 'Z', value_hint: { text: '无记录' } },
      { formula: 'W', readonly: true, value_hint: { text: '页面计算' } },
    ]
    expect(surfacedCoverageSummaryOf(data)).toEqual({ total: 3, withValue: 1, realtime: 1, noRecord: 1 })
    expect(surfacedCoverageSummaryOf([{ row_name: '标题：' }])).toBeNull()
  })
})
