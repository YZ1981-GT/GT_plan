/**
 * G10 交易性金融负债 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g10-trading-financial-liabilities/
 */
export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  if (typeof v === 'number') return Number.isFinite(v) ? v : 0
  const s = String(v).trim()
  if (!s || s === 'NaN') return 0
  const n = Number(s)
  return Number.isFinite(n) ? n : 0
}

/**
 * 贷方余额 = 期初 + 贷方 - 借方
 *
 * @formula 期初未审 + 本期贷方 − 本期借方
 * @name 期末未审(缺失时倒推)
 * @category 计算
 * @sheet G10-1
 * @id g10-1.credit-balance
 * @order 20
 * @source 贷方负债余额（回退）（calcCreditBalance、resolveClosingUnadjusted）
 */
export function calcCreditBalance(opening: number, credit: number, debit: number): number {
  return opening + credit - debit
}

/**
 * 审定数 = 未审 + AJE + RJE
 *
 * @formula 未审数 + AJE + RJE
 * @name 审定数
 * @category 计算
 * @sheet G10-1
 * @id g10-1.adjusted-amount
 * @order 10
 * @source 各行审定（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje = 0): number {
  return unadjusted + aje + rje
}

/**
 * 变动额 = 期末审定 - 期初审定
 *
 * @formula 期末审定 − 期初审定；÷ |期初审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G10-1
 * @id g10-1.change-amount
 * @order 50
 * @source （calcChangeAmount、calcChangeRate）
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return currentAudited - priorAudited
}

/** 变动率 = (本期 - 上期) / |上期|；上期为 0 时 null（比率非百分比） */
export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * L3 调节表期末（负债方向）
 *
 * @formula 期初 + 本期新增 − 本期终止 + 转入 − 转出 + FV变动 + 利息 + 其他
 * @name L3 期末余额
 * @category 计算
 * @sheet G10-6
 * @id g10-6.l3-reconciliation
 * @order 10
 * @source 负债方向调节（calcL3Reconciliation）
 */
export function calcL3Reconciliation(
  opening: number,
  currentNew: number,
  currentTerminated: number,
  transferIn: number,
  transferOut: number,
  fvChange: number,
  interest: number,
  other: number,
): number {
  return (
    parseNum(opening)
    + parseNum(currentNew)
    - parseNum(currentTerminated)
    + parseNum(transferIn)
    - parseNum(transferOut)
    + parseNum(fvChange)
    + parseNum(interest)
    + parseNum(other)
  )
}

/**
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G10-3
 * @id g10-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}

/**
 * (三)账面余额 = (一)初始金额 + (二)累计公允价值变动
 *
 * @formula (一)初始金额 + (二)累计公允价值变动
 * @name (三)账面余额
 * @category 计算
 * @sheet G10-1
 * @id g10-1.book-from-parts
 * @order 30
 * @source （calcBookFromParts）
 */
export function calcBookFromParts(initial: number, fvAccum: number): number {
  return parseNum(initial) + parseNum(fvAccum)
}

/**
 * G10-2 明细：期末余额 = 期初审定 + 本期初始确认 + FV变动 + 利息 − 本期减少
 *
 * @formula 期初审定 + 本期初始确认 + 公允价值变动 + 利息 − 本期减少
 * @name 期末余额
 * @category 计算
 * @sheet G10-2
 * @id g10-2.g10-detail-closing-balance
 * @order 10
 * @source 贷方负债明细期末（ → ）（calcG10DetailClosingBalance、calcCreditBalance）
 */
export function calcG10DetailClosingBalance(
  openingAdjusted: number,
  movementInitial: number,
  movementFvChange: number,
  interestExpense: number,
  currentDecrease: number,
): number {
  return calcCreditBalance(
    openingAdjusted,
    parseNum(movementInitial) + parseNum(movementFvChange) + parseNum(interestExpense),
    currentDecrease,
  )
}
