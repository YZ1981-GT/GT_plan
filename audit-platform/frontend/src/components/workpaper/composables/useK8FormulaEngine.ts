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
 * K8 损益类费用发生额（6601 销售费用，**借方科目**）。
 *
 * 费用类发生额 = 借方发生额 - 贷方发生额（红冲）。借方=费用增加，贷方=费用冲回/红冲。
 * 取**发生额**不是期末余额 —— 损益类期末已结转，余额恒 0。
 *
 * 🔴 参数顺序即方向契约：本科目是借方科目，故 `debitOcc` 在前。改瘦
 * （e4be3f12）把签名擦成 `(a: number, b: number)`，方向契约随之消失，调用点传
 * 反了没有任何判据会拦 —— 这里按 c197b64e 的原文档恢复参数名与方向说明。实现
 * 仍委托共享桥接（后端 build_occurrence_prefill 已把对侧置 0，减法即非零侧）。
 *
 * @formula 本期借方发生 − 本期贷方发生(红冲)
 * @name 未审数(净发生额)
 * @category 计算
 * @sheet K8-1
 * @id k8-1.income-statement-occurrence
 * @order 20
 * @source 损益类 6601 借方取发生额（calcIncomeStatementOccurrence）
 */
export function calcIncomeStatementOccurrence(debitOcc: number, creditOcc: number): number {
  return legacyCalcIncomeStatementOccurrence(debitOcc, creditOcc)
}

/**
 * 合计行 = SUM(数组元素)，过滤NaN/null/undefined
 * 空数组返回0
 * Validates: Requirements 9.6
 *
 * @formula Σ 各费用项目(未审借/贷、AJE、RJE、审定、上期)
 * @name 合计行
 * @category 计算
 * @sheet K8-1
 * @id k8-1.subtotal
 * @order 60
 * @source 审定表合计（calcSubtotal）
 * @owner useK8Adjudication
 *
 * @formula Σ(1~12月发生额)
 * @name 本期未审合计
 * @category 计算
 * @sheet K8-2
 * @id k8-2.subtotal
 * @order 10
 * @source 月度构成合计（calcSubtotal / months）
 * @owner useK8Detail
 */
export function calcSubtotal(arr: number[]): number {
  if (!Array.isArray(arr) || arr.length === 0) return 0
  return arr.reduce((sum, v) => sum + parseNum(v), 0)
}

/**
 * 同比变动额 = 本期 - 上期
 * 用于审定表K8-1同比变动列
 *
 * @formula 本期审定数 − 上期审定数
 * @name 同比变动额
 * @category 计算
 * @sheet K8-1
 * @id k8-1.yo-y-change-amount
 * @order 40
 * @source 审定表同比变动列（calcYoYChangeAmount）
 */
export function calcYoYChangeAmount(current: number, prior: number): number {
  return parseNum(current) - parseNum(prior)
}
