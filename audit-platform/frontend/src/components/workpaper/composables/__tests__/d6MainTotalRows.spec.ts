/**
 * D6 附注合同资产主表（详细格式）带合计行（d6NoteSectionMap.buildD6DetailedMainRows）。
 *
 * 原先只出明细行 ⇒ 【测试】项目公式推送报「附注『合同资产情况』表中没有『合计』行」6 次、合计不写。
 * 源模板：国企 A16「合  计」= 各行之和；上市 A16「小  计」、A17「减：列示于其他非流动资产的合同资产」、A18「合  计」。
 */
import { describe, expect, it } from 'vitest'

import { buildD6DetailedMainRows, buildD6SyncPayload, D6_SOE_SUBTABLE } from '../d6NoteSectionMap'

const ROWS = [
  { label: '工程款', endBookBalance: 300, endImpairment: 30, endBookValue: 270,
    priorBookBalance: 100, priorImpairment: 10, priorBookValue: 90 },
  { label: '质保金', endBookBalance: 50, endImpairment: 5, endBookValue: 45,
    priorBookBalance: 0, priorImpairment: 0, priorBookValue: 0 },
]

describe('D6 合同资产主表合计行', () => {
  it('国企：明细 + 合计（各列求和）', () => {
    const out = buildD6DetailedMainRows(ROWS, 'soe')
    expect(out.map((r) => r.label)).toEqual(['工程款', '质保金', '合  计'])
    expect(out[2]).toMatchObject({ is_total: true, end_book_balance: 350, end_impairment: 35, end_book_value: 315,
      prior_book_balance: 100, prior_book_value: 90 })
  })

  it('上市：小计 / 减：其他非流动资产 / 合计 = 小计 − 减；派生行不重复汇总', () => {
    const nonCurrent = { label: '减：列示于其他非流动资产的合同资产', endBookBalance: 20, endImpairment: 2, endBookValue: 18,
      priorBookBalance: 0, priorImpairment: 0, priorBookValue: 0 }
    const out = buildD6DetailedMainRows([...ROWS, nonCurrent, { ...ROWS[0], label: '小  计' }], 'listed')
    expect(out.map((r) => r.label)).toEqual(['工程款', '质保金', '小  计', '减：列示于其他非流动资产的合同资产', '合  计'])
    expect(out[2]).toMatchObject({ end_book_balance: 350, is_total: true })
    expect(out[3]).toMatchObject({ end_book_balance: 20, end_book_value: 18 })
    expect(out[3].is_total).toBeUndefined()
    expect(out[4]).toMatchObject({ end_book_balance: 330, end_impairment: 33, end_book_value: 297, is_total: true })
  })

  it('同步载荷的国企主表带合计行', () => {
    const payload = buildD6SyncPayload('soe', 'wp', ['soe_standalone'], { classRows: ROWS, notes: {} })
    const main = payload.sub_table_data[D6_SOE_SUBTABLE.main] as Array<Record<string, unknown>>
    expect(main[main.length - 1]).toMatchObject({ label: '合  计', end_book_value: 315, is_total: true })
  })
})
