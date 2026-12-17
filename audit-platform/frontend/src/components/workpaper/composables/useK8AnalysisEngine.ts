/**
 * K8 销售费用 — 实质性分析引擎（纯函数，无副作用）
 * 科目：6601销售费用（损益类/借方科目）
 *
 * 职责：
 * - 同比变动率计算 calcYoYChange
 * - 占营业收入比计算 calcRatioToRevenue
 * - 异常波动判断 isAbnormalFluctuation
 * - 结构比计算 calcStructureRatio
 *
 * 所有函数为纯函数，便于PBT验证。
 * 除零场景返回null（前端显示为"—"）。
 *
 * Spec: .kiro/specs/k8-selling-expenses/
 * Validates: Requirements 4.2-4.4, 9.3-9.5
 */

import { parseNum } from './useK8FormulaEngine'

/**
 * 同比变动率 = (本期 - 上期) / |上期|
 * 当上期为0时无法计算，返回null（前端显示"—"）
 * 结果为小数形式（非百分比），例如0.5表示50%
 *
 * Validates: Requirements 4.2, 9.3
 *
 * @formula (审定 − 上期发生额) ÷ |上期|
 * @name 同比变动率
 * @category 计算
 * @sheet K8-2
 * @id k8-2.yo-y-change
 * @order 30
 * @source 明细同比分析（calcYoYChange）
 *
 * @formula (本期 − 上期) ÷ |上期|
 * @name 同比变动率
 * @category 计算
 * @sheet K8-4
 * @id k8-4.yo-y-change
 * @order 20
 * @source 上期为 0 返空（calcYoYChange）
 */
export function calcYoYChange(current: number, prior: number): number | null {
  const cur = parseNum(current)
  const pri = parseNum(prior)
  if (pri === 0) return null
  return (cur - pri) / Math.abs(pri)
}

/**
 * 占营业收入比 = 费用 / 营业收入
 * 当营业收入为0时无法计算，返回null（前端显示"—"）
 * 结果为小数形式（非百分比），例如0.1表示10%
 *
 * Validates: Requirements 4.3, 9.4
 *
 * @formula 审定数 ÷ 营业收入
 * @name 占营业收入比
 * @category 计算
 * @sheet K8-2
 * @id k8-2.ratio-to-revenue
 * @order 40
 * @source 收入为 0 返空（calcRatioToRevenue）
 *
 * @formula 本期金额 ÷ 本期营业收入
 * @name 占营业收入比
 * @category 计算
 * @sheet K8-4
 * @id k8-4.ratio-to-revenue
 * @order 30
 * @source 占收入比（calcRatioToRevenue）
 *
 * @formula 上期金额 ÷ 上期营业收入(缺省回退本期收入)
 * @name 上期占营业收入比
 * @category 计算
 * @sheet K8-4
 * @id k8-4.ratio-to-revenue-2
 * @order 40
 * @source 占比偏离分母（calcRatioToRevenue）
 * @owner useK8Analysis
 */
export function calcRatioToRevenue(expense: number, revenue: number): number | null {
  const exp = parseNum(expense)
  const rev = parseNum(revenue)
  if (rev === 0) return null
  return exp / rev
}

/**
 * 异常波动判断：|变动率| > 阈值
 * 用于实质性分析K8-4自动标记异常项目
 * threshold应为正数（例如0.3表示30%阈值）
 *
 * Validates: Requirements 4.4, 9.5
 *
 * @formula |同比变动率| > 阈值(默认0.3)
 * @name 异常波动判断
 * @category logic_check
 * @sheet K8-4
 * @id k8-4.is-abnormal-fluctuation
 * @order 70
 * @source 自动标记异常项（isAbnormalFluctuation）
 */
export function isAbnormalFluctuation(changeRate: number, threshold: number): boolean {
  const rate = parseNum(changeRate)
  const th = parseNum(threshold)
  return Math.abs(rate) > th
}

/**
 * 结构比 = 项目金额 / 合计金额
 * 用于实质性分析K8-4各费用项目占费用总额的比例
 * 当合计为0时返回0（无法计算结构比）
 * 结果为小数形式（非百分比）
 *
 * @formula 本项目金额 ÷ 费用合计
 * @name 结构比
 * @category 计算
 * @sheet K8-4
 * @id k8-4.structure-ratio
 * @order 60
 * @source 占费用总额比（calcStructureRatio）
 */
export function calcStructureRatio(item: number, total: number): number {
  const itemVal = parseNum(item)
  const totalVal = parseNum(total)
  if (totalVal === 0) return 0
  return itemVal / totalVal
}
