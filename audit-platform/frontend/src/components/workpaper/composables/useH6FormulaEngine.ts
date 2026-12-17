/**
 * H6 固定资产清理 — 公式引擎（纯函数，无副作用）
 * 科目：1606固定资产清理（借方/资产类，过渡科目）
 * 特殊：过渡科目期末余额应为0（清理完毕结转H10）
 * Spec: .kiro/specs/h6-asset-disposal-clearing/
 */

/**
 * P1: 审定数 = 未审数 + AJE调整 + RJE重分类
 *
 * @formula 期初/期末审定 = 对应未审数 + 账项调整（AJE）
 * @name 审定数
 * @category 计算
 * @sheet H6-1
 * @id h6-1.audited-amount
 * @order 10
 * @source 审定表各行审定金额/审定表H6-1（calcAuditedAmount、_applyFormulas）
 * @owner useH6Adjudication
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return unadj + aje + rje
}

/** P2: 资产类期末余额（借方科目1606）：期末 = 期初 + 借方发生 - 贷方发生 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return begin + debit - credit
}

/**
 * P5: 净账面价值 = 原值 - 累计折旧 - 减值准备
 * impairment 默认 0，兼容历史两参数调用；与 H1-8 转出净值口径一致。
 *
 * @formula 净值 = 原值 − 累计折旧 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet H6-2
 * @id h6-2.net-book-value
 * @order 10
 * @source 固定资产净值/明细表H6-2（calcNetBookValue）
 */
export function calcNetBookValue(cost: number, accDep: number, impairment = 0): number {
  return cost - accDep - impairment
}

/**
 * P3: 清理净损益 = 处置收入 - 净值 - 清理费用 - 税费
 *
 * @formula 清理净损益 = 处置收入 − 净值 − 清理费用 − 税费（优先取自 H6-2 合计）
 * @name 清理净损益
 * @category 计算
 * @sheet H6-1
 * @id h6-1.disposal-gain-loss
 * @order 50
 * @source 固定资产清理净损益/审定表H6-1（calcDisposalGainLoss、disposalGainLoss）
 *
 * @formula 清理净损益 = 处置收入 − 净值 − 清理费用 − 税费
 * @name 清理净损益
 * @category 计算
 * @sheet H6-2
 * @id h6-2.disposal-gain-loss
 * @order 20
 * @source 逐项清理净损益/明细表H6-2（calcDisposalGainLoss）
 */
export function calcDisposalGainLoss(income: number, netValue: number, expenses: number, tax: number): number {
  return income - netValue - expenses - tax
}

/**
 * 合计 = SUM(数组)；空数组返回0
 *
 * @formula 合计 = Σ各清理项目（期初/期末未审、账项调整、审定）
 * @name 合计
 * @category 计算
 * @sheet H6-1
 * @id h6-1.subtotal
 * @order 40
 * @source 审定表合计行/审定表H6-1（calcSubtotal、_sumRow）
 * @owner useH6Adjudication
 *
 * @formula 合计 = Σ各清理项目（原值/折旧/减值/净值/收入/费用/税费/净损益/余额各列）
 * @name 合计
 * @category 计算
 * @sheet H6-2
 * @id h6-2.subtotal
 * @order 70
 * @source 明细表合计行/明细表H6-2（calcSubtotal、subtotalRow）
 * @owner useH6Detail
 *
 * @formula 合计 = Σ样本各列（原值/净值/费用/收入/净损益/转营业外/转处置收益/期末余额）
 * @name 合计
 * @category 计算
 * @sheet H6-4
 * @id h6-4.subtotal
 * @order 40
 * @source 检查表合计（summary）/检查表H6-4（calcSubtotal）
 * @owner useH6Check
 */
export function calcSubtotal(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0)
}

/**
 * P4: 过渡科目零余额判定：期末余额为0→true（清理完毕）；非0→false（存在未结转）
 *
 * @formula 1606 为过渡科目，期末审定余额应为 0（|余额|<0.01 判清理完毕）
 * @name 过渡科目零余额核对
 * @category logic_check
 * @sheet H6-1
 * @id h6-1.is-transit-balance-zero
 * @order 100
 * @source 过渡科目期末余额判定/审定表H6-1（isTransitBalanceZero、transitCheck、transitAccountStatus）
 */
export function isTransitBalanceZero(endBalance: number): boolean {
  return endBalance === 0
}

/**
 * 对齐 Excel H6-1 变动率：
 * I=IF(AND(D=0,H=0),0,IF(AND(D=0,H>0),1,H/D))，输出为百分比。
 * 期初审定=0 且变动<0 时返回 -100（Excel 原式仅处理 H>0→100%，数字化补对称）。
 *
 * @formula 变动率 = 变动额 ÷ |期初审定|×100%；期初=0且变动=0→0，期初=0且变动≠0→±100%
 * @name 变动率
 * @category 计算
 * @sheet H6-1
 * @id h6-1.h6-change-rate
 * @order 30
 * @source 变动率/审定表H6-1（calcH6ChangeRate）
 */
export function calcH6ChangeRate(change: number, beginAudited: number): number | null {
  if (beginAudited === 0 && change === 0) return 0
  if (beginAudited === 0) return change > 0 ? 100 : change < 0 ? -100 : 0
  return (change / Math.abs(beginAudited)) * 100
}

/**
 * H6-2 未审期末 = 期初 + 本期增加 − 本期减少（对齐 Excel E=B+C−D）
 *
 * @formula 未审期末 = 期初 + 本期增加 − 本期减少
 * @name 未审期末
 * @category 计算
 * @sheet H6-2
 * @id h6-2.h62-end-unadjusted
 * @order 30
 * @source 余额变动未审期末/明细表H6-2（calcH62EndUnadjusted）
 */
export function calcH62EndUnadjusted(begin: number, increase: number, decrease: number): number {
  return begin + increase - decrease
}

/**
 * H6-2 审定期初 = 期初未审 + 期初调整（对齐 Excel I=B+F）
 *
 * @formula 审定期初 = 期初未审 + 期初调整
 * @name 审定期初
 * @category 计算
 * @sheet H6-2
 * @id h6-2.h62-begin-audited
 * @order 40
 * @source 余额变动审定期初/明细表H6-2（calcH62BeginAudited）
 */
export function calcH62BeginAudited(beginUnadj: number, beginAdj: number): number {
  return beginUnadj + beginAdj
}

/**
 * H6-2 期末账项调整 = 期初调整 + 账项增加 − 账项减少（对齐 H6-1!F ← F+G−H）
 *
 * @formula 期末账项调整 = 期初调整 + 账项增加 − 账项减少
 * @name 期末账项调整
 * @category 计算
 * @sheet H6-2
 * @id h6-2.h62-end-adjustment
 * @order 50
 * @source 余额变动期末账项调整/明细表H6-2（calcH62EndAdjustment）
 */
export function calcH62EndAdjustment(beginAdj: number, ajeInc: number, ajeDec: number): number {
  return beginAdj + ajeInc - ajeDec
}

/**
 * H6-2 审定期末 = 审定期初 + 审定增加 − 审定减少（对齐 Excel L=I+J−K）
 *
 * @formula 审定期末 = 审定期初 + 审定增加 − 审定减少（审定增减=未审增减+账项增减）
 * @name 审定期末
 * @category 计算
 * @sheet H6-2
 * @id h6-2.h62-end-audited
 * @order 60
 * @source 余额变动审定期末/明细表H6-2（calcH62EndAudited、applyH62BalanceFormulas）
 * @owner useH6Detail
 */
export function calcH62EndAudited(
  beginAudited: number,
  increaseAudited: number,
  decreaseAudited: number,
): number {
  return beginAudited + increaseAudited - decreaseAudited
}

/** 默认报表截止日：指定年（或当年）12-31 */
export function defaultH6PeriodEnd(year?: number): string {
  if (year == null) return ''
  const y = year
  return `${y}-12-31`
}

/**
 * 转入清理起始时间是否已超过 1 年（对齐致同 H6-2「超1年进展」关注点）
 * @param startDate 转入清理日期 YYYY-MM-DD
 * @param asOfDate  报表截止日，缺省用今天
 *
 * @formula 转入清理起始日至资产负债表日已超过1年 → 关注未结转进展并披露
 * @name 超1年挂账关注
 * @category logic_check
 * @sheet H6-2
 * @id h6-2.is-clearing-over-one-year
 * @order 90
 * @source 超1年挂账判定/明细表H6-2（isClearingOverOneYear、getDetailRowWarnings）
 */
export function isClearingOverOneYear(startDate: string, asOfDate?: string): boolean {
  const s = startDate?.trim()
  if (!s) return false
  const start = new Date(s)
  if (Number.isNaN(start.getTime())) return false
  const asOf = asOfDate?.trim() ? new Date(asOfDate) : new Date()
  if (Number.isNaN(asOf.getTime())) return false
  const threshold = new Date(start)
  threshold.setFullYear(threshold.getFullYear() + 1)
  return asOf >= threshold
}
