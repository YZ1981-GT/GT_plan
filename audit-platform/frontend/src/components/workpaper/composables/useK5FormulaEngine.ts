/**
 * K5 预计负债 — 公式引擎（纯函数）
 *
 * 科目：2801预计负债（**贷方/负债类**）
 *
 * ⚠️ 负债类！方向与资产类（期初+借-贷）相反！
 *   负债类期末 = 期初 + 计提(增加) - 转销/冲回(减少)
 *
 * 核心公式：
 * - 审定数 = 未审 + AJE + RJE
 * - 负债类期末 = 期初 + 计提 - 转销
 * - 合计 = Σarr（空数组 → 0）
 *
 * 设计原则：纯函数，无Vue响应式，无副作用，可PBT验证
 * 所有函数对 NaN / undefined 输入视为 0 处理
 *
 * Spec: .kiro/specs/k5-provisions/ Requirements 2.3-2.4, 10.1-10.2, 10.8
 */

// ─── Helpers ────────────────────────────────────────────────────────────────

/** 将 NaN / undefined / null 转为 0 */
function safeNum(v: unknown): number {
  if (v === null || v === undefined) return 0
  const n = Number(v)
  return Number.isNaN(n) ? 0 : n
}

// ─── 公式函数 ───────────────────────────────────────────────────────────────

/**
 * 审定数 = 未审 + AJE + RJE
 *
 * @param unadj 未审数
 * @param aje 审计调整分录
 * @param rje 重分类调整分录
 * @returns 审定数
 *
 * Requirement 10.1
 *
 * @formula 未审 + AJE + RJE
 * @name 审定数
 * @category 计算
 * @sheet K5-1
 * @id k5-1.audited-amount
 * @order 20
 * @source 审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return safeNum(unadj) + safeNum(aje) + safeNum(rje)
}

/**
 * 负债类期末余额 = 期初 + 计提(增加) - 转销/冲回(减少)
 *
 * ⚠️ 负债类！与资产类（期初+借-贷）方向相反！
 * 预计负债2801：计提增加贷方，转销/冲回减少借方
 *
 * @param begin 期初余额
 * @param provision 本期计提（增加/贷方发生额）
 * @param release 本期转销/冲回（减少/借方发生额）
 * @returns 期末余额
 *
 * Requirement 10.2
 *
 * @formula 期初 + 计提 − 转销
 * @name 期末余额
 * @category 计算
 * @sheet K5-1
 * @id k5-1.liability-end-balance
 * @order 30
 * @source 负债类期末，2801 贷方（calcLiabilityEndBalance）
 *
 * @formula 期初 + 计提 − 转销
 * @name 期末余额
 * @category 计算
 * @sheet K5-2
 * @id k5-2.liability-end-balance
 * @order 10
 * @source 负债类期末（calcLiabilityEndBalance）
 * @owner useK5Detail
 *
 * @formula 期初 + 计提 − 使用
 * @name 期末余额
 * @category 计算
 * @sheet K5-4
 * @id k5-4.liability-end-balance
 * @order 30
 * @source 负债类期末（calcLiabilityEndBalance）
 * @owner useK5Warranty
 */
export function calcLiabilityEndBalance(begin: number, provision: number, release: number): number {
  return safeNum(begin) + safeNum(provision) - safeNum(release)
}

/**
 * 合计 = Σarr
 *
 * 空数组返回 0；数组元素中的 NaN/undefined 视为 0
 *
 * @param arr 待求和数组
 * @returns 合计值
 *
 * Requirement 10.8
 *
 * @formula Σ 各类型行
 * @name 合计
 * @category 计算
 * @sheet K5-1
 * @id k5-1.subtotal
 * @order 40
 * @source 8 类型行合计（calcSubtotal / subtotalRow）
 * @owner useK5Adjudication
 *
 * @formula Σ 各行
 * @name 明细合计
 * @category 计算
 * @sheet K5-2
 * @id k5-2.subtotal
 * @order 60
 * @source 明细合计（calcSubtotal / subtotals）
 * @owner useK5Detail
 */
export function calcSubtotal(arr: number[]): number {
  if (!arr || arr.length === 0) return 0
  return arr.reduce((sum, v) => sum + safeNum(v), 0)
}
