/**
 * I5 附注披露模型 / 同步载荷 单测
 */
import { describe, it, expect } from 'vitest'
import {
  calcI5EndBookValue,
  calcI5PriorBookValue,
  aggregateI5DetailForDisclosure,
  summarizeI5Disclosure,
  normalizeI5DisclosureRow,
  resolveI5DisclosureLabel,
} from '../i5DisclosureModel'
import {
  buildI5ListedSubTableData,
  buildI5SoeSubTableData,
  buildI5ListedSyncPayloads,
  buildI5SoeSyncPayloads,
} from '../i5DisclosureSyncPayload'
import {
  buildI5ContractCostColumns,
  buildI5ContractCostRows,
  emptyI5ContractCostState,
  normalizeI5ContractCostState,
  renameI5ContractCostCategory,
  updateI5ContractCostValue,
} from '../i5ContractCostModel'
import { I5_NOTE_SECTION, I5_LISTED_SUBTABLE, I5_SOE_SUBTABLE, isI5DisclosureApplicable, isI5OtherNoncurrentNoteSection } from '../i5NoteSectionMap'

describe('i5DisclosureModel', () => {
  it('账面价值 = 账面余额 − 减值准备', () => {
    expect(calcI5EndBookValue({ endGross: 100, endImpairment: 15 })).toBe(85)
    expect(calcI5PriorBookValue({ priorGross: 80, priorImpairment: 5 })).toBe(75)
  })

  it('按分类聚合明细（含净值→减值）', () => {
    const rows = aggregateI5DetailForDisclosure([
      { name: '预付工程款A', category: '预付工程款', endBalance: 100, netValue: 90, beginBalance: 50 },
      { name: '预付工程款B', category: '预付工程款', endBalance: 40, netValue: 40, beginBalance: 10 },
      { name: '合同资产-XX', category: '合同资产', endBalance: 20, beginBalance: 5 },
    ])
    const eng = rows.find((r) => r.item === '预付工程款')
    expect(eng?.endGross).toBe(140)
    expect(eng?.endImpairment).toBe(10)
    expect(eng?.endBookValue).toBe(130)
    expect(eng?.priorBookValue).toBe(60)
    expect(rows.some((r) => r.item === '合同资产')).toBe(true)
  })

  it('旧变动矩阵行可迁移', () => {
    const row = normalizeI5DisclosureRow({
      item: '预付土地出让金',
      beginBalance: 10,
      increase: 5,
      decrease: 2,
      endBalance: 13,
    })
    expect(row.endBookValue).toBe(13)
    expect(row.priorBookValue).toBe(10)
    expect(row.endImpairment).toBe(0)
  })

  it('resolve 标签：别名映射', () => {
    expect(resolveI5DisclosureLabel({ name: '预付土地出让金款', category: '' })).toBe('预付土地出让金')
    expect(resolveI5DisclosureLabel({ category: '合同履约成本' })).toBe('合同履约成本')
  })
})

describe('i5ContractCostModel', () => {
  it('上市版期末余额由期初+增加-摊销-减值自动重算，国企版无减值行', () => {
    const listed = emptyI5ContractCostState('listed')
    updateI5ContractCostValue(listed, 'opening', 'cat_1', 100)
    updateI5ContractCostValue(listed, 'increase', 'cat_1', 50)
    updateI5ContractCostValue(listed, 'amortization', 'cat_1', 20)
    updateI5ContractCostValue(listed, 'impairment', 'cat_1', 10)
    expect(listed.rows.find((row) => row.key === 'closing')?.values.cat_1).toBe(120)

    const soe = emptyI5ContractCostState('soe')
    expect(soe.rows.some((row) => row.key === 'impairment')).toBe(false)
  })

  it('动态类别改名保持稳定 key，重复名拒绝', () => {
    const state = normalizeI5ContractCostState({
      categories: [{ id: 'cat_1', label: '销售佣金' }, { id: 'cat_2', label: '渠道费' }],
      rows: [],
    }, 'listed')
    expect(renameI5ContractCostCategory(state, 'cat_1', '中介佣金')).toBe(true)
    expect(state.categories[0]).toEqual({ id: 'cat_1', label: '中介佣金' })
    expect(renameI5ContractCostCategory(state, 'cat_1', '渠道费')).toBe(false)
  })

  it('合同取得成本行与动态列结构使用同一类别身份', () => {
    const state = emptyI5ContractCostState('listed')
    updateI5ContractCostValue(state, 'opening', 'cat_1', 12)
    const columns = buildI5ContractCostColumns(state)
    const rows = buildI5ContractCostRows(state)
    expect(columns.map((column) => column.key)).toEqual(['label', 'cat_1', '合计'])
    expect(rows[0]).toMatchObject({ label: '期初余额', cat_1: 12, 合计: 12 })
    // P1：列键集 ≡ 每行数据键集（row_type 是行类型标记，不是数据列）
    const columnKeys = columns.map((column) => column.key).sort()
    for (const row of rows) {
      expect(Object.keys(row).filter((key) => key !== 'row_type').sort()).toEqual(columnKeys)
    }
    expect(buildI5ContractCostColumns().map((column) => column.key)).toEqual(['label', 'cat_1', '合计'])
  })
})

describe('i5DisclosureSyncPayload', () => {
  it('上市子表：期末/上年年末=账面价值，含合计行', () => {
    const data = buildI5ListedSubTableData({
      rows: [{
        rowId: '1',
        item: '预付工程款',
        endGross: 100,
        endImpairment: 10,
        endBookValue: 90,
        priorGross: 50,
        priorImpairment: 0,
        priorBookValue: 50,
        isAutoFilled: true,
        remark: '',
      }],
    })
    const main = data['其他非流动资产']
    expect(main).toHaveLength(2)
    expect(main[0].end_carrying).toBe(90)
    expect(main[0].prior_carrying).toBe(50)
    expect(main[1].label).toBe('合计')
    expect(main[1].is_total).toBe(true)
  })

  it('国企子表：期末/年初余额', () => {
    const data = buildI5SoeSubTableData({
      rows: [{
        rowId: '1',
        item: '合同资产',
        endGross: 30,
        endImpairment: 0,
        endBookValue: 30,
        priorGross: 12,
        priorImpairment: 0,
        priorBookValue: 12,
        isAutoFilled: false,
        remark: '',
      }],
    })
    const main = data['其他非流动资产']
    expect(main[0].期末余额).toBe(30)
    expect(main[0].年初余额).toBe(12)
  })

  it('合同取得成本动态表及两段政策正文进入载荷，上市/国企行集不同', () => {
    const listedCost = emptyI5ContractCostState('listed')
    listedCost.categories[0].label = '销售佣金'
    listedCost.policyCapitalization = '预计增量佣金可收回，按相关收入确认进度摊销。'
    listedCost.policyShortTerm = '摊销期不超过一年的于发生时计入损益。'
    updateI5ContractCostValue(listedCost, 'opening', 'cat_1', 100)
    updateI5ContractCostValue(listedCost, 'increase', 'cat_1', 50)
    updateI5ContractCostValue(listedCost, 'amortization', 'cat_1', 20)
    updateI5ContractCostValue(listedCost, 'impairment', 'cat_1', 10)
    const [listed] = buildI5ListedSyncPayloads('wp', ['listed_standalone'], {
      rows: [], contractCost: listedCost,
    })
    expect(listed.sub_table_data[I5_LISTED_SUBTABLE.contractCost].map((row) => row.label)).toEqual([
      '期初余额', '本年增加', '本年摊销', '本年计提减值损失', '期末余额',
    ])
    expect(listed.sub_table_data[I5_LISTED_SUBTABLE.contractCost].at(-1)).toMatchObject({ cat_1: 120, 合计: 120 })
    expect(listed.columns?.[I5_LISTED_SUBTABLE.contractCost].map((column) => column.label)).toEqual([
      '项  目', '销售佣金', '合计',
    ])
    expect(listed.sub_table_data._note_texts).toHaveLength(2)

    const soeCost = emptyI5ContractCostState('soe')
    const [soe] = buildI5SoeSyncPayloads('wp', ['soe_standalone'], { rows: [], contractCost: soeCost })
    expect(soe.sub_table_data[I5_SOE_SUBTABLE.contractCost].map((row) => row.label)).toEqual([
      '期初余额', '本年增加', '本年摊销', '期末余额',
    ])
  })

  it('同步载荷章节：上市五、31 / 国企八、32', () => {
    const listed = buildI5ListedSyncPayloads('wp', ['listed_standalone'], { rows: [] })
    expect(listed[0].section_id).toBe(I5_NOTE_SECTION.listed)
    const soe = buildI5SoeSyncPayloads('wp', ['soe_standalone'], { rows: [] })
    expect(soe[0].section_id).toBe(I5_NOTE_SECTION.soe)
  })

  it('准则过滤：仅上市准则时国企不同步', () => {
    expect(isI5DisclosureApplicable('soe', ['listed_standalone'])).toBe(false)
    expect(buildI5SoeSyncPayloads('wp', ['listed_standalone'], { rows: [] })).toHaveLength(0)
  })

  it('合计汇总', () => {
    const t = summarizeI5Disclosure([
      {
        rowId: 'a', item: 'A', endGross: 10, endImpairment: 1, endBookValue: 9,
        priorGross: 5, priorImpairment: 0, priorBookValue: 5, isAutoFilled: false, remark: '',
      },
      {
        rowId: 'b', item: 'B', endGross: 20, endImpairment: 2, endBookValue: 18,
        priorGross: 8, priorImpairment: 1, priorBookValue: 7, isAutoFilled: false, remark: '',
      },
    ])
    expect(t.endBookValue).toBe(27)
    expect(t.priorBookValue).toBe(12)
  })

  it('章节识别', () => {
    expect(isI5OtherNoncurrentNoteSection('五、31')).toBe(true)
    expect(isI5OtherNoncurrentNoteSection('八、32 其他非流动资产')).toBe(true)
    expect(isI5OtherNoncurrentNoteSection('五、29')).toBe(false)
  })
})
