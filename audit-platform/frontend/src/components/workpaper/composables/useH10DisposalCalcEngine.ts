/**
 * H10 资产处置损益 — 处置计算引擎（纯函数）
 * Spec: .kiro/specs/h10-asset-disposal-income/
 */
import { parseNum } from './useH10FormulaEngine'

/**
 * 处置净损益 = 处置收入 − 净值 − 处置费用 − 税费
 *
 * @formula 处置收入 − 净账面价值 − 处置费用 − 相关税费
 * @name 处置净损益
 * @category 计算
 * @sheet H10-2
 * @id h10-2.disposal-gain-loss
 * @order 20
 * @source 单项资产处置损益（calcDisposalGainLoss）
 */
export function calcDisposalGainLoss(
  income: number,
  netValue: number,
  expenses: number,
  tax: number,
): number {
  return parseNum(income) - parseNum(netValue) - parseNum(expenses) - parseNum(tax)
}

/**
 * 净账面值 = 原值 − 累计折旧 − 减值准备
 *
 * @formula 原值 − 累计折旧 − 减值准备
 * @name 净账面价值
 * @category 计算
 * @sheet H10-2
 * @id h10-2.net-book-value
 * @order 10
 * @source 处置资产净账面价值（calcNetBookValue）
 */
export function calcNetBookValue(cost: number, accDep: number, impairment = 0): number {
  return parseNum(cost) - parseNum(accDep) - parseNum(impairment)
}

/**
 * 处置损益率 = 损益 / 原值 × 100；原值为 0 或非有限数时 null
 *
 * @formula 处置损益 ÷ 原值 × 100，原值为0或非有限数时不计算
 * @name 处置损益率
 * @category 计算
 * @sheet H10-2
 * @id h10-2.gain-loss-rate
 * @order 30
 * @source 处置损益率（calcGainLossRate）
 */
export function calcGainLossRate(gainLoss: number, cost: number): number | null {
  const gl = parseNum(gainLoss)
  const c = parseNum(cost)
  if (c === 0 || !Number.isFinite(gl) || !Number.isFinite(c)) return null
  return (gl / c) * 100
}
