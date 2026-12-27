import type { JournalEntry } from '@/composables/useC24AnalyticsEngine'

/**
 * C24-5 异常分录行的索引号 chip 上下文。
 *
 * GtIndexChip 的 `context` 是一段文字，显示在悬停提示里；原来传的是对象，提示里只显示
 * 「[object Object]」。这里把分录摘成一行文字，字段与原对象一致（日期、金额、科目、摘要、凭证号、来源）。
 */
export function buildC24IndexContext(entry: JournalEntry | null | undefined): string {
  const parts: string[] = ['来源 C24-5']
  if (entry) {
    if (entry.voucherNo) parts.push(`凭证号 ${entry.voucherNo}`)
    if (entry.voucherDate) parts.push(`日期 ${entry.voucherDate}`)
    const account = [entry.accountCode, entry.accountName].filter(Boolean).join(' ')
    if (account) parts.push(`科目 ${account}`)
    const amount = entry.debit || entry.credit
    if (amount) parts.push(`金额 ${amount}`)
    if (entry.summary) parts.push(`摘要 ${entry.summary}`)
  }
  return parts.join('，')
}
