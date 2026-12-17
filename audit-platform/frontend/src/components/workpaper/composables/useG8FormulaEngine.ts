/**
 * G8 其他权益工具投资 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g8-other-equity-instruments/
 */
export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  if (typeof v === 'number') return Number.isFinite(v) ? v : 0
  const s = String(v).trim()
  if (!s || s === 'NaN') return 0
  const n = Number(s)
  return Number.isFinite(n) ? n : 0
}

/** 借方余额 = 期初 + 借方 - 贷方（科目 1503） */
export function calcDebitBalance(opening: number, debit: number, credit: number): number {
  return parseNum(opening) + parseNum(debit) - parseNum(credit)
}

/**
 * 审定数 = 未审 + 账项调整（G8 无 AJE/RJE 分列）
 *
 * @formula 未审数 + 账项调整
 * @name 审定数
 * @category 计算
 * @sheet G8-1
 * @id g8-1.adjusted-amount
 * @order 10
 * @source 各行审定（G8 无 AJE/RJE 分列）（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, adjustment: number): number {
  return parseNum(unadjusted) + parseNum(adjustment)
}

/**
 * G8-2 期末余额 = 期初审定 + 增加 - 减少 + 公允价值变动
 *
 * @formula 期初审定 + 增加 − 减少 + 公允价值变动
 * @name 期末余额
 * @category 计算
 * @sheet G8-2
 * @id g8-2.ending-balance
 * @order 10
 * @source （calcEndingBalance）
 */
export function calcEndingBalance(
  openingAdjusted: number,
  increase: number,
  decrease: number,
  fvChange: number,
): number {
  return (
    parseNum(openingAdjusted)
    + parseNum(increase)
    - parseNum(decrease)
    + parseNum(fvChange)
  )
}

/**
 * G8-2 OCI 期末累计 = 期初累计 + 本期 OCI − 转入留存收益
 *（处置等情形下 OCI 可转入留存收益，CAS22）
 *
 * @formula 期初累计 + 本期 OCI − 转入留存收益
 * @name OCI 期末累计
 * @category 计算
 * @sheet G8-2
 * @id g8-2.oci-cumulative-ending
 * @order 20
 * @source 企业会计准则第 22 号：处置时其他综合收益可转留存收益（calcOciCumulativeEnding）
 */
export function calcOciCumulativeEnding(
  openingCumulative: number,
  currentChange: number,
  toRetainedEarnings: number,
): number {
  return (
    parseNum(openingCumulative)
    + parseNum(currentChange)
    - parseNum(toRetainedEarnings)
  )
}

/**
 * G8-4 公允价值 = 数量 × 单价（保留 2 位小数）
 *
 * @formula 数量 × 单价（保留 2 位）
 * @name 公允价值
 * @category 计算
 * @sheet G8-4
 * @id g8-4.fair-value-amount
 * @order 10
 * @source （calcFairValueAmount）
 */
export function calcFairValueAmount(qty: number, unitPrice: number): number {
  return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100
}

/**
 * G8-4 公允价值差异 = 审定 - 未审
 *
 * @formula 审定公允价值 − 未审公允价值
 * @name 公允价值差异
 * @category logic_check
 * @sheet G8-4
 * @id g8-4.fair-value-diff
 * @order 20
 * @source （calcFairValueDiff）
 */
export function calcFairValueDiff(audited: number, unadjusted: number): number {
  return Math.round((parseNum(audited) - parseNum(unadjusted)) * 100) / 100
}

/**
 * 数量变动对公允价值差异的影响 = (审定数量 − 未审数量) × 未审单价
 *
 * @formula (审定数量 − 未审数量) × 未审单价
 * @name 数量变动影响
 * @category 计算
 * @sheet G8-4
 * @id g8-4.fair-value-qty-impact
 * @order 30
 * @source 差异归因·数量（calcFairValueQtyImpact）
 */
export function calcFairValueQtyImpact(
  auditedQty: number,
  unadjQty: number,
  unadjPrice: number,
): number {
  return Math.round(
    (parseNum(auditedQty) - parseNum(unadjQty)) * parseNum(unadjPrice) * 100,
  ) / 100
}

/**
 * 价格变动对公允价值差异的影响 = 审定数量 × (审定单价 − 未审单价)
 *
 * @formula 审定数量 × (审定单价 − 未审单价)
 * @name 价格变动影响
 * @category 计算
 * @sheet G8-4
 * @id g8-4.fair-value-price-impact
 * @order 40
 * @source 差异归因·价格（calcFairValuePriceImpact）
 */
export function calcFairValuePriceImpact(
  auditedQty: number,
  auditedPrice: number,
  unadjPrice: number,
): number {
  return Math.round(
    parseNum(auditedQty) * (parseNum(auditedPrice) - parseNum(unadjPrice)) * 100,
  ) / 100
}

/**
 * 变动额 = 期末审定 - 期初审定
 *
 * @formula 期末审定 − 期初审定；÷ |期初审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G8-1
 * @id g8-1.change-amount
 * @order 30
 * @source 期初为 0 时变动不计算；变动率超阈值须填原因（calcChangeAmount、calcChangeRate）
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return parseNum(currentAudited) - parseNum(priorAudited)
}

/** 变动率；上期为 0 时 null */
export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G8-3
 * @id g8-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

/**
 * @formula Σ 各公允价值行
 * @name 合计
 * @category 计算
 * @sheet G8-1
 * @id g8-1.subtotal
 * @order 20
 * @source 分组小计（calcSubtotal）
 * @owner useG8Adjudication
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}
