/**
 * G7 长期股权投资(main组) — 公式引擎（借方/资产类科目 1511）
 *
 * 8个纯函数 + parseNum，无副作用、无Vue响应式依赖，支持 fast-check PBT 验证。
 *
 * 核心公式链：
 * - 借方余额：期初审定 + 借方 - 贷方（资产类科目）
 * - 审定数：未审 + AJE + RJE（G7审定表有AJE/RJE两列独立调整）
 * - 期末投资成本：期初 + 新增投资 - 处置减少
 * - 期末权益法调整：期初 + 权益法增加 - 权益法减少
 * - 账面价值：期末小计 - 期末减值准备
 * - 变动率：(current - prior) / prior，prior=0时null
 * - 借贷平衡：|SUM(debits) - SUM(credits)| < 0.01
 *
 * Spec: .kiro/specs/g7-long-term-equity-main/ Requirements 6.2, 3.3, 5.3, 5.4, 5.5
 */

// ═══ parseNum: 安全数值转换（null/undefined/NaN/空串/'  '/'abc' → 0）═══

/**
 * 安全数值转换：null/undefined/NaN/空字符串/'  '/'abc' → 0; 有效数值→原值
 * @source G7公式引擎通用辅助，所有公式输入前调用
 */
export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  if (typeof v === 'string') {
    const trimmed = v.trim()
    if (trimmed === '') return 0
    const n = Number(trimmed)
    if (!Number.isFinite(n)) return 0
    // 规范 -0 → 0，避免 Object.is(-0, 0) 在断言/序列化中踩坑
    return Object.is(n, -0) ? 0 : n
  }
  const n = Number(v)
  if (!Number.isFinite(n)) return 0
  return Object.is(n, -0) ? 0 : n
}

// ═══ P1: 借方余额 = 期初审定 + 借方 - 贷方 ═══

/**
 * 借方余额公式：期末未审 = 期初审定 + 借方发生额 - 贷方发生额
 * G7为借方/资产类科目(1511长期股权投资)
 * @source G7-1审定表 期末未审列，Requirements 3.3
 */
/**
 * @formula 期初审定 + 借方发生 − 贷方发生
 * @name 期末未审
 * @category 计算
 * @sheet G7-1
 * @id g7-1.debit-balance
 * @order 10
 * @source 借方/资产类科目期末未审（calcDebitBalance）
 */
export function calcDebitBalance(opening: number, debit: number, credit: number): number {
  return opening + debit - credit
}

// ═══ P2: 审定数 = 未审 + AJE + RJE ═══

/**
 * 审定数 = 未审数 + AJE + RJE
 * G7审定表有AJE/RJE两列独立调整（期初审定 & 期末审定均用此公式）
 * @source G7-1审定表 期初审定/期末审定列，Requirements 3.3
 */
/**
 * @formula 未审数 + AJE + RJE
 * @name 审定数
 * @category 计算
 * @sheet G7-1
 * @id g7-1.adjusted-amount
 * @order 20
 * @source 期初/期末审定（AJE/RJE 两列独立调整）（calcAdjustedAmount）
 */
export function calcAdjustedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

// ═══ P3: 期末投资成本 = 期初投资成本 + 新增投资 - 处置减少 ═══

/**
 * 期末投资成本 = 期初投资成本 + 新增投资 - 处置减少
 * G7-2明细表Tab4核心公式，子公司/合营/联营通用
 * @source G7-2明细表 Tab4 期末投资成本列，Requirements 5.3
 */
/**
 * @formula 期初投资成本 + 新增投资 − 处置减少
 * @name 期末投资成本
 * @category 计算
 * @sheet G7-2
 * @id g7-2.ending-cost
 * @order 10
 * @source 子公司/合营/联营通用（calcEndingCost）
 */
export function calcEndingCost(opening: number, increase: number, decrease: number): number {
  return opening + increase - decrease
}

// ═══ P4: 期末权益法调整 = 期初 + 权益法增加 - 权益法减少 ═══

/**
 * 期末权益法调整 = 期初权益法调整 + 权益法增加 - 权益法减少
 * G7-2明细表Tab4权益法科目专用（合营/联营企业使用）
 * @source G7-2明细表 Tab4 期末权益法调整列，Requirements 5.4
 */
/**
 * @formula 期初权益法调整 + 权益法增加 − 权益法减少
 * @name 期末权益法调整
 * @category 计算
 * @sheet G7-2
 * @id g7-2.ending-equity-adj
 * @order 20
 * @source 合营/联营（calcEndingEquityAdj）
 */
export function calcEndingEquityAdj(opening: number, equityIncrease: number, equityDecrease: number): number {
  return opening + equityIncrease - equityDecrease
}

// ═══ P5: 期末账面价值 = 期末小计 - 期末减值准备 ═══

/**
 * 期末账面价值 = 期末小计 - 期末减值准备
 * G7-2明细表Tab4，小计=投资成本+权益法调整
 * @source G7-2明细表 Tab4 期末账面价值列，Requirements 5.5
 */
/**
 * @formula 期末小计(成本+权益法调整) − 期末减值准备
 * @name 期末账面价值
 * @category 计算
 * @sheet G7-2
 * @id g7-2.book-value
 * @order 30
 * @source （calcBookValue）
 */
export function calcBookValue(subtotal: number, impairment: number): number {
  return subtotal - impairment
}

// ═══ P6: 变动率 = (current - prior) / prior ═══

/**
 * 变动率 = (current - prior) / prior
 * prior=0时返回null（避免除零），用于审定表变动率列
 * @source G7-1审定表 变动率列，|变动率|>20%橙色高亮，Requirements 3.5
 */
/**
 * @formula (current − prior) ÷ prior
 * @name 变动率
 * @category 计算
 * @sheet G7-1
 * @id g7-1.change-rate
 * @order 30
 * @source 期初为 0 时变动率不计算；变动率超 20% 橙色高亮（calcChangeRate）
 */
export function calcChangeRate(prior: number, current: number): number | null {
  if (prior === 0) return null
  return (current - prior) / prior
}

// ═══ P7: 借贷平衡校验 — |SUM(debits) - SUM(credits)| < 0.01 ═══

/**
 * 借贷平衡校验：|SUM(debits) - SUM(credits)| < 0.01
 * G7-3调整分录表保存前必须通过此校验
 * @source G7-3调整分录 借贷平衡校验，Requirements 6.1
 */
/**
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G7-3
 * @id g7-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const sumD = debits.reduce((s, v) => s + parseNum(v), 0)
  const sumC = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(sumD - sumC) < 0.01
}
