/**
 * C24-5 异常分录索引号 chip 的悬停上下文。
 *
 * 缺陷：C24AnomalyEntrySheet 给 GtIndexChip 的 `context`（文字，显示在悬停提示里）传了对象，
 * 提示里只显示「[object Object]」。现改为 buildC24IndexContext 摘成一行文字。
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import type { JournalEntry } from '@/composables/useC24AnalyticsEngine'
import { buildC24IndexContext } from '../c24/c24IndexContext'

function entry(over: Partial<JournalEntry> = {}): JournalEntry {
  return {
    voucherDate: '2025-01-05',
    voucherMonth: 1,
    voucherType: '付',
    voucherNo: '付-001',
    summary: '支付咨询费',
    accountCode: '6602',
    accountName: '管理费用',
    debit: 1000,
    credit: 0,
    voucherSheets: '1',
    preparer: '张三',
    reviewer: '李四',
    poster: '王五',
    ...over,
  }
}

describe('buildC24IndexContext', () => {
  it('把分录摘成一行文字，不再是对象', () => {
    const text = buildC24IndexContext(entry())
    expect(typeof text).toBe('string')
    expect(text).not.toContain('[object Object]')
    expect(text).toBe('来源 C24-5，凭证号 付-001，日期 2025-01-05，科目 6602 管理费用，金额 1000，摘要 支付咨询费')
  })

  it('借方为 0 时取贷方金额，空字段跳过', () => {
    const text = buildC24IndexContext(entry({ debit: 0, credit: 250, summary: '', accountName: '' }))
    expect(text).toBe('来源 C24-5，凭证号 付-001，日期 2025-01-05，科目 6602，金额 250')
  })

  it('没有分录时只给来源', () => {
    expect(buildC24IndexContext(undefined)).toBe('来源 C24-5')
  })

  it('接线：异常分录页把文字上下文传给 GtIndexChip', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'c24', 'C24AnomalyEntrySheet.vue'), 'utf-8')
    expect(src).toMatch(/:context="buildC24IndexContext\(row\.entry\)"/)
    expect(src).not.toMatch(/function buildIndexContext\(/)
  })
})
