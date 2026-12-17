/**
 * G2 应收利息 — 公式引擎（借方科目 1132）
 *
 * 核心公式：
 * - 利息测算：面值 × 利率/100 × 天数/365（债券惯例，区别于F3的360天票据惯例）
 * - 借方余额：期初 + 借方 - 贷方（资产类）
 * - ECL三阶段：EAD × PD × LGD
 *
 * Spec: .kiro/specs/g2-interest-receivable/ Requirement 12
 */
import { calendarDaysBetween } from '@/utils/calendarDays'

export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/**
 * 应收利息 = 面值 × 利率/100 × 天数/365（365天基准）
 *
 * @formula 面值 × 利率% ÷ 100 × 天数 ÷ 365
 * @name 应收利息
 * @category 计算
 * @sheet G2-2
 * @id g2-2.interest365
 * @order 20
 * @source 债券惯例 365 天基准（区别于 F3 票据 360 天）（calcInterest365）
 *
 * @formula 面值 × 利率% ÷ 100 × 天数 ÷ 365
 * @name 应收利息测算
 * @category 计算
 * @sheet G2-5
 * @id g2-5.interest365
 * @order 10
 * @source 独立利息测算表（ + ）（calcInterest365、calcAccruedDays）
 */
export function calcInterest365(principal: number, ratePct: number, days: number): number {
  if (principal < 0 || days < 0) return 0
  return (principal * ratePct / 100 * days) / 365
}

/**
 * 计息天数 = 截止日 - 起始日
 *
 * @formula 截止日 − 起始日
 * @name 计息天数
 * @category 计算
 * @sheet G2-2
 * @id g2-2.accrued-days
 * @order 30
 * @source 计息天数（calcAccruedDays）
 */
export function calcAccruedDays(startStr: string, endStr: string): number {
  if (!startStr || !endStr) return 0
  const start = new Date(startStr)
  const end = new Date(endStr)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return 0
  const diff = end.getTime() - start.getTime()
  return diff > 0 ? Math.floor(diff / 86400000) : 0
}

/**
 * 借方余额 = 期初 + 借方 - 贷方
 *
 * @formula 期初 + 借方 − 贷方
 * @name 借方余额
 * @category 计算
 * @sheet G2-2
 * @id g2-2.debit-balance
 * @order 10
 * @source 资产类期末余额（calcDebitBalance / calcEndBalance）
 */
export function calcDebitBalance(opening: number, debit: number, credit: number): number {
  return opening + debit - credit
}

/** 审定 = 未审 + AJE + RJE */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/**
 * 审定数（alias）
 *
 * @formula 未审数 + 账项调整
 * @name 审定数
 * @category 计算
 * @sheet G2-1
 * @id g2-1.audited-amount
 * @order 10
 * @source 各叶子行审定（期初/期末各自）（calcAuditedAmount）
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return calcAdjustedAmount(unadjusted, aje, rje)
}

/**
 * ECL = EAD × PD × LGD
 *
 * @formula EAD × PD × LGD
 * @name 预期信用损失(ECL)
 * @category 计算
 * @sheet G2-ECL
 * @id g2-7.ecl
 * @order 10
 * @source 三阶段预期信用损失（calcECL）
 */
export function calcECL(ead: number, pd: number, lgd: number): number {
  if (ead < 0 || pd < 0 || lgd < 0) return 0
  return ead * pd * lgd
}

/**
 * 逾期天数 = MAX(0, 当前日 - 约定日)，按日历日（见 utils/calendarDays）
 *
 * @formula MAX(0, 当前日 − 约定到期日)
 * @name 逾期天数
 * @category 计算
 * @sheet G2-ECL
 * @id g2-7.overdue-days
 * @order 20
 * @source 逾期天数（calcOverdueDays）
 */
export function calcOverdueDays(dueDateStr: string, asOf: Date = new Date()): number {
  if (!dueDateStr) return 0
  const days = calendarDaysBetween(dueDateStr, asOf)
  return days !== null && days > 0 ? days : 0
}

/**
 * 阶段判定：已减值→3, 显著增加→2, 否则→1
 *
 * @formula 已减值→阶段3；信用风险显著增加→阶段2；否则→阶段1
 * @name 阶段判定
 * @category logic_check
 * @sheet G2-ECL
 * @id g2-7.determine-stage
 * @order 30
 * @source 阶段判定（determineStage）
 */
export function determineStage(impaired: boolean, significantIncrease: boolean): 1 | 2 | 3 {
  if (impaired) return 3
  if (significantIncrease) return 2
  return 1
}

/**
 * 借贷平衡校验
 *
 * @formula Σ 借方金额 = Σ 贷方金额
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G2-4
 * @id g2-4.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + v, 0)
  const c = credits.reduce((s, v) => s + v, 0)
  return Math.abs(d - c) < 0.01
}

/**
 * 期末应收 = 应计利息 - 已收利息
 *
 * @formula 应计利息 − 已收利息
 * @name 期末应收
 * @category 计算
 * @sheet G2-2
 * @id g2-2.net-receivable
 * @order 40
 * @source 净应收（calcNetReceivable）
 */
export function calcNetReceivable(accrued: number, received: number): number {
  return accrued - received
}

/**
 * ECL差异 = 测算ECL - 企业计提
 *
 * @formula 测算 ECL − 企业计提
 * @name ECL 差异
 * @category logic_check
 * @sheet G2-ECL
 * @id g2-7.ecl-variance
 * @order 40
 * @source 预期信用损失与企业计提核对（calcECLVariance）
 */
export function calcECLVariance(calculatedECL: number, companyProvision: number): number {
  return calculatedECL - companyProvision
}

/**
 * 应计提 = 审定余额 × 损失率（账龄组合口径）
 *
 * @formula 审定余额 × 损失率
 * @name 应计提
 * @category 计算
 * @sheet G2-3
 * @id g2-3.expected-provision
 * @order 10
 * @source 账龄组合口径应计提（calcExpectedProvision）
 */
export function calcExpectedProvision(balance: number, lossRate: number): number {
  return balance * lossRate
}

/**
 * 差异 = 应计提 − 账面坏账准备
 *
 * @formula 应计提 − 账面坏账准备
 * @name 差异
 * @category logic_check
 * @sheet G2-3
 * @id g2-3.ecl-difference
 * @order 20
 * @source 与账面核对（calcEclDifference）
 */
export function calcEclDifference(expectedProvision: number, bookBalance: number): number {
  return expectedProvision - bookBalance
}

/** 期末余额（alias for calcDebitBalance） */
export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return calcDebitBalance(prior, debit, credit)
}

/**
 * @formula 期末审定 − 期初审定；变动额 ÷ 期初审定
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G2-1
 * @id g2-1.change-amount
 * @order 50
 * @source 期初=0→''/N/A；|变动率|>阈值差异分析必填（calcChangeAmount/calcChangeRate）
 */
export function calcChangeAmount(current: number, prior: number): number {
  return current - prior
}

export function calcChangeRate(prior: number, current: number): number | '' | 'N/A' {
  if (prior === 0 && current === 0) return ''
  if (prior === 0) return 'N/A'
  return (current - prior) / prior
}

export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + v, 0)
}

export function isChangeRateExceeding(rate: number | '' | 'N/A', threshold: number): boolean {
  if (rate === '' || rate === 'N/A') return false
  return Math.abs(rate) > threshold
}
