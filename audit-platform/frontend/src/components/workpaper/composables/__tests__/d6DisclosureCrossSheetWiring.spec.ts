/**
 * D6 披露表 ← 跨表数据的字段对接守卫（spec d5-d6-d7-formula-hub-linkage §9 G6）。
 *
 * 2026-12 【测试】项目实测：附注「合同资产减值准备」表恒为 0。根因是 useD6Disclosure 读
 * `impairmentChangesForDisclosure.changes`、`eclForDisclosure.categories / singleItems / totalBalance`，
 * 而 useD6CrossSheet 只给 `rows` / `singleRows` / `agingGroups` —— 两边从未对上，
 * 国企 (2) 与上市 (2)(3)(5) 四节恒空。既有用例只喂 `ref({})`，测不到。
 * 本用例用真实 useD6CrossSheet 产出喂 useD6Disclosure。
 */
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useD6CrossSheet } from '../useD6CrossSheet'
import { useD6Disclosure } from '../useD6Disclosure'
import type { ChecklistResponse } from '../useD6FormData'

function resp(itemId: string, value: unknown): [string, ChecklistResponse] {
  return [itemId, { item_id: itemId, conclusion: null, remark: JSON.stringify(value) } as unknown as ChecklistResponse]
}

function build() {
  const allResponses = ref(new Map<string, ChecklistResponse>([
    resp('D6-3-rows', [{
      rowId: 'r1', itemName: '甲工程单项计提', category: 'single', priorUnadjusted: 50, priorAje: 0, priorRje: 0,
      priorAudited: 50, provision: 20, otherIncrease: 0, reversal: 0, writeOff: 0, otherDecrease: 0,
      endUnadjusted: 70, endAje: 10, endRje: 0, endAudited: 80,
    }]),
    resp('D6-8-single-rows', [{ debtorName: '甲客户', auditedBalance: 300, expectedProvision: 60, lossRate: 0.2, basis: '诉讼' }]),
    resp('D6-8-groups', [{ groupName: '账龄组合', rows: [{ agingBand: '1年以内', auditedBalance: 700, expectedProvision: 20, lossRate: 0.03 }] }]),
  ]))
  const crossSheet = useD6CrossSheet({ allResponses })
  return useD6Disclosure({
    allResponses,
    crossSheet: crossSheet as any,
    saveImmediate: async () => {},
    debouncedSave: () => {},
    wpId: ref('wp-1'),
    projectId: ref('proj-1'),
  } as any)
}

const section = (sections: any[], key: string) => sections.find((s) => s.sectionKey === key)

describe('D6 披露表读得到跨表数据', () => {
  it('国企 (2) 合同资产减值准备：审定期初 + 计提（含期末审计调整）= 审定期末', () => {
    const rows = section(build().soeSections.value, 'soe-2').rows
    expect(rows).toHaveLength(1)
    expect(rows[0]).toMatchObject({ label: '甲工程单项计提', priorBalance: 50, provision: 30, endBalance: 80 })
  })

  it('国企 (2)：其他增减与期初调整没有单独的列 ⇒ 并入计提，逐行仍 期初 + 计提 − 转回 − 核销 = 期末', () => {
    const allResponses = ref(new Map<string, ChecklistResponse>([resp('D6-3-rows', [{
      rowId: 'r1', itemName: '乙组合', category: 'group', priorUnadjusted: 40, priorAje: 5, priorRje: 0,
      priorAudited: 45, provision: 10, otherIncrease: 3, reversal: 2, writeOff: 1, otherDecrease: 4,
      endUnadjusted: 46, endAje: -6, endRje: 0, endAudited: 40,
    }])]))
    const d = useD6Disclosure({ allResponses, crossSheet: useD6CrossSheet({ allResponses }) as any, saveImmediate: async () => {},
      debouncedSave: () => {}, wpId: ref('wp-1'), projectId: ref('proj-1') } as any)
    const [row] = section(d.soeSections.value, 'soe-2').rows
    expect(row.provision).toBe(10 + 3 - 4 - 6 - 5)
    expect(row.priorBalance + row.provision - row.reversal - row.writeOff).toBe(row.endBalance)
  })

  it('上市 (5) 本期计提 / 转回 / 核销', () => {
    const rows = section(build().listedSections.value, 'listed-5').rows
    expect(rows.map((r: any) => [r.label, r.provision])).toEqual([['甲工程单项计提', 30]])
  })

  it('上市 (2) 按单项 / 按组合两类 + (3) 单项明细', () => {
    const listed = build().listedSections.value
    const cats = section(listed, 'listed-2').rows
    expect(cats.map((r: any) => [r.label, r.endBalance, r.endAmount])).toEqual([
      ['按单项计提坏账准备', 300, 60], ['按组合计提坏账准备', 700, 20],
    ])
    expect(cats[0].endLossRate).toBeCloseTo(20)
    const single = section(listed, 'listed-3').rows
    expect(single.map((r: any) => [r.label, r.balance, r.provision, r.reason])).toEqual([['甲客户', 300, 60, '诉讼']])
  })
})
