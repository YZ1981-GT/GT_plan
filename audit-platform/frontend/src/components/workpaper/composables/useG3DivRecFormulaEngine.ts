/**
 * G3 应收股利 — 公式引擎（借方科目 1131）
 *
 * 核心公式：
 * - 股利测算：持股数量 × 每股股利
 * - 借方余额：期初 + 借方(宣告) - 贷方(收回)（资产类）
 * - 分红率：分红总额 / 净利润 × 100%（净利润≤0→0）
 * - 权益份额：净资产 × 持股比例/100
 *
 * Spec: .kiro/specs/g3-dividend-receivable/ Requirement 9
 */
import { calendarDaysBetween } from '@/utils/calendarDays'

export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/** 应收股利 = 持股数量 × 每股股利 */
export function calcDividend(shares: number, dps: number): number {
  return shares * dps
}

/** 实际分红率 = 分红总额 / 净利润 × 100%（净利润≤0→0） */
export function calcPayoutRatio(dividendTotal: number, netProfit: number): number {
  if (netProfit <= 0) return 0
  return (dividendTotal / netProfit) * 100
}

/**
 * 借方余额 = 期初 + 借方 - 贷方
 *
 * @formula 期初未审 + 本期宣告(借方) − 本期收回(贷方)
 * @name 期末未审
 * @category 计算
 * @sheet G3-1
 * @id g3-1.debit-balance
 * @order 20
 * @source 借方科目期末未审，同 G3-2 期末数（calcDebitBalance）
 *
 * @formula 期初 + 本期宣告(借方) − 本期收回(贷方)
 * @name 期末余额
 * @category 计算
 * @sheet G3-2
 * @id g3-2.debit-balance
 * @order 10
 * @source 借方科目明细期末余额（calcDebitBalance）
 */
export function calcDebitBalance(opening: number, debit: number, credit: number): number {
  return opening + debit - credit
}

/**
 * 审定 = 未审 + AJE + RJE
 *
 * @formula 期初未审 + 期初 AJE + 期初 RJE
 * @name 期初审定
 * @category 计算
 * @sheet G3-1
 * @id g3-1.adjusted-amount
 * @order 10
 * @source 期初审定（calcAdjustedAmount）
 *
 * @formula 期末未审 + 期末 AJE + 期末 RJE
 * @name 期末审定
 * @category 计算
 * @sheet G3-1
 * @id g3-1.adjusted-amount-2
 * @order 30
 * @source 期末审定（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/** 逾期天数 = MAX(0, 当前日期 - 约定日)，按日历日（调用方传 `new Date()` 对 `new Date('YYYY-MM-DD')`，
 *  直接相减在北京时间 0~8 点会少一天，见 utils/calendarDays） */
export function calcOverdueDays(currentDate: Date, dueDate: Date): number {
  const days = calendarDaysBetween(dueDate, currentDate)
  return days !== null && days > 0 ? days : 0
}

/** 期末应收 = 应收股利 - 已收金额 */
export function calcNetReceivable(receivable: number, received: number): number {
  return receivable - received
}

/** 权益份额 = 净资产 × 持股比例/100 */
export function calcEquityShare(netAssets: number, ratio: number): number {
  return netAssets * ratio / 100
}

/**
 * 借贷平衡校验
 *
 * @formula Σ 借方金额 = Σ 贷方金额
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G3-3
 * @id g3-3.balanced
 * @order 10
 * @source 调整分录借贷平衡
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + v, 0)
  const c = credits.reduce((s, v) => s + v, 0)
  return Math.abs(d - c) < 0.01
}

/** 审定数（alias） */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return calcAdjustedAmount(unadjusted, aje, rje)
}

/** 期末余额 = 期初 + 借方 - 贷方（alias） */
export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return calcDebitBalance(prior, debit, credit)
}

/**
 * @formula 期末审定 − 期初审定；÷ 期初审定
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G3-1
 * @id g3-1.change-amount
 * @order 50
 * @source 期初=0→''/N/A；|变动率|>30% 原因分析必填（calcChangeAmount/calcChangeRate）
 */
export function calcChangeAmount(current: number, prior: number): number {
  return current - prior
}

export function calcChangeRate(prior: number, current: number): number | '' | 'N/A' {
  if (prior === 0 && current === 0) return ''
  if (prior === 0) return 'N/A'
  return (current - prior) / prior
}

/**
 * @formula Σ 各被投资方行
 * @name 合计
 * @category 计算
 * @sheet G3-1
 * @id g3-1.subtotal
 * @order 40
 * @source 审定表合计（calcSubtotal）
 * @owner useG3Adjudication
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + v, 0)
}

export function isChangeRateExceeding(rate: number | '' | 'N/A', threshold: number): boolean {
  if (rate === '' || rate === 'N/A') return false
  return Math.abs(rate) > threshold
}
