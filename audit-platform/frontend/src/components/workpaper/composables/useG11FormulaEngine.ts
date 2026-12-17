/**
 * G11 投资收益 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g11-investment-income/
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
 * 审定数 = 未审 + 账项调整（损益类）
 *
 * @formula 未审数 + 账项调整
 * @name 审定数
 * @category 计算
 * @sheet G11-1
 * @id g11-1.adjusted-amount
 * @order 10
 * @source 损益类各行审定（calcAdjustedAmount）
 *
 * @formula 本期未审 + 本期账项调整
 * @name 本期审定
 * @category 计算
 * @sheet G11-2
 * @id g11-2.adjusted-amount
 * @order 10
 * @source 各分项审定（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, adjustment: number): number {
  return unadjusted + adjustment
}

/**
 * 变动额 = 本期审定 - 上期审定
 *
 * @formula 本期审定 − 上期审定；÷ |上期审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G11-1
 * @id g11-1.change-amount
 * @order 20
 * @source 期初为 0 时变动不计算；变动率超 20% 高亮（calcChangeAmount、calcChangeRate）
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
 * 平均投资余额 = (期初 + 期末) / 2
 *
 * @formula (期初 + 期末) ÷ 2
 * @name 平均投资余额
 * @category 计算
 * @sheet G11-4
 * @id g11-4.average-balance
 * @order 10
 * @source （calcAverageBalance）
 */
export function calcAverageBalance(opening: number, closing: number): number {
  return (opening + closing) / 2
}

/**
 * 收益率 = 收益 / 平均余额；平均余额为 0 时 null
 *
 * @formula 本期发生额 ÷ 平均投资余额
 * @name 收益率
 * @category 计算
 * @sheet G11-4
 * @id g11-4.return-rate
 * @order 20
 * @source 平均余额为 0 时回报率不计算（calcReturnRate）
 */
export function calcReturnRate(income: number, avgBalance: number): number | null {
  if (avgBalance === 0) return null
  return income / avgBalance
}

/**
 * @formula 本期收益率 − 上期收益率
 * @name 收益率变动
 * @category logic_check
 * @sheet G11-4
 * @id g11-4.return-rate-change
 * @order 30
 * @source |Δ|>5 个百分点 标异常（calcReturnRateChange / isReturnRateChangeExceeding）
 */
export function calcReturnRateChange(current: number | null, prior: number | null): number | null {
  if (current === null || prior === null) return null
  return current - prior
}

export function isReturnRateChangeExceeding(change: number | null, threshold: number): boolean {
  if (change === null) return false
  return Math.abs(change) > threshold
}

/**
 * 借贷平衡
 *
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G11-3
 * @id g11-3.is-debit-credit-balanced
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

export function calcVariance(computed: number, actual: number): number {
  return computed - actual
}
