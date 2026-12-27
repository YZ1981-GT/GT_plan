/**
 * N2 国企披露表：N2-2 未填时期末取审定数、附注只推有数的税种行。
 * spec disclosure-dynamic-rows-from-workpaper R3（【测试】安徽 八、41 实测：期末 = 期初，合计对不上 TB 2221）。
 */
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { buildN2SyncPayload, N2_SUB_TABLE_KEYS } from '../n2NoteSectionMap'
import { n2SoeRowEnd, prefillFromAdjudication, useN2DisclosureTables } from '../useN2DisclosureTables'

const SEEDS = [
  { tax_type: '增值税', begin_unadj: 100, end_unadj: 250 },
  { tax_type: '企业所得税', begin_unadj: -30, end_unadj: 40 },
]

function soeTables(responses: Map<string, { conclusion?: string | null; remark?: string | null }>) {
  const t = useN2DisclosureTables({ variant: 'soe', allResponses: ref(responses), renderPrefill: ref(SEEDS) })
  t.restore()
  return t
}

function payloadRows(t: ReturnType<typeof soeTables>) {
  const p = t.buildPayload({ wpId: 'w', year: 2025 })
  return p.sub_table_data[N2_SUB_TABLE_KEYS.soe.taxes] as Array<Record<string, unknown>>
}

describe('N2 国企：期末审定数', () => {
  it('只有四表种子 ⇒ 期末 = 审定期末，应交 / 已交留空（不按 0 塌成期末 = 期初）', () => {
    const t = soeTables(new Map())
    const vat = t.soeRowsWithEnd.value.find((r) => r.item === '增值税')!
    expect(vat).toMatchObject({ opening: 100, payable: null, paid: null, end: 250 })
    const cit = t.soeRowsWithEnd.value.find((r) => r.item === '企业所得税')!
    expect(cit.end).toBe(40)
  })

  it('审定表已保存 ⇒ 优先用审定表的期初 / 期末', () => {
    const adj = [{ taxType: '增值税', beginAudited: 111, endAudited: 333 }]
    const t = soeTables(new Map([['N2-1-adjudication-rows', { conclusion: JSON.stringify(adj) }]]))
    const vat = t.soeRowsWithEnd.value.find((r) => r.item === '增值税')!
    expect(vat).toMatchObject({ opening: 111, end: 333 })
  })

  it('N2-2 明细齐全 ⇒ 按行内公式 期初 + 应交 − 已交', () => {
    const det = [{ taxType: '增值税', audBegin: 100, audPayable: 50, audPaid: 20 }]
    const { soeRows } = prefillFromAdjudication({ variant: 'soe', adjRows: [], detailRows: det })
    const vat = soeRows!.find((r) => r.item === '增值税')!
    expect(n2SoeRowEnd(vat)).toBe(130)
  })

  it('录入应交后改按公式算，不再沿用审定期末', () => {
    expect(n2SoeRowEnd({ item: 'x', opening: 100, payable: 10, paid: null, endAudited: 250 })).toBe(110)
    expect(n2SoeRowEnd({ item: 'x', opening: 100, payable: null, paid: null, endAudited: 250 })).toBe(250)
  })

  it('勾稽不对缺应交 / 已交的行报错', () => {
    const t = soeTables(new Map())
    // 勾稽结果的级别字段是 level（无 status 字段；原先按 status 过滤恒为空，断言从没起作用）
    expect(t.checks.value.filter((c) => c.level === 'error')).toEqual([])
  })
})

describe('N2 附注载荷按实际内容出行', () => {
  it('国企：只推有数的税种 + 合计，合计 = 审定期末之和', () => {
    const rows = payloadRows(soeTables(new Map()))
    // 顺序跟模板税种顺序（企业所得税在增值税前）
    expect(rows.map((r) => r.label)).toEqual(['企业所得税', '增值税', '合计'])
    expect(rows[2]).toMatchObject({ is_total: true, end: 290, opening: 70 })
  })

  it('上市：全空行不推，合计保留', () => {
    const p = buildN2SyncPayload('listed', {
      taxRows: [
        { item: '增值税', end: 5, prior: null },
        { item: '消费税', end: null, prior: 0 },
      ],
    }, { wpId: 'w', year: 2025 })
    const rows = p.sub_table_data[N2_SUB_TABLE_KEYS.listed.taxes] as Array<Record<string, unknown>>
    expect(rows.map((r) => r.label)).toEqual(['增值税', '合计'])
  })

  it('没有任何数 ⇒ 只剩合计行', () => {
    const t = useN2DisclosureTables({ variant: 'soe', allResponses: ref(new Map()), renderPrefill: ref([]) })
    t.restore()
    expect(payloadRows(t).map((r) => r.label)).toEqual(['合计'])
  })
})
