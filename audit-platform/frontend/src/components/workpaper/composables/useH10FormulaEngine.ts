/**
 * H10 资产处置损益 — 公式引擎（纯函数，损益类）
 * Spec: .kiro/specs/h10-asset-disposal-income/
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
 * 审定数 = 未审 + AJE + RJE
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H10-1
 * @id h10-1.audited-amount
 * @order 10
 * @source 损益类各处置分项本期/上期审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)
}

/**
 * 损益类净发生额 = 贷方发生 − 借方发生（6115 贷方科目）
 *
 * @formula 贷方发生额 − 借方发生额（6115 贷方科目）
 * @name 损益类净发生额
 * @category 计算
 * @sheet H10-1
 * @id h10-1.income-statement-net
 * @order 20
 * @source 资产处置收益发生额净额（calcIncomeStatementNet）
 */
export function calcIncomeStatementNet(creditOccurrence: number, debitOccurrence: number): number {
  return parseNum(creditOccurrence) - parseNum(debitOccurrence)
}

/**
 * 变动额 = 本期审定 − 上期审定
 *
 * @formula 本期审定数 − 上期审定数
 * @name 变动额
 * @category 计算
 * @sheet H10-1
 * @id h10-1.change-amount
 * @order 30
 * @source 本期审定较上期变动额（calcChangeAmount）
 *
 * @formula 本期金额 − 上期金额；(本期 − 上期) ÷ |上期金额|
 * @name 变动额/变动率
 * @category 计算
 * @sheet 附注上市、附注国企
 * @id note.change-amount
 * @order 30
 * @source 披露表变动分析（calcChangeAmount/calcChangeRate）
 * @owner useH10Disclosure
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return currentAudited - priorAudited
}

/**
 * 变动率；上期为 0 时 null
 *
 * @formula (本期审定数 − 上期审定数) ÷ |上期审定数|，上期为0时不计算；|变动率|>20%高亮并要求填写原因分析
 * @name 变动率
 * @category 计算
 * @sheet H10-1
 * @id h10-1.change-rate
 * @order 40
 * @source 变动率及阈值判断（=0.2）（calcChangeRate、isChangeRateExceeding、H10_CHANGE_RATE_THRESHOLD）
 */
export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * @formula Σ借方调整金额 = Σ贷方调整金额（差异<0.01）
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet H10-3
 * @id h10-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

/**
 * @formula 各处置分项本期审定数之和（合计行）
 * @name 审定合计
 * @category 计算
 * @sheet H10-1
 * @id h10-1.subtotal
 * @order 50
 * @source 审定表合计聚合（calcSubtotal/totalRow）
 *
 * @formula 各披露分项本期/上期金额之和（合计始终按全量行）
 * @name 披露合计
 * @category 计算
 * @sheet 附注上市
 * @id note.subtotal
 * @order 40
 * @source 披露表合计行（calcSubtotal/displayRows）
 * @owner useH10Disclosure
 *
 * @formula 各披露分项本期/上期/非经常性损益金额之和
 * @name 披露合计
 * @category 计算
 * @sheet 附注国企
 * @id note.subtotal-2
 * @order 60
 * @source 披露表合计行（calcSubtotal/displayRows）
 * @owner useH10Disclosure
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}

export function calcVariance(computed: number, actual: number): number {
  return computed - actual
}
