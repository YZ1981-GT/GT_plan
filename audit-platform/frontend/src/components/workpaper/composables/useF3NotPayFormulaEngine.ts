/**
 * F3 应付票据 — 公式引擎（贷方科目 2201）
 * Spec: .kiro/specs/f3-notes-payable/ Requirement 11
 */
import { calendarDaysBetween } from '@/utils/calendarDays'

export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/**
 * 应付利息 = 面值 × 利率/100 × 天数/360
 *
 * @formula 票面金额 × 票面利率% × 期限 ÷ 360
 * @name 应计利息
 * @category 计算
 * @sheet F3-4
 * @id f3-4.payable-interest
 * @order 20
 * @source 应计利息；无日期时退化为 票面金额 × 票面利率%（calcInterest）
 * @owner useF3InterestCalc
 */
export function calcInterest(principal: number, ratePct: number, days: number): number {
  if (principal < 0 || days < 0) return 0
  return (principal * ratePct / 100 * days) / 360
}

/** 逾期天数 = MAX(0, 当前日 - 到期日)，按日历日（到期日字符串按 UTC 零点解析而 asOf 是本地时刻，
 *  直接相减在北京时间 0~8 点会少一天，见 utils/calendarDays）
 *
 * @formula MAX(0, 资产负债表日 − 到期日)
 * @name 逾期天数
 * @category 计算
 * @sheet F3-5
 * @id f3-5.overdue-days
 * @order 20
 * @source 逾期天数（calcOverdueDays）
 * @owner useF3OverdueCheck
 */
export function calcOverdueDays(dueDateStr: string, asOf: Date = new Date()): number {
  if (!dueDateStr) return 0
  const days = calendarDaysBetween(dueDateStr, asOf)
  return days !== null && days > 0 ? days : 0
}

/**
 * 贷方余额 = 期初 + 贷方(增加) - 借方(减少)
 *
 * @formula 期初未审 + 本期贷方（开票） − 本期借方（承兑/兑付）
 * @name 期末未审数
 * @category 计算
 * @sheet F3-1
 * @id f3-1.closing-unadjusted
 * @order 20
 * @source 贷方负债期末未审，同 F3-2 O = L + M − N（calcCreditBalance）
 * @owner useF3Adjudication
 *
 * @formula 期初余额 + 本期开票（贷方） − 本期兑付（借方）
 * @name 期末未审数
 * @category 计算
 * @sheet F3-2
 * @id f3-2.closing-unadjusted
 * @order 10
 * @source 贷方负债期末余额（calcCreditBalance）
 * @owner useF3Detail
 */
export function calcCreditBalance(opening: number, credit: number, debit: number): number {
  return opening + credit - debit
}

/** 审定 = 未审 + AJE + RJE */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/** 集中度 = amount / total × 100 */
export function calcConcentration(amount: number, total: number): number {
  if (total <= 0) return 0
  return (amount / total) * 100
}

/** 借贷平衡 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + v, 0)
  const c = credits.reduce((s, v) => s + v, 0)
  return Math.abs(d - c) < 0.01
}

/**
 * @formula 期初未审 + 期初 AJE + 期初 RJE
 * @name 期初审定数
 * @category 计算
 * @sheet F3-1
 * @id f3-1.opening-audited
 * @order 10
 * @source 期初审定（calcAuditedAmount）
 * @owner useF3Adjudication
 *
 * @formula 期末未审 + 期末 AJE + 期末 RJE
 * @name 期末审定数
 * @category 计算
 * @sheet F3-1
 * @id f3-1.closing-audited
 * @order 30
 * @source 期末审定（calcAuditedAmount）
 * @owner useF3Adjudication
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return calcAdjustedAmount(unadjusted, aje, rje)
}

export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return calcCreditBalance(prior, credit, debit)
}

/**
 * @formula Σ 各票据类别（银行/商业/供应链/其他）
 * @name 合计
 * @category 计算
 * @sheet F3-1
 * @id f3-1.subtotal
 * @order 40
 * @source 审定表合计（calcSubtotal）
 * @owner useF3Adjudication
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + v, 0)
}

export function calcChangeAmount(current: number, prior: number): number {
  return current - prior
}

export function calcChangeRate(prior: number, current: number): number | '' | 'N/A' {
  if (prior === 0 && current === 0) return ''
  if (prior === 0) return 'N/A'
  return (current - prior) / prior
}

export function isChangeRateExceeding(rate: number | '' | 'N/A', threshold: number): boolean {
  if (rate === '' || rate === 'N/A') return false
  return Math.abs(rate) > threshold
}

/** 应计天数 = 截止日 - 起始日 */
export function calcAccruedDays(startStr: string, endStr: string): number {
  if (!startStr || !endStr) return 0
  const start = new Date(startStr)
  const end = new Date(endStr)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return 0
  const diff = end.getTime() - start.getTime()
  return diff > 0 ? Math.floor(diff / 86400000) : 0
}

/**
 * 期限(天) = 到期日 - 出票日
 *
 * @formula 到期日 − 出票日
 * @name 期限（天）
 * @category 计算
 * @sheet F3-4
 * @id f3-4.term-days
 * @order 10
 * @source 票据期限（calcTermDays）
 * @owner useF3InterestCalc
 *
 * @formula 到期日 − 出票日
 * @name 期限（天）
 * @category 计算
 * @sheet F3-5
 * @id f3-5.term-days
 * @order 10
 * @source 票据期限（calcTermDays）
 * @owner useF3OverdueCheck
 */
export function calcTermDays(issueStr: string, dueStr: string): number {
  return calcAccruedDays(issueStr, dueStr)
}
