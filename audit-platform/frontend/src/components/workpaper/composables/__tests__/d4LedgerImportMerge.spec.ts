/**
 * D4 序时账导入（spec d3-d4-formula-hub-linkage 续）
 *
 * - D4-2「从序时账导入」按产品名合并：同名一行只换 12 个月、其余列不动；新产品追加；同名多行不动并点名。
 *   原先每次都追加 ⇒ 导两次收入翻倍。
 * - D4-14「从序时账导入」改走序时账穿透接口：只列贷方有发生额的分录、金额取贷方。
 *   原先请求 `/auto-data/?source=tb_ledger`（没有这个路由）⇒ 恒失败。
 */
import { describe, expect, it } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { mergeLedgerMonths, type StoredRevenueRow } from '../useD4RevenueDetail'
import { ledgerEntriesForImport } from '../useD4WalkthroughTest'

const m = (v: number) => Array(12).fill(v)
const row = (product: string, months: number[], extra: Partial<StoredRevenueRow> = {}): StoredRevenueRow => ({
  rowId: `r-${product}`, product, months, auditAdjustment: 0, priorUnadjusted: 0, priorAdjustment: 0, remark: '', ...extra,
})

describe('D4-2 序时账导入按产品合并', () => {
  it('同名换月份、新增追加、同名多行不动；导两次不翻倍', () => {
    let n = 0
    const rows = [row('甲', m(1), { auditAdjustment: 5, remark: '人工' }), row('乙', m(2)), row('乙', m(3))]
    const ledger = [{ product: '甲', months: m(10) }, { product: '乙', months: m(20) }, { product: '丙', months: m(30) }]
    const once = mergeLedgerMonths(rows, ledger, () => `new-${++n}`)
    expect(once.updated).toEqual(['甲'])
    expect(once.added).toEqual(['丙'])
    expect(once.duplicates).toEqual(['乙'])
    expect(once.rows[0]).toMatchObject({ months: m(10), auditAdjustment: 5, remark: '人工' })
    expect(once.rows.slice(1, 3).map((r) => r.months)).toEqual([m(2), m(3)])
    expect(rows[0].months).toEqual(m(1)) // 不改入参
    const twice = mergeLedgerMonths(once.rows, ledger, () => `new-${++n}`)
    expect(twice.rows).toHaveLength(once.rows.length)
    expect(twice.added).toEqual([])
    const total = (rs: StoredRevenueRow[]) => rs.reduce((s, r) => s + r.months.reduce((a, b) => a + b, 0), 0)
    expect(total(twice.rows)).toBe(total(once.rows))
  })
})

describe('D4-14 序时账导入', () => {
  it('只列贷方分录、金额取贷方', () => {
    const items = [
      { voucher_date: '2025-03-01T00:00:00', voucher_no: '记-1', summary: '销售', credit_amount: '100.5', debit_amount: null },
      { voucher_date: '2025-12-31', voucher_no: '记-9', summary: '结转', credit_amount: 0, debit_amount: 900 },
    ]
    expect(ledgerEntriesForImport(items)).toEqual([{ date: '2025-03-01', voucherNo: '记-1', summary: '销售', amount: 100.5 }])
    expect(ledgerEntriesForImport(undefined)).toEqual([])
  })

  it('宿主不再请求不存在的 /auto-data/?source=tb_ledger', () => {
    const src = fs.readFileSync(path.resolve(__dirname, '../../d4/inspection/D4TabVoucherCheck.vue'), 'utf-8')
    expect(src).not.toMatch(/auto-data\/`/)
    expect(src).not.toMatch(/source:\s*'tb_ledger'/)
    expect(src).toMatch(/P_ledger\.entries\(/)
  })
})
