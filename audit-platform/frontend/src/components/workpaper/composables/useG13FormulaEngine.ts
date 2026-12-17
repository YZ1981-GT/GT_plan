/**
 * G13 公允价值变动收益 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g13-fair-value-changes/
 */
import { amountsEqualToCent } from './templateAmountEquals'

export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : 0
}

/**
 * 审定数 = 未审 + 调整
 *
 * @formula 未审数 + 账项调整
 * @name 审定数
 * @category 计算
 * @sheet G13-1
 * @id g13-1.adjusted-amount
 * @order 10
 * @source 损益类各行审定（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, adjustment: number): number {
  return unadjusted + adjustment
}

/**
 * 公允价值变动 = 期末 - 期初
 *
 * @formula 期末公允价值 − 期初公允价值
 * @name 公允价值变动
 * @category 计算
 * @sheet G13-2
 * @id g13-2.fv-change
 * @order 10
 * @source （calcFVChange）
 */
export function calcFVChange(opening: number, closing: number): number {
  return closing - opening
}

/**
 * 变动额 = 本期审定 - 上期审定
 *
 * @formula 本期审定 − 上期审定；÷ |上期审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G13-1
 * @id g13-1.change-amount
 * @order 20
 * @source 期初为 0 时变动不计算；变动率超 30% 须说明原因（calcChangeAmount、calcChangeRate）
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return currentAudited - priorAudited
}

/** 变动率 = (本期 - 上期) / |上期|；上期为 0 时 null */
export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * 借贷平衡
 *
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G13-3
 * @id g13-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

/**
 * 差异 = fvChange - adjustedAmount（交叉验证）
 *
 * @formula |公允价值变动 − 审定数| ≤ 容差
 * @name FV变动 ↔ 审定核对
 * @category logic_check
 * @sheet G13-2
 * @id g13-2.variance
 * @order 50
 * @source （calcVariance、isFvReconciled）
 */
export function calcVariance(fvChange: number, adjustedAmount: number): number {
  return fvChange - adjustedAmount
}

export function isFvReconciled(fvChange: number, adjustedAmount: number, tolerance = 0.01): boolean {
  return Math.abs(fvChange - adjustedAmount) <= tolerance
}

/**
 * 对应科目公允价值恒等式（对齐致同 G13-2）：
 * 公允价值 = 成本 + 累计公允价值变动
 *
 * @formula 成本 + 累计公允价值变动
 * @name 公允价值(恒等)
 * @category 计算
 * @sheet G13-2
 * @id g13-2.fair-value-from-parts
 * @order 20
 * @source （calcFairValueFromParts）
 */
export function calcFairValueFromParts(cost: number, cumulativeFvChange: number): number {
  return parseNum(cost) + parseNum(cumulativeFvChange)
}

/**
 * 核对：成本 + 累计公允价值变动 = 公允价值
 *
 * @formula 成本 + 累计公允价值变动 = 公允价值（容差 0.01）
 * @name BS 公允价值核对
 * @category logic_check
 * @sheet G13-2
 * @id g13-2.is-bs-fv-reconciled
 * @order 30
 * @source （isBsFvReconciled）
 */
export function isBsFvReconciled(
  cost: number,
  cumulativeFvChange: number,
  fairValue: number,
  tolerance = 0.01,
): boolean {
  return Math.abs(calcFairValueFromParts(cost, cumulativeFvChange) - parseNum(fairValue)) <= tolerance
}

/**
 * 计入损益 ↔ 损益科目审定数勾稽（模板 K = `J=D`）：按分相等。
 * 原为 `|差| ≤ 0.01`，差一分时会因浮点尾差判成一致，与模板相反。
 *
 * @formula 计入损益金额 = 损益科目审定数（容差 0.01）
 * @name 计入损益 ↔ 损益审定核对
 * @category logic_check
 * @sheet G13-2
 * @id g13-2.is-pl-reconciled
 * @order 40
 * @source （isPlReconciled）
 */
export function isPlReconciled(amountInPl: number, audited: number): boolean {
  return amountsEqualToCent(parseNum(amountInPl), parseNum(audited))
}

export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}
