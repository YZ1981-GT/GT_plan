/**
 * D4-6 指标行按 key 叠加（spec d3-d4-formula-hub-linkage 续）：公式管理刷新只写 `{key, current, prior}`，
 * 名称 / 公式 / 来源恒取固定定义，人工字段保留；算不出的留空，差异不按 0 算。
 */
import { describe, expect, it } from 'vitest'
import { indicatorDiffs, mergeIndicatorRows } from '../d4IndicatorRows'

const DEFS = [
  { key: 'a', name: '指标A', formula: 'fa', source: 'sa' },
  { key: 'b', name: '指标B', formula: 'fb', source: 'sb' },
]

describe('mergeIndicatorRows', () => {
  it('存的行按 key 叠到固定定义上；没存过的用预填；空值不造 0', () => {
    const rows = mergeIndicatorRows(DEFS, [{ key: 'a', current: 0.1, prior: null, analysis1: '人工', industryAvg: 0.2 }],
      { b: { current: 3, prior: undefined } })
    expect(rows[0]).toMatchObject({ key: 'a', name: '指标A', current: 0.1, prior: null, analysis1: '人工', industryAvg: 0.2 })
    expect(rows[1]).toMatchObject({ key: 'b', name: '指标B', current: 3, prior: null })
  })

  it('存的行优先于预填（含存成 null 的格）；定义外的行追加', () => {
    const rows = mergeIndicatorRows(DEFS, [{ key: 'b', current: null, prior: 2 }, { key: 'x', name: '自定义', current: 1 }],
      { b: { current: 9, prior: 9 } })
    expect(rows[1]).toMatchObject({ current: null, prior: 2 })
    expect(rows[2]).toMatchObject({ key: 'x', name: '自定义', current: 1 })
  })
})

describe('indicatorDiffs', () => {
  it('任一为空或分母为 0 ⇒ null', () => {
    expect(indicatorDiffs({ current: 0.12, prior: 0.1, industryAvg: null })).toEqual({ diff1: expect.closeTo(0.2, 6), diff2: null })
    expect(indicatorDiffs({ current: 0.1, prior: null, industryAvg: 0 })).toEqual({ diff1: null, diff2: null })
    expect(indicatorDiffs({ current: null, prior: 0.1, industryAvg: 0.1 })).toEqual({ diff1: null, diff2: null })
  })
})
