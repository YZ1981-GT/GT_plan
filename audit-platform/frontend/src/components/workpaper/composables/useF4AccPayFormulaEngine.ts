/**
 * 应付账款 — 公式引擎（贷方科目 2202）
 *
 * Spec: .kiro/specs/f4-accounts-payable/ Task 2.1
 * 8个纯函数 + parseNum + 辅助函数
 */
import { calendarDaysBetween } from '@/utils/calendarDays'

/** 安全数值解析：null/undefined/NaN/空→0 */
export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/**
 * Property 1: 贷方余额 = 期初 + 贷方 - 借方
 *
 * @formula 期初 + 本期贷方 − 本期借方
 * @name 期末余额
 * @category 计算
 * @sheet F4-2
 * @id f4-2.closing-balance
 * @order 10
 * @source 贷方负债期末余额（calcCreditBalance）
 * @owner useF4Detail
 *
 * @formula 期初余额 + 本期贷方 − 本期借方
 * @name 期末余额
 * @category 计算
 * @sheet F4-7
 * @id f4-7.closing-balance
 * @order 10
 * @source 平均付款期区逐行计算（computeF4UnrecordedRow、calcCreditBalance）
 * @owner useF4UnrecordedCheck
 */
export function calcCreditBalance(opening: number, credit: number, debit: number): number {
  return opening + credit - debit
}

/**
 * Property 2: 审定数 = 未审 + AJE + RJE
 *
 * @formula 未审 + AJE + RJE
 * @name 期初/期末审定数
 * @category 计算
 * @sheet F4-1
 * @id f4-1.audited
 * @order 10
 * @source 审定数（calcAdjustedAmount）
 * @owner useF4Adjudication
 */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/** 账龄合计 = 各账龄段SUM */
export function calcAgingTotal(...segments: number[]): number {
  return segments.reduce((s, v) => s + v, 0)
}

/** Property 3: 账龄交叉校验 = |账龄合计 - 期末余额| < 0.01 */
export function calcAgingCrossCheck(agingTotal: number, closingBalance: number): boolean {
  return Math.abs(agingTotal - closingBalance) < 0.01
}

/** Property 4: 集中度 = 金额/总额 × 100，总额=0→0 */
export function calcConcentration(amount: number, total: number): number {
  if (total === 0) return 0
  return (amount / total) * 100
}

/** Property 5: 变动率 = (本期-上期)/上期 × 100，上期=0→'N/A' */
export function calcChangeRate(current: number, prior: number): number | 'N/A' {
  if (prior === 0) return 'N/A'
  return ((current - prior) / prior) * 100
}

/** Property 6: 借贷平衡 = |SUM(debits) - SUM(credits)| < 0.01 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + v, 0)
  const c = credits.reduce((s, v) => s + v, 0)
  return Math.abs(d - c) < 0.01
}

/** Property 7: 挂账天数 = MAX(0, 当前日期 - 起始日)，按日历日（调用方传 `new Date()` 对
 *  `new Date('YYYY-MM-DD')`，直接相减在北京时间 0~8 点会少一天，见 utils/calendarDays） */
export function calcOutstandingDays(currentDate: Date, startDate: Date): number {
  const days = calendarDaysBetween(startDate, currentDate)
  return days !== null && days > 0 ? days : 0
}

/**
 * Property 8 辅助：小计求和
 *
 * @formula Σ 各性质行 / Σ 各账龄行
 * @name 合计
 * @category 计算
 * @sheet F4-1
 * @id f4-1.subtotal
 * @order 40
 * @source 性质/账龄区块合计（calcSubtotal）
 * @owner useF4Adjudication
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + v, 0)
}

// --- 兼容别名 (旧调用方保留) ---
export const calcAuditedAmount = calcAdjustedAmount
export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return calcCreditBalance(prior, credit, debit)
}
export function calcChangeAmount(current: number, prior: number): number {
  return current - prior
}
export function isChangeRateExceeding(rate: number | 'N/A', threshold: number): boolean {
  if (rate === 'N/A') return false
  return Math.abs(rate) > threshold
}
