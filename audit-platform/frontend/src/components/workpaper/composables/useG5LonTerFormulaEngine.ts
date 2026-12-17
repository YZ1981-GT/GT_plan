/**
 * 长期应收款 — 公式引擎（借方科目）
 */
export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}
/**
 * @formula 未审数 + AJE + RJE
 * @name 审定数
 * @category 计算
 * @sheet G5-1
 * @id g5-1.audited-amount
 * @order 10
 * @source 各行审定（calcAuditedAmount）
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}
/**
 * @formula 期初 + 借方发生 − 贷方发生
 * @name 期末余额
 * @category 计算
 * @sheet G5-2
 * @id g5-2.end-balance
 * @order 10
 * @source 借方科目明细期末余额（calcEndBalance）
 */
export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return prior + debit - credit
}
/**
 * @formula 期末审定 − 期初审定；÷ 期初审定
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G5-1
 * @id g5-1.change-amount
 * @order 20
 * @source 期初=0→''/N/A（calcChangeAmount/calcChangeRate）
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
