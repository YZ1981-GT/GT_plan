/**
 * H2 在建工程 — 公式引擎（纯函数，无副作用）
 * 科目：1604在建工程（借方/资产类）
 * 核心特征：
 * - H2-1 审定（xlsx）：审定 = 未审 + 账项调整（单列；AJE/RJE 在表单层合并）
 * - H2-2 明细可保留 AJE+RJE 分列，合计后写入账项调整
 * - 三角勾稽：期末=期初+增加-减少-转固（在 H2-2 实施）
 * Spec: .kiro/specs/h2-construction-in-progress/（列结构以 h2_conflict_resolution.md 为准）
 */

// ---------- 基础公式 ----------

/**
 * 审定数 = 未审数 + 账项调整
 *
 * H2-1（xlsx）：两参数 `calcAuditedAmount(unadj, adjustment)`
 * H2-2 / 兼容：三参数 `calcAuditedAmount(unadj, aje, rje)`，等价于 adjustment = aje + rje
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H2-1
 * @id h2-1.audited-amount
 * @order 10
 * @source 各行审定金额（calcAuditedAmount）
 * @owner useH2Adjudication
 */
export function calcAuditedAmount(unadj: number, ajeOrAdj: number, rje: number = 0): number {
  return unadj + ajeOrAdj + rje
}

/** 资产类期末余额（借方科目1604）：期末 = 期初 + 借方发生 - 贷方发生 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return begin + debit - credit
}

/**
 * 在建工程期末余额：期末 = 期初 + 增加 - 减少 - 转固
 *
 * @formula 期初 + 本期增加 − 转固 − 其他减少
 * @name 期末未审
 * @category 计算
 * @sheet H2-2
 * @id h2-2.cip-end-balance
 * @order 10
 * @source 在建工程项目期末（calcCipEndBalance）
 */
export function calcCipEndBalance(begin: number, increase: number, decrease: number, transfer: number): number {
  return begin + increase - decrease - transfer
}

/**
 * 三角勾稽校验（含转固扣减）：
 * 差额 = 期末 - (期初 + 增加 - 减少 - 转固)
 * 返回0表示勾稽平衡，非0表示存在差异
 */
export function calcTriangleWithTransfer(
  begin: number,
  increase: number,
  decrease: number,
  transfer: number,
  end: number,
): number {
  return end - (begin + increase - decrease - transfer)
}

/**
 * 合计 = SUM(数组)；空数组返回0
 *
 * @formula Σ 各项目行
 * @name 合计
 * @category 计算
 * @sheet H2-2
 * @id h2-2.subtotal
 * @order 50
 * @source 明细合计（calcSubtotal）
 * @owner useH2Detail
 */
export function calcSubtotal(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0)
}

// ---------- 分析公式 ----------

/**
 * 完工率(%) = 累计投入 / 预算 × 100；预算为0时返回null
 *
 * @formula 累计投入 ÷ 预算总投资 × 100%
 * @name 完工进度
 * @category 计算
 * @sheet H2-2
 * @id h2-2.completion-rate
 * @order 40
 * @source 完工进度（calcCompletionRate）
 */
export function calcCompletionRate(accumulated: number, budget: number): number | null {
  if (budget === 0) return null
  return (accumulated / budget) * 100
}

/**
 * H2-2 明细表 D 列「工程累计投入占预算比例%」= IF(B=0,0,AG/B)：审定期末余额 / 预算。
 *
 * 返回**比值**（模板该格数字格式是 0.00%，存比值、展示成百分数）；预算为 0 时为 0（与模板一致）。
 * 模板原为 =IF(AH=0,0,AH/B)，取成了右边一列「其中：累计资本化金额」，spec
 * oo-writeback-template-parity-closure R1 已修模板，表单与 OnlyOffice 同口径。
 */
export function calcBudgetInputRatio(endAudited: number, budget: number): number {
  return budget === 0 ? 0 : endAudited / budget
}

/** 超预算率(%) = (实际 - 预算) / 预算 × 100；预算为0时返回null */
export function calcOverBudgetRate(actual: number, budget: number): number | null {
  if (budget === 0) return null
  return ((actual - budget) / budget) * 100
}

/** 造价差异率(%) = (实际 - 预算) / 预算 × 100；预算为0时返回null */
export function calcCostDiffRate(actual: number, budget: number): number | null {
  if (budget === 0) return null
  return ((actual - budget) / budget) * 100
}

// ---------- 工期公式 ----------

/**
 * 工期超期天数 = 实际日期 - 计划日期（天数差）
 * 若实际 ≤ 计划则返回0（不存在超期）
 * 日期格式：YYYY-MM-DD 或任何可被 Date.parse 解析的字符串
 *
 * @formula 资产负债表日 − 达到预定可使用状态日
 * @name 延迟转固天数
 * @category 计算
 * @sheet H2-5
 * @id h2-5.overdue-days
 * @order 30
 * @source 延迟转固（阈值 30 天）（calcOverdueDays）
 * @owner useH2TransferCheck
 */
export function calcOverdueDays(actualDate: string, plannedDate: string): number {
  const actual = new Date(actualDate)
  const planned = new Date(plannedDate)
  const diffMs = actual.getTime() - planned.getTime()
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))
  return diffDays >= 0 ? diffDays : 0
}

// ---------- 转固条件判定 ----------

/**
 * CAS4转固五条件全满足判定
 * conditions数组长度应为5（实体建造完成/达到设计要求/试运转合格/竣工决算已办或可确定/已投入使用或可使用）
 * 全部为true时返回true
 *
 * @formula 实体建造完成/主要支出发生/试运行正常等五条件
 * @name 达到预定可使用状态判定
 * @category logic_check
 * @sheet H2-5
 * @id h2-5.transfer-condition
 * @order 20
 * @source CAS4 转固条件（calcTransferCondition）
 * @owner useH2TransferCheck
 */
export function calcTransferCondition(conditions: boolean[]): boolean {
  return conditions.every(c => c === true)
}

// ---------- 借贷平衡 ----------

/**
 * 借贷平衡检查
 * 比较借方合计与贷方合计，使用小epsilon容差处理浮点精度
 * 返回true表示平衡
 */
export function isBalanced(entries: { debit: number; credit: number }[]): boolean {
  const totalDebit = entries.reduce((sum, e) => sum + e.debit, 0)
  const totalCredit = entries.reduce((sum, e) => sum + e.credit, 0)
  const EPSILON = 1e-6
  return Math.abs(totalDebit - totalCredit) < EPSILON
}
