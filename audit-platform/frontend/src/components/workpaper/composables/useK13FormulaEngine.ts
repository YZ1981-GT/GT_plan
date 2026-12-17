import {
  calcAuditedAmount,
  legacyCalcIncomeStatementOccurrence,
  parseNum,
} from './shared/plAdjudicationModel'

// 🔴 re-export 而不是各自复制实现。改瘦前（commit c197b64e）6 个引擎各自导出
//    `parseNum` / `calcAuditedAmount` / `calcIncomeStatementOccurrence` / `calcSubtotal`
//    四个名字；2026-08-02 的 e4be3f12 收敛到 shared/plAdjudicationModel 时只保留了
//    `calcIncomeStatementOccurrence`，**删掉了前两个**，而本文件保留下来的
//    `calcSubtotal`（K10~K13 还有 `calcYoYChange` / `calcProportion`）自己仍在调
//    `parseNum` —— 既没 import 也没定义。后果：esbuild 依赖预打包报 34 条
//    "No matching export"，vite dev server 起不来；既有 K 单测/PBT 也一并失效。
export { parseNum, calcAuditedAmount }
/**
 * K13 损益类支出发生额（6711 营业外支出，**借方科目**）。
 *
 * 支出类发生额 = 借方发生额 - 贷方发生额（红冲）。借方=支出增加，贷方=支出冲回/红冲。
 * 取**发生额**不是期末余额 —— 损益类期末已结转，余额恒 0。
 *
 * 🔴 参数顺序即方向契约：本科目是借方科目，故 `debitOcc` 在前。改瘦
 * （e4be3f12）把签名擦成 `(a: number, b: number)`，方向契约随之消失，调用点传
 * 反了没有任何判据会拦 —— 这里按 c197b64e 的原文档恢复参数名与方向说明。实现
 * 仍委托共享桥接（后端 build_occurrence_prefill 已把对侧置 0，减法即非零侧）。
 */
export function calcIncomeStatementOccurrence(debitOcc: number, creditOcc: number): number {
  return legacyCalcIncomeStatementOccurrence(debitOcc, creditOcc)
}

/**
 * CP-K13-03: 同比变动率 = (本期 - 上期) / 上期
 * 上期为0时返回null（除零保护，前端显示"—"）
 *
 * @param current 本期发生额
 * @param prior 上期发生额
 * @returns 变动率（小数形式，如0.5表示50%增长）或null
 *
 * Validates: Requirements 6.5
 *
 * @formula (本期审定 − 上期审定) ÷ |上期审定|
 * @name 同比变动率
 * @category 计算
 * @sheet K13-1
 * @id k13-1.yo-y-change
 * @order 40
 * @source 上期为 0 返 null（calcYoYChange）
 *
 * @formula (本期审定 − 上期审定) ÷ 上期审定
 * @name 同比变动率
 * @category 计算
 * @sheet K13-2
 * @id k13-2.yo-y-change
 * @order 60
 * @source （calcYoYChange）
 * @owner useK13Detail
 */
export function calcYoYChange(current: number, prior: number): number | null {
  const p = parseNum(prior)
  if (p === 0) return null
  return (parseNum(current) - p) / p
}

/**
 * CP-K13-04: 占比 = 单项 / 合计
 * 合计为0时返回null（除零保护，前端显示"—"）
 *
 * @param item 单项金额
 * @param total 合计金额
 * @returns 占比（小数形式，如0.25表示25%）或null
 *
 * Validates: Requirements 6.6
 *
 * @formula 本行审定 ÷ 合计审定
 * @name 占比
 * @category 计算
 * @sheet K13-2
 * @id k13-2.proportion
 * @order 30
 * @source 占比（calcProportion）
 */
export function calcProportion(item: number, total: number): number | null {
  const t = parseNum(total)
  if (t === 0) return null
  return parseNum(item) / t
}

/**
 * CP-K13-05: 合计行求和 = SUM(数组元素)，忽略NaN/null/undefined
 * 空数组返回0；非数组返回0
 * 适用：审定表合计行、明细表分类小计
 *
 * Validates: Requirements 6.7
 *
 * @formula Σ(1~12月借方发生)
 * @name 月度合计
 * @category 计算
 * @sheet K13-2
 * @id k13-2.subtotal
 * @order 10
 * @source N 列月度合计（calcSubtotal）
 * @owner useK13Detail
 *
 * @formula Σ 各明细行(金额/月度/AJE/RJE/审定/上期)
 * @name 合计
 * @category 计算
 * @sheet K13-2
 * @id k13-2.subtotal-2
 * @order 70
 * @source subtotal→ K13-2-subtotal（calcSubtotal）
 * @owner useK13Detail
 */
export function calcSubtotal(arr: number[]): number {
  if (!Array.isArray(arr) || arr.length === 0) return 0
  return arr.reduce((sum, v) => sum + parseNum(v), 0)
}
