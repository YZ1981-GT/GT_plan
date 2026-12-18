/**
 * 长期应收款 — 公式引擎（借方科目）
 *
 * 幽灵引擎：全前端零 import（formulaEngineInventory 只在注释里举例），页面真实计算在
 * ``@/composables/useG5FormulaEngine``（calcAdjustedAmount / calcChangeRate 等）与
 * useG5BalanceDetail / useG5BadDebtDetail / useG5Adjustment / useG5InstallmentSales。
 * 2026-12-17 g-cycle 波次 1 核实后删除其中的 calcAuditedAmount / calcEndBalance / calcChangeAmount
 * 三个幽灵公式标签（g5-1.audited-amount / g5-2.end-balance / g5-1.change-amount 已迁真实实现方）。
 */
export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + v, 0)
}
export function isChangeRateExceeding(rate: number | '' | 'N/A', threshold: number): boolean {
  if (rate === '' || rate === 'N/A') return false
  return Math.abs(rate) > threshold
}
