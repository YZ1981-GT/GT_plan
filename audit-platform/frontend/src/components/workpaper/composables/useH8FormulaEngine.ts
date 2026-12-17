/**
 * H8 使用权资产 — 公式引擎（纯函数，无副作用）
 * 科目：1901使用权资产（借方/资产类）+ 累计折旧（贷方/备抵类）
 * Spec: .kiro/specs/h8-right-of-use-assets/
 */

// ─── 辅助：安全转数字（NaN/undefined/null → 0） ───────────────────────────────
function safeNum(v: unknown): number {
  if (v === null || v === undefined) return 0
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

/**
 * 审定数 = 未审数 + AJE调整 + RJE重分类
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H8-1
 * @id h8-1.audited-amount
 * @order 10
 * @source 期初/期末审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return safeNum(unadj) + safeNum(aje) + safeNum(rje)
}

/**
 * 资产类期末余额（借方科目1901使用权资产）：期末 = 期初 + 借方发生 - 贷方发生
 *
 * @formula 原值期初 + 借方发生额 − 贷方发生额（借方资产类1901）
 * @name 使用权资产原值期末余额
 * @category 计算
 * @sheet H8-1
 * @id h8-1.asset-end-balance
 * @order 20
 * @source 原值行期末（calcAssetEndBalance）
 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return safeNum(begin) + safeNum(debit) - safeNum(credit)
}

/**
 * 备抵类期末余额（累计折旧，贷方/备抵类）：期末 = 期初 + 贷方发生 - 借方发生
 *
 * @formula 折旧期初 + 贷方发生额 − 借方发生额（贷方备抵类1902）
 * @name 累计折旧期末余额
 * @category 计算
 * @sheet H8-1
 * @id h8-1.contra-end-balance
 * @order 30
 * @source 累计折旧行期末（calcContraEndBalance）
 *
 * @formula 折旧期初 + (本期计提+其他增) − (转租融资+转让待售+其他减)（备抵）
 * @name 累计折旧期末
 * @category 计算
 * @sheet H8-2
 * @id h8-2.contra-end-balance
 * @order 40
 * @source 累计折旧期末（calcContraEndBalance）
 *
 * @formula 减值期初 + 计提 − 处置转出（备抵，CAS8不得转回）
 * @name 减值准备期末
 * @category 计算
 * @sheet H8-2
 * @id h8-2.contra-end-balance-2
 * @order 50
 * @source 减值期末（calcContraEndBalance）
 */
export function calcContraEndBalance(begin: number, debit: number, credit: number): number {
  return safeNum(begin) + safeNum(credit) - safeNum(debit)
}

/**
 * 净值 = 原值(使用权资产) - 累计折旧 - 减值准备
 *
 * @formula 使用权资产原值 − 累计折旧 − 减值准备
 * @name 净额
 * @category 计算
 * @sheet H8-1
 * @id h8-1.net-value
 * @order 40
 * @source 四、净额行（calcNetValue / netAudited）
 *
 * @formula 原值 − 累计折旧 − 减值准备
 * @name 期末净值
 * @category 计算
 * @sheet H8-2
 * @id h8-2.net-value
 * @order 60
 * @source 净值列（calcNetValue）
 */
export function calcNetValue(cost: number, accumulatedDepreciation: number, impairment: number): number {
  return safeNum(cost) - safeNum(accumulatedDepreciation) - safeNum(impairment)
}

/**
 * H8-10 减值测算用账面价值② = 原值 − 累计折旧（不含减值准备）
 * 勿与审定净值混淆（净值已扣减值）。
 *
 * @formula 使用权资产原值 − 累计折旧(不含减值准备)
 * @name 减值测算账面价值②
 * @category 计算
 * @sheet H8-10
 * @id h8-10.impairment-book-value
 * @order 10
 * @source 账面价值②（calcImpairmentBookValue）
 */
export function calcImpairmentBookValue(cost: number, accumulatedDepreciation: number): number {
  return safeNum(cost) - safeNum(accumulatedDepreciation)
}

/**
 * 有迹象时⑤ = max(③,④)；无减值迹象时返回 0（CAS8：先迹象、后测试）。
 * 注意：与 h8RecoverableModel.calcRecoverableAmount（无闸门）区分。
 *
 * @formula 有减值迹象时 max(公允价值减处置费用③, 预计未来现金流量现值④)；无迹象为0（CAS8）
 * @name 可收回金额⑤
 * @category 计算
 * @sheet H8-10
 * @id h8-10.impairment-recoverable-amount
 * @order 20
 * @source 可收回金额⑤（calcImpairmentRecoverableAmount）
 */
export function calcImpairmentRecoverableAmount(
  fairValueLessDisposal: number,
  dcfPresentValue: number,
  hasIndication: boolean,
): number {
  if (!hasIndication) return 0
  return Math.max(safeNum(fairValueLessDisposal), safeNum(dcfPresentValue))
}

/**
 * 期末应计提减值⑥ = max(② − ⑤, 0)；无迹象时为 0。
 * （源模板表头曾误写⑥=⑤−②，已纠正）
 *
 * @formula max(账面价值② − 可收回金额⑤, 0)；无迹象为0
 * @name 期末应计提减值⑥
 * @category 计算
 * @sheet H8-10
 * @id h8-10.required-impairment
 * @order 30
 * @source 应计提减值⑥（calcRequiredImpairment）
 */
export function calcRequiredImpairment(
  bookValue: number,
  recoverableAmount: number,
  hasIndication = true,
): number {
  if (!hasIndication) return 0
  return Math.max(safeNum(bookValue) - safeNum(recoverableAmount), 0)
}

/**
 * 本期应补提⑧ = max(⑥ − ⑦, 0)
 * CAS8：减值一经确认不得转回，故结果不为负。
 *
 * @formula max(应计提⑥ − 已计提⑦, 0)（CAS8减值一经确认不得转回）
 * @name 本期应补提减值⑧
 * @category 计算
 * @sheet H8-10
 * @id h8-10.impairment-supplement
 * @order 40
 * @source 本期补提⑧（calcImpairmentSupplement）
 */
export function calcImpairmentSupplement(required: number, alreadyProvided: number): number {
  return Math.max(safeNum(required) - safeNum(alreadyProvided), 0)
}

/**
 * 多提待查⑨ = max(⑦ − ⑥, 0)
 * 仅提示调查（处置结转遗漏等），禁止做转回分录。
 *
 * @formula max(已计提⑦ − 应计提⑥, 0)（仅提示调查，不得转回）
 * @name 多提待查⑨
 * @category 计算
 * @sheet H8-10
 * @id h8-10.impairment-over-provision
 * @order 50
 * @source 多提待查⑨（calcImpairmentOverProvision）
 */
export function calcImpairmentOverProvision(required: number, alreadyProvided: number): number {
  return Math.max(safeNum(alreadyProvided) - safeNum(required), 0)
}

/**
 * 合计行 = 数组求和；空数组返回0
 *
 * @formula 各资产分类金额求和
 * @name 合计
 * @category 计算
 * @sheet H8-1
 * @id h8-1.subtotal
 * @order 70
 * @source 原值/折旧/减值合计行（calcSubtotal / _sumBlock）
 *
 * @formula 各明细行金额求和
 * @name 明细合计
 * @category 计算
 * @sheet H8-2
 * @id h8-2.subtotal
 * @order 70
 * @source 合计行（calcSubtotal / subtotalRow）
 */
export function calcSubtotal(arr: number[]): number {
  if (!Array.isArray(arr) || arr.length === 0) return 0
  return arr.reduce((sum, v) => sum + safeNum(v), 0)
}

/**
 * 审定变动率(%)：对齐致同 Excel
 * - 期初审定=0 且变动=0 → 0
 * - 期初审定=0 且变动≠0 → ±100
 * - 否则 变动额 / |期初审定| × 100
 *
 * @formula 变动额 ÷ |期初审定数| × 100%（≥30%须说明）
 * @name 变动率
 * @category 计算
 * @sheet H8-1
 * @id h8-1.change-rate
 * @order 60
 * @source 变动率列（calcChangeRate）
 */
export function calcChangeRate(change: number, beginAudited: number): number | null {
  const c = safeNum(change)
  const b = safeNum(beginAudited)
  if (b === 0 && c === 0) return 0
  if (b === 0) return c > 0 ? 100 : c < 0 ? -100 : 0
  return (c / Math.abs(b)) * 100
}
