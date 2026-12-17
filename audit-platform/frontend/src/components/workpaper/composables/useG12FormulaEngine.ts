/**
 * G12 净敞口套期收益 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g12-net-hedge-gains/
 */
export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  if (typeof v === 'string' && v.trim() === '') return 0
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : 0
}

/**
 * @formula 未审数 + 账项调整
 * @name 审定数
 * @category 计算
 * @sheet G12-1
 * @id g12-1.adjusted-amount
 * @order 10
 * @source 损益类各行审定（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, adjustment: number): number {
  return unadjusted + adjustment
}

/**
 * @formula 期末公允价值 − 期初公允价值
 * @name 公允价值变动
 * @category 计算
 * @sheet G12-2
 * @id g12-2.fv-change
 * @order 10
 * @source （calcFVChange）
 */
export function calcFVChange(opening: number, closing: number): number {
  return closing - opening
}

/**
 * @formula 本期审定 − 上期审定；÷ |上期审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G12-1
 * @id g12-1.change-amount
 * @order 20
 * @source 期初为 0 时变动不计算；变动率超 20% 高亮（calcChangeAmount、calcChangeRate）
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return currentAudited - priorAudited
}

export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * @formula |套期工具变动 − 被套期项目变动|
 * @name 套期无效部分
 * @category 计算
 * @sheet G12-2
 * @id g12-2.hedge-ineffectiveness
 * @order 20
 * @source 套期有效性评估（calcHedgeIneffectiveness）
 */
export function calcHedgeIneffectiveness(instrumentChange: number, itemChange: number): number {
  return Math.abs(instrumentChange - itemChange)
}

/**
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G12-3
 * @id g12-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

export function calcVariance(computed: number, actual: number): number {
  return computed - actual
}

export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}

/**
 * @formula 任一核对项 = 否 → 异常
 * @name 凭证异常判定
 * @category logic_check
 * @sheet G12-凭证
 * @id g12-x.is-voucher-abnormal
 * @order 10
 * @source （isVoucherAbnormal）
 */
export function isVoucherAbnormal(checks: Array<boolean | null>): boolean {
  return checks.some((c) => c === false)
}
