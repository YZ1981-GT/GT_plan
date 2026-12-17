/**
 * G14 信用减值损失 — 公式引擎（纯函数）
 * Spec: .kiro/specs/g14-credit-impairment-loss/
 *
 * 对齐致同 xlsx「明细表G14-2」：
 * - 计入损益 K = 本期计提 G − 本期转回 H（转回按正数录入）
 * - 期末余额 J = 期初 F + 计提 G − 转回 H − 转销 I + 其他变动
 * - 核对：审定数 D = 计入损益 K（按分相等）
 *
 * 「转回按正数录入」是填报口径；录入的值按原样参与计算（与模板同），不在载入时改号。
 */
import { amountsEqualToCent } from './templateAmountEquals'

export function parseNum(v: unknown): number {
  if (v === null || v === undefined || v === '') return 0
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : 0
}

/**
 * 审定数 = 未审 + 调整
 *
 * @formula 上期未审 + 上期账项调整（独立录入）
 * @name 上期审定数
 * @category 计算
 * @sheet G14-1
 * @id g14-1.adjusted-amount
 * @order 20
 * @source 独立录入（calcAdjustedAmount、priorStore）
 */
export function calcAdjustedAmount(unadjusted: number, adjustment: number): number {
  return unadjusted + adjustment
}

/**
 * 净信用减值损失（计入损益）= 本期计提 − 本期转回（转回按正数录入）
 *
 * @formula 本期计提 − 本期转回（转回按正数录入）
 * @name 计入损益(K列)
 * @category 计算
 * @sheet G14-2
 * @id g14-2.net-impairment-loss
 * @order 10
 * @source =（calcNetImpairmentLoss、currentAudited）
 */
export function calcNetImpairmentLoss(provision: number, reversal: number): number {
  return provision - reversal
}

/**
 * 计入损益（与 xlsx K 列一致）
 * @deprecated 请优先使用 calcNetImpairmentLoss；保留别名兼容旧调用
 */
export function calcProfitLossFromSheet(provision: number, reversalPositive: number): number {
  return calcNetImpairmentLoss(provision, reversalPositive)
}

/**
 * 坏账/减值准备滚动：期末 = 期初 + 计提 − 转回 − 转销 + 其他变动
 * 与致同 xlsx、D1/G5 等源科目准备变动表同口径（转回为正数减少额）
 *
 * @formula 期初 + 计提 − 转回 − 转销（模板 J=F+G−H−I）
 * @name 减值准备期末(J列)
 * @category 计算
 * @sheet G14-2
 * @id g14-2.provision-roll-forward
 * @order 20
 * @source 其他变动传 0（calcProvisionRollForward）
 */
export function calcProvisionRollForward(
  opening: number,
  provision: number,
  reversal: number,
  writeoff: number,
  otherMovement = 0,
): number {
  return opening + provision - reversal - writeoff + otherMovement
}

/**
 * 变动额 = 本期审定 - 上期审定
 *
 * @formula 本期审定 − 上期审定；÷ |上期审定|
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G14-1
 * @id g14-1.change-amount
 * @order 30
 * @source |变动率|>30% 或变动额超阈值或上期0本期非0 → 原因必填（calcChangeAmount/calcChangeRate）
 */
export function calcChangeAmount(currentAudited: number, priorAudited: number): number {
  return currentAudited - priorAudited
}

/** 变动率 = (本期 - 上期) / |上期|；上期为 0 时 null */
export function calcChangeRate(priorAudited: number, currentAudited: number): number | null {
  if (priorAudited === 0) return null
  return (currentAudited - priorAudited) / Math.abs(priorAudited)
}

export function isChangeRateExceeding(rate: number | null, threshold: number): boolean {
  if (rate === null) return false
  return Math.abs(rate) > threshold
}

/**
 * 借贷平衡
 *
 * @formula |Σ借方 − Σ贷方| < 0.01
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet G14-3
 * @id g14-3.is-debit-credit-balanced
 * @order 10
 * @source 调整分录借贷平衡（isDebitCreditBalanced）
 */
export function isDebitCreditBalanced(debits: number[], credits: number[]): boolean {
  const d = debits.reduce((s, v) => s + parseNum(v), 0)
  const c = credits.reduce((s, v) => s + parseNum(v), 0)
  return Math.abs(d - c) < 0.01
}

export function calcVariance(computed: number, actual: number): number {
  return computed - actual
}

export function isRollForwardBalanced(
  opening: number,
  provision: number,
  reversal: number,
  writeoff: number,
  closingActual: number,
  otherMovement = 0,
  tolerance = 0.01,
): boolean {
  return Math.abs(
    calcProvisionRollForward(opening, provision, reversal, writeoff, otherMovement) - closingActual,
  ) <= tolerance
}

/**
 * 审定数 ↔ 计入损益核对（模板 L = `D=K`）：按分相等。
 * 原为 `|差| ≤ 0.01`，差一分时会因浮点尾差判成一致，与模板相反。
 *
 * @formula 审定数 D = 计入损益 K（容差 0.01）
 * @name 审定 ↔ 计入损益核对
 * @category logic_check
 * @sheet G14-2
 * @id g14-2.is-reconciled
 * @order 40
 * @source （isReconciled）
 */
export function isReconciled(audited: number, profitLoss: number): boolean {
  return amountsEqualToCent(audited, profitLoss)
}

/**
 * @formula Σ 各减值来源行
 * @name 合计
 * @category 计算
 * @sheet G14-1
 * @id g14-1.subtotal
 * @order 40
 * @source （calcSubtotal）
 * @owner useG14Adjudication
 */
export function calcSubtotal(values: number[]): number {
  return values.reduce((s, v) => s + parseNum(v), 0)
}
