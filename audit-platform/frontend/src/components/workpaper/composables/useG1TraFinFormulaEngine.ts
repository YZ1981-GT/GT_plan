/**
 * G1 交易性金融资产 — 公式引擎（借方科目 / 公允价值）
 */

export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/**
 * @formula 期初审定 + 借方发生 − 贷方发生
 * @name 期末余额
 * @category 计算
 * @sheet G1-2
 * @id g1-2.debit-balance
 * @order 10
 * @source 借方科目期末余额（calcDebitBalance / calcEndBalance）
 */
export function calcDebitBalance(opening: number, debit: number, credit: number): number {
  return opening + debit - credit
}

export function calcEndBalance(prior: number, debit: number, credit: number): number {
  return calcDebitBalance(prior, debit, credit)
}

export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/**
 * @formula 未审数 + 账项调整(AJE)
 * @name 审定数
 * @category 计算
 * @sheet G1-1
 * @id g1-1.audited-amount
 * @order 10
 * @source 各叶子行审定金额（期初/期末各自）（calcAuditedAmount）
 *
 * @formula 未审数 + AJE + RJE
 * @name 审定数
 * @category 计算
 * @sheet G1-2
 * @id g1-2.audited-amount
 * @order 20
 * @source 明细行审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return calcAdjustedAmount(unadjusted, aje, rje)
}

/**
 * @formula 数量 × 单位公允价值（数量<0 记 0）
 * @name 公允价值
 * @category 计算
 * @sheet G1-6
 * @id g1-6.fair-value
 * @order 10
 * @source 持仓公允价值（calcFairValue）
 */
export function calcFairValue(quantity: number, unitFv: number): number {
  const q = quantity < 0 ? 0 : quantity
  return q * unitFv
}

export function calcUnrealizedGain(fairValue: number, cost: number): number {
  return fairValue - cost
}

/**
 * @formula (处置对价 − 成本) − 交易费用
 * @name 处置净收益
 * @category 计算
 * @sheet G1-5
 * @id g1-5.realized-gain
 * @order 10
 * @source 已实现收益 后扣费（calcRealizedGain、calcNetGain）
 */
export function calcRealizedGain(proceeds: number, cost: number): number {
  return proceeds - cost
}

export function calcNetGain(realizedGain: number, fee: number): number {
  return realizedGain - Math.max(fee, 0)
}

/**
 * @formula 数量 × 活跃市场报价 − 账面价值
 * @name Level1 差异
 * @category logic_check
 * @sheet G1-6
 * @id g1-6.level1-diff
 * @order 30
 * @source 第一层次公允价值与账面核对（calcLevel1Diff）
 */
export function calcLevel1Diff(quantity: number, quote: number, bookValue: number): number {
  return calcFairValue(quantity, quote) - bookValue
}

/**
 * @formula 盘点实存 − 账面数量
 * @name 盘点差异
 * @category logic_check
 * @sheet G1-12
 * @id g1-12.count-diff
 * @order 10
 * @source 监盘数量核对（calcCountDiff）
 */
export function calcCountDiff(counted: number, booked: number): number {
  return counted - booked
}

/**
 * 有价证券盘点倒轧（G1-12）：将盘点日实存倒轧至资产负债表日。
 * 增减指「资产负债表日 → 盘点日」期间变动：
 * 报表日实存 = 盘点日实存 − 增加 + 减少
 *
 * @formula 盘点日实存 − 增加 + 减少
 * @name 资产负债表日实存
 * @category 计算
 * @sheet G1-12
 * @id g1-12.reconciliation
 * @order 20
 * @source 盘点日→报表日倒轧（calcReconciliation）
 */
export function calcReconciliation(countDayBalance: number, increase: number, decrease: number): number {
  return countDayBalance - increase + decrease
}

/**
 * 面值总计 = 单位面值 × 数量（保留 2 位）
 *
 * @formula 单位面值 × 数量（保留 2 位）
 * @name 面值合计
 * @category 计算
 * @sheet G1-6
 * @id g1-6.face-total
 * @order 20
 * @source 债券面值总计（calcFaceTotal）
 */
export function calcFaceTotal(faceValue: number, quantity: number): number {
  return Math.round(parseNum(faceValue) * parseNum(quantity) * 100) / 100
}

/**
 * @formula 期初 + 买入 − 卖出（不为负）
 * @name 期末数量
 * @category 计算
 * @sheet G1-12
 * @id g1-12.closing-quantity
 * @order 30
 * @source 持仓数量结存（calcClosingQuantity）
 */
export function calcClosingQuantity(opening: number, buy: number, sell: number): number {
  const v = opening + buy - sell
  return v < 0 ? 0 : v
}

/**
 * @formula Σ 借方金额 = Σ 贷方金额
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G1-3
 * @id g1-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（容差 0.01）（isDebitCreditBalanced）
 *
 * @formula Σ 借方金额 = Σ 贷方金额
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G1-13
 * @id g1-13.is-debit-credit-balanced
 * @order 10
 * @source 凭证检查借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + v, 0)
  const c = credits.reduce((s, v) => s + v, 0)
  return Math.abs(d - c) < 0.01
}

export function calcFairValueChange(endFv: number, beginFv: number): number {
  return endFv - beginFv
}

/**
 * @formula 期末审定 − 期初审定
 * @name 变动额
 * @category 计算
 * @sheet G1-1
 * @id g1-1.change-amount
 * @order 50
 * @source 本期较期初变动额（calcChangeAmount）
 */
export function calcChangeAmount(current: number, prior: number): number {
  return current - prior
}

/**
 * @formula (期末审定 − 期初审定) ÷ 期初审定
 * @name 变动率
 * @category 计算
 * @sheet G1-1
 * @id g1-1.change-rate
 * @order 60
 * @source 期初=0→''/N/A；|变动率|>阈值高亮+原因必填（calcChangeRate、isChangeRateExceeding）
 */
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

export function calcUnitPrice(amount: number, quantity: number): number | '' {
  if (!quantity) return ''
  return amount / quantity
}

export function calcEndAmount(opening: number, increase: number, decrease: number): number {
  return opening + increase - decrease
}

/**
 * 计息天数 = 截止日 − 起始日（日历日差，与 G2 一致）
 *
 * @formula 截止日 − 起始日（日历日差）
 * @name 计息天数
 * @category 计算
 * @sheet G1-5
 * @id g1-5.accrued-days
 * @order 20
 * @source 持有期利息计息天数（calcAccruedDays）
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
 * 应计利息 = 本金 × 年化利率(%) / 100 × 天数 / 基数
 * 基数默认 365（Actual/365）；可选 360
 *
 * @formula 本金 × 年化利率% ÷ 100 × 天数 ÷ 基数(365/360)
 * @name 应计利息
 * @category 计算
 * @sheet G1-5
 * @id g1-5.interest-by-basis
 * @order 30
 * @source 债券类利息收入按实际天数 / 365 计息，默认实际天数基准（calcInterestByBasis）
 */
export function calcInterestByBasis(
  principal: number,
  ratePct: number,
  days: number,
  basis: 360 | 365 = 365,
): number {
  if (principal < 0 || days < 0 || basis <= 0) return 0
  return (principal * ratePct / 100 * days) / basis
}

/** 取两日中较早/较晚者（非法日期回退另一侧） */
export function minDateStr(a: string, b: string): string {
  if (!a) return b
  if (!b) return a
  return a <= b ? a : b
}

export function maxDateStr(a: string, b: string): string {
  if (!a) return b
  if (!b) return a
  return a >= b ? a : b
}
