/**
 * useD1FormulaEngine — D1 应收票据共享纯函数公式引擎
 *
 * 所有函数为纯函数，无副作用，便于单元测试和 PBT。
 * 供 useD1Adjudication / useD1DetailCategory / useD1DetailCustomer / useD1BadDebt 复用。
 *
 * Spec: .kiro/specs/d1-adjudication-table/
 * Requirements: 1.3, 1.4, 1.5, 1.6, 1.7, 6.4, 10.5
 */
import {
  calcTemplateChangeRate,
  isTemplateChangeRateExceeding,
  type TemplateChangeRate,
} from './templateChangeRate'

// ─── 数值解析 ─────────────────────────────────────────────────────────────────

/**
 * 安全数值解析：null/undefined/空串/NaN/±Infinity → 0
 *
 * 审计底稿中大量字段可能为空或无效值，统一转为数字 0 以确保公式运算不出 NaN。
 * 非有限值也必须归零：`parseFloat('Infinity')` / `parseFloat('1e400')` 都能过 `isNaN`
 * 检查，一旦漏进公式，`Infinity - Infinity` / `Infinity / Infinity` 会让整表变 NaN。
 */
export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : parseFloat(String(val))
  return Number.isFinite(n) ? n : 0
}

// ─── 审定表公式 ──────────────────────────────────────────────────────────────

/**
 * 审定数 = 未审数 + AJE净额 + RJE净额
 *
 * 源模板公式 E8=B8+C8+D8，AJE/RJE 为净额不分借贷。
 * 适用于 D1-1 审定表、D1-2 按类别明细、D1-3 按客户明细的审定金额计算。
 *
 * @formula 期初未审 + 期初 AJE + 期初 RJE
 * @name 期初审定数
 * @category 计算
 * @sheet D1-2
 * @id d1-2.prior-audited
 * @order 10
 * @source 各类别期初审定（calcAuditedAmount）
 * @owner useD1DetailCategory
 *
 * @formula 期末未审 + AJE + RJE
 * @name 期末审定数
 * @category 计算
 * @sheet D1-2
 * @id d1-2.current-audited
 * @order 30
 * @source 各类别期末审定（calcAuditedAmount）
 * @owner useD1DetailCategory
 *
 * @formula 期初未审 + 期初 AJE + 期初 RJE
 * @name 期初审定数
 * @category 计算
 * @sheet D1-3
 * @id d1-3.prior-audited
 * @order 10
 * @source 各客户期初审定（calcAuditedAmount）
 * @owner useD1DetailCustomer
 *
 * @formula 期末未审 + AJE + RJE
 * @name 期末审定数
 * @category 计算
 * @sheet D1-3
 * @id d1-3.current-audited
 * @order 40
 * @source 各客户期末审定（calcAuditedAmount）
 * @owner useD1DetailCustomer
 *
 * @formula 期初未审 + 期初 AJE + 期初 RJE
 * @name 期初审定数
 * @category 计算
 * @sheet D1-4
 * @id d1-4.prior-audited
 * @order 10
 * @source 各行期初审定（calcAuditedAmount）
 * @owner useD1BadDebt
 *
 * @formula 期末未审 + AJE + RJE
 * @name 期末审定数
 * @category 计算
 * @sheet D1-4
 * @id d1-4.current-audited
 * @order 30
 * @source 各行期末审定（calcAuditedAmount）
 * @owner useD1BadDebt
 */
export function calcAuditedAmount(unadjusted: number, aje: number, rje: number): number {
  return unadjusted + aje + rje
}

/**
 * 变动率，与权威模板 D1-1 K 列 `IF(AND(E=0,I=0),"",IF(AND(E=0,I>0),1,J/E))` 同式：
 * - 期初=0 且 审定=0 → ''（不显示）
 * - 期初=0 且 审定>0 → 1（100%新增）
 * - 期初=0 且 审定<0 → 'N/A'（模板除零 #DIV/0!；原先也记 100%）
 * - 其他 → (审定-期初)/期初
 *
 * @formula 期初=0 且 审定=0 → 空；期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'；其他 → 变动额 ÷ 期初审定数
 * @name 变动率
 * @category 计算
 * @sheet D1-1
 * @id d1-1.change-rate
 * @order 70
 * @template K 列
 * @source 模板 D1-1 K 列同式（calcChangeRate）；|变动率| > 30% 红色高亮（isChangeRateExceeding）
 */
export function calcChangeRate(prior: number, audited: number): TemplateChangeRate {
  return calcTemplateChangeRate(prior, audited)
}

// ─── 小计与净值 ──────────────────────────────────────────────────────────────

/**
 * 小计 = SUM(明细行对应列)
 *
 * 审定表中每个区块的小计行公式，不可手动编辑。
 *
 * @formula Σ 区块内各票据种类行（各列分别求和）
 * @name 区块小计
 * @category 计算
 * @sheet D1-1
 * @id d1-1.section-subtotal
 * @order 50
 * @source 原值 / 坏账 / 净值各区块小计（calcSubtotal）
 * @owner useD1Adjudication
 *
 * @formula Σ 各类别行（各列分别求和）
 * @name 合计
 * @category 计算
 * @sheet D1-2
 * @id d1-2.total
 * @order 40
 * @source 合计行（calcSubtotal）
 * @owner useD1DetailCategory
 *
 * @formula Σ 各客户行（筛选时只合计筛出的行）
 * @name 小计
 * @category 计算
 * @sheet D1-3
 * @id d1-3.subtotal
 * @order 50
 * @source 小计行（calcSubtotal）
 * @owner useD1DetailCustomer
 *
 * @formula Σ 按单项计提行 + 按组合计提行（各列分别求和）
 * @name 小计
 * @category 计算
 * @sheet D1-4
 * @id d1-4.subtotal
 * @order 40
 * @source 主表合计（calcSubtotal）
 * @owner useD1BadDebt
 *
 * @formula 质押、背书或贴现（终止 / 未终止确认）、转应收账款各列 Σ
 * @name 附注（上市 / 国企）· ⑥⑦⑧ 合计
 * @category 计算
 * @sheet 附注上市,附注国企
 * @id note.subtotals
 * @order 40
 * @source （calcSubtotal）
 * @owner useD1Disclosure
 */
export function calcSubtotal(rows: number[]): number {
  return rows.reduce((sum, v) => sum + v, 0)
}

/**
 * 净值 = 原值 - 坏账准备
 *
 * D1-1 审定表第三区块"应收票据净值"行公式。
 */
export function calcNetValue(grossValue: number, badDebt: number): number {
  return grossValue - badDebt
}

// ─── 阈值判定 ────────────────────────────────────────────────────────────────

/**
 * 增减比例绝对值是否超阈值
 *
 * 审定表中 |变动率| > 30% 时红色高亮。rate 为 '' / 'N/A' 时视为未超阈值。
 */
export function isChangeRateExceeding(rate: TemplateChangeRate, threshold: number): boolean {
  return isTemplateChangeRateExceeding(rate, threshold)
}

// ─── ECL 坏账准备公式 ────────────────────────────────────────────────────────

/**
 * ECL 预期信用损失率 = 各阶段迁徙率连乘
 *
 * D1-4 坏账准备按组合计提时，各账龄段迁徙率连乘得出预期损失率。
 * 空数组返回 0（无数据无意义）。
 */
export function calcExpectedLossRate(migrationRates: number[]): number {
  if (migrationRates.length === 0) return 0
  return migrationRates.reduce((acc, r) => acc * r, 1)
}

/**
 * 应计提 = 余额 × 损失率
 *
 * D1-4 坏账准备单项/组合计提核心公式。
 */
export function calcProvision(balance: number, lossRate: number): number {
  return balance * lossRate
}

/**
 * 差异 = 应计提 − 期末坏账准备账面余额（权威模板 D1-15 / D2-9 表头 ⑤=③-④）
 *
 * 正值表示少提（应补提），负值表示多提。原为「实际 − 应计」，方向与模板相反
 * （spec oo-writeback-template-parity-closure R2）。参数顺序不变。
 */
export function calcDifference(actual: number, should: number): number {
  return should - actual
}

// ─── 安全除法（IFERROR 语义） ────────────────────────────────────────────────

/**
 * 安全除法：divisor=0 返回 0，否则返回 numerator/divisor
 *
 * 对应源模板 IFERROR(x/y, 0) 语义，用于：
 * - 比例列计算 = IFERROR(本行余额 / 合计行余额, 0)
 * - 预期信用损失率 = IFERROR(坏账准备 / 账面余额, 0)
 */
export function safeDivide(numerator: number, divisor: number): number {
  if (divisor === 0) return 0
  return numerator / divisor
}

// ─── 坏账准备变动公式 ────────────────────────────────────────────────────────

/**
 * 期末未审数 = 期初未审 + 本期计提 + 其他增加 − 本期转回 − 本期核销 − 其他减少（含收回）
 *
 * D1-4 坏账准备明细表各行的期末未审数自动计算，与权威模板 `K = B + SUM(F:G) − SUM(H:J)` 同口径：
 * F 计提 / G 其他增加（`other`，store 键 `currentOther`）/ H 转回 / I 核销 /
 * J 其他减少（`recovery`，store 键 `currentRecovery`，含收回）。
 *
 * 🔴 起点是**期初未审**（模板 B 列），不是期初审定：期初调整只进期初审定 E，不滚进期末未审；
 * 原先从期初审定起算，有期初调整时表单与 OnlyOffice 两侧算出的期末未审不同
 * （spec oo-writeback-template-parity-closure R2，与 D1-2 / D2-3 等同族）。参数顺序不变。
 *
 * @formula 期初未审 + 本期计提 + 其他增加 − 本期转回 − 本期核销 − 其他减少（含收回）
 * @name 期末未审数
 * @category 计算
 * @sheet D1-4
 * @id d1-4.current-unadjusted
 * @order 20
 * @template K = B + SUM(F:G) − SUM(H:J)
 * @source 模板 K = B + SUM(F:G) − SUM(H:J)，起点是期初未审（calcBadDebtEndBalance）
 * @owner useD1BadDebt
 */
export function calcBadDebtEndBalance(
  priorUnadjusted: number,
  provision: number,
  recovery: number,
  reversal: number,
  writeOff: number,
  other: number
): number {
  return priorUnadjusted + provision - recovery - reversal - writeOff + other
}

/**
 * 披露表「本期计提、收回或转回的坏账准备」变动表期末数。
 *
 * 🔴 与 `calcBadDebtEndBalance`（D1-4 明细表）**符号不同**，两者不可互用：
 *
 * | 表 | 源模板公式 | 「其他」方向 |
 * |----|-----------|-------------|
 * | D1-4 坏账准备明细表 | `K12=B12+SUM(F12:G12)-SUM(H12:J12)`（本期增加含「其他增加」） | **加项** |
 * | 披露变动表（上市 `B100` / 国企 `G48`） | `期初+计提-收回或转回-核销-转销-其他变动` | **减项** |
 *
 * 改造前披露变动表复用了 D1-4 的函数（其他为加项）→ 与自家勾稽面板的 F4-7 判定
 * （已按源模板 G48 取减项）**符号相反**，只要「其他变动」非 0，披露表算出的期末数
 * 就会被自己的勾稽面板判为异常。
 *
 * @param prior 期初数（上年年末数）
 * @param provision 本期计提
 * @param reversal 本期收回或转回
 * @param writeOff 本期核销
 * @param transfer 本期转销（源模板上市 `[本期转销]` 可选行）
 * @param other 其他 / 其他变动
 *
 * @formula 期初 + 计提 − 收回或转回 − 核销 − 转销 − 其他变动（「其他」为减项，与 D1-4 相反）
 * @name 附注（上市 / 国企）· ⑤坏账准备变动表期末
 * @category 计算
 * @sheet 附注上市,附注国企
 * @id note.movement-ending
 * @order 30
 * @template 上市 B100 / 国企 G48
 * @source 源模板上市 B100 / 国企 G48（calcDisclosureBadDebtEnd）
 * @owner useD1Disclosure
 */
export function calcDisclosureBadDebtEnd(
  prior: number,
  provision: number,
  reversal: number,
  writeOff: number,
  transfer: number,
  other: number,
): number {
  return prior + provision - reversal - writeOff - transfer - other
}

/**
 * 期末未审数 = 期初未审 + 本期增加 - 本期减少
 *
 * D1-2（按类别）/ D1-3（按客户）原值明细表的期末未审数计算，与权威模板 D1-2 `H = B + F - G`
 * 同口径：起点是期初未审（B 列），期初调整只进期初审定、不滚进期末未审。
 *
 * @formula 期初未审 + 本期增加 − 本期减少
 * @name 期末未审数
 * @category 计算
 * @sheet D1-2
 * @id d1-2.current-unadjusted
 * @order 20
 * @template H = B + F − G
 * @source 模板 H = B + F − G（calcCurrentUnadjusted）
 * @owner useD1DetailCategory
 */
export function calcCurrentUnadjusted(
  priorUnadjusted: number,
  increase: number,
  decrease: number
): number {
  return priorUnadjusted + increase - decrease
}

// ─── 贴息（贴现利息）公式 ────────────────────────────────────────────────────

/**
 * 贴息天数 = 到期日 - 贴现日（自然天数差）
 *
 * D1-9 贴息检查表：解析到期日与贴现日为日期，返回相差的整数天数（模板 H = F − G）。
 * 任一日期为空或非法 → 返回 0（日期没填完不算）。
 * 贴现日晚于到期日 → 负数，与模板同（原先记 0，表单与 OnlyOffice 两侧显示不同；
 * spec oo-writeback-template-parity-closure R2.4 对拍守卫）。
 *
 * @formula 到期日 − 贴现日（自然天数）；任一日期为空 → 0；贴现日晚于到期日 → 负数
 * @name 贴息天数
 * @category 计算
 * @sheet D1-9
 * @id d1-9.discount-days
 * @order 10
 * @template H = F − G
 * @source 模板 H = F − G（calcDiscountDays）
 * @owner useD1InterestCheck
 */
export function calcDiscountDays(maturityDate: string, discountDate: string): number {
  if (!maturityDate || !discountDate) return 0
  const maturity = new Date(maturityDate).getTime()
  const discount = new Date(discountDate).getTime()
  if (isNaN(maturity) || isNaN(discount)) return 0
  return (maturity - discount) / 86400000
}

/**
 * 应计贴现利息 = 票面金额 × 贴现率 × 贴息天数 / 365
 *
 * D1-9 贴息检查表核心公式，与权威模板 J 列 =I/365*H*B 同口径（原为 /360，表单与 OnlyOffice
 * 两侧算出的值不同；spec oo-writeback-template-parity-closure R2 按模板改）。
 *
 * @formula 票面金额 × 贴现率 × 贴息天数 ÷ 365
 * @name 应计贴现利息
 * @category 计算
 * @sheet D1-9
 * @id d1-9.discount-interest
 * @order 20
 * @template J = I / 365 × H × B
 * @source 模板 J = I / 365 × H × B（calcDiscountInterest）
 * @owner useD1InterestCheck
 */
export function calcDiscountInterest(faceValue: number, discountRate: number, days: number): number {
  return (faceValue * discountRate * days) / 365
}

/**
 * 贴息差异 = 应计贴现利息 - 账面贴现利息
 *
 * D1-9 贴息检查表：正值表示应计大于账面（少计），负值表示应计小于账面（多计）。
 * 差异 ≠ 0 时高亮提示。
 *
 * @formula 应计贴现利息 − 账面贴现利息
 * @name 贴息差异
 * @category logic_check
 * @sheet D1-9
 * @id d1-9.interest-difference
 * @order 30
 * @source 差异 ≠ 0 高亮（calcInterestDifference）
 * @owner useD1InterestCheck
 */
export function calcInterestDifference(calculated: number, booked: number): number {
  return calculated - booked
}

// ─── D1-7 备查簿公式（对齐权威模板「审计核对」区 Q~W 列）────────────────────
//
// 模板（D1 应收票据.xlsx · 应收票据备查簿核对D1-7）的 Q~W 都是行公式，表单按同式计算、只读：
//   Q 年初余额      =IF(YEAR(C)=YEAR($B$10)-1,H,0)      R 本期收到 =H-Q
//   S 本期背书      =IF(K="背书",H,0)                  T 本期到期承兑 =IF(K="到期承兑",H,0)
//   U 本期贴现      =IF(K="贴现",H,0)                  V 年末持有票据余额 =Q+R-S-T-U
//   W 期末未到期背书或贴现金额 =IF(I<$B$10,0,IF(J<I,S+U,0))
// 空白日期按 Excel 口径视为 0（早于任何日期，YEAR 为 1900）。票据状态取模板 K 列下拉值；
// 表单旧值（持有 / 已贴现 / 已背书 / 到期）读入时换成模板值，否则 S/T/U 在 OnlyOffice 一侧恒为 0
// （spec oo-writeback-template-parity-closure R2）。

/** 票据状态（模板 K13:K24 数据验证 `$AE$13:$AE$16`，顺序同模板） */
export const D1_MEMO_STATUS_OPTIONS: readonly string[] = ['背书', '贴现', '到期承兑', '未到期']

/** 期末未到期背书或贴现是否终止确认（模板 X 列数据验证 `$AE$19:$AE$21`） */
export const D1_MEMO_DERECOGNIZED_OPTIONS: readonly string[] = ['是', '否', '不适用']

/** 表单旧状态值 → 模板状态值 */
const LEGACY_MEMO_STATUS: Readonly<Record<string, string>> = {
  已背书: '背书',
  已贴现: '贴现',
  到期: '到期承兑',
  持有: '未到期',
}

/** 票据状态归一：旧值换成模板值，其余原样（去首尾空白） */
export function normalizeMemoStatus(raw: unknown): string {
  const s = typeof raw === 'string' ? raw.trim() : ''
  return LEGACY_MEMO_STATUS[s] ?? s
}

/** 日期 → yyyymmdd 整数（不经时区换算）；空白 = 0（Excel 空格），认不出返回 null */
function memoDateKey(raw: string): number | null {
  const s = (raw || '').trim()
  if (!s) return 0
  const m = /^(\d{4})\D(\d{1,2})\D(\d{1,2})/.exec(s)
  if (m) return Number(m[1]) * 10000 + Number(m[2]) * 100 + Number(m[3])
  const t = new Date(s)
  if (Number.isNaN(t.getTime())) return null
  return t.getFullYear() * 10000 + (t.getMonth() + 1) * 100 + t.getDate()
}

/** Excel `YEAR()`：空白 = YEAR(0) = 1900；认不出返回 NaN（与任何年份都不相等） */
function memoYear(raw: string): number {
  const key = memoDateKey(raw)
  if (key === null) return Number.NaN
  return key === 0 ? 1900 : Math.floor(key / 10000)
}

/**
 * 模板 Q 列：年初余额 = IF(AND(收到票据日期<>"", YEAR(收到票据日期) < YEAR(截止日期)), 票据金额, 0)
 *
 * 🔴 原模板是 `YEAR(收到日期) = YEAR(截止日期) - 1`：只认上一年收到的票，两年前收到、跨年仍在手的
 *    票据年初余额算成 0、整笔记进「本期收到」（R = H − Q）。改为「截止年之前收到的都是年初持有」，
 *    模板同步修订（`fix_template_formula_defects.py` D1-7 Q 列）。收到日期空白 ⇒ 0。
 *
 * @formula 收到票据日期不为空 ∧ YEAR(收到票据日期) < YEAR(截止日期) → 票据金额，否则 0
 * @name 年初余额（Q 列）
 * @category 计算
 * @sheet D1-7
 * @id d1-7.opening-balance
 * @order 10
 * @template Q 列
 * @source 截止年之前收到的都算年初持有（calcMemoOpeningBalance）
 * @owner useD1MemoReconciliation
 */
export function calcMemoOpeningBalance(amount: number, receivedDate: string, cutoffDate: string): number {
  if (!String(receivedDate ?? '').trim()) return 0
  return memoYear(receivedDate) < memoYear(cutoffDate) ? amount : 0
}

/**
 * 模板 R 列：本期收到 = 票据金额 - 年初余额
 *
 * @formula 票据金额 − 年初余额
 * @name 本期收到（R 列）
 * @category 计算
 * @sheet D1-7
 * @id d1-7.current-received
 * @order 20
 * @template R 列
 * @source （calcMemoCurrentReceived）
 * @owner useD1MemoReconciliation
 */
export function calcMemoCurrentReceived(amount: number, opening: number): number {
  return amount - opening
}

/**
 * 模板 S / T / U 列：按票据状态取票据金额（状态须与模板下拉值完全一致）
 *
 * @formula 票据状态 = 背书 / 到期承兑 / 贴现 → 票据金额，否则 0
 * @name 本期背书 / 到期承兑 / 贴现（S / T / U 列）
 * @category 计算
 * @sheet D1-7
 * @id d1-7.status-movements
 * @order 30
 * @template S / T / U 列
 * @source 状态取模板下拉值，旧值先归一（calcMemoStatusMovements，normalizeMemoStatus）
 * @owner useD1MemoReconciliation
 */
export function calcMemoStatusMovements(
  amount: number,
  status: string,
): { endorsed: number; matured: number; discounted: number } {
  return {
    endorsed: status === '背书' ? amount : 0,
    matured: status === '到期承兑' ? amount : 0,
    discounted: status === '贴现' ? amount : 0,
  }
}

/** 6 家大型商业银行 + 9 家上市股份制商业银行（与 D1-6 编制提示一致） */
export const HIGH_CREDIT_BANK_KEYWORDS = [
  '中国银行', '农业银行', '建设银行', '工商银行', '邮储银行', '交通银行',
  '招商银行', '浦发银行', '中信银行', '光大银行', '华夏银行', '民生银行',
  '平安银行', '兴业银行', '浙商银行',
]

/**
 * 模板 V 列：年末持有票据余额 = 年初 + 本期收到 - 本期背书 - 本期到期承兑 - 本期贴现
 *
 * @formula 年初余额 + 本期收到 − 本期背书 − 本期到期承兑 − 本期贴现
 * @name 年末持有票据余额（V 列）
 * @category 计算
 * @sheet D1-7
 * @id d1-7.ending-balance
 * @order 40
 * @template V 列
 * @source （calcMemoEndingBalance）
 * @owner useD1MemoReconciliation
 */
export function calcMemoEndingBalance(
  beginning: number,
  received: number,
  endorsed: number,
  matured: number,
  discounted: number,
): number {
  return beginning + received - endorsed - matured - discounted
}

/** 承兑人名称是否属于高信用银行（子串匹配） */
export function isHighCreditBank(acceptor: string): boolean {
  const name = (acceptor || '').trim()
  if (!name) return false
  return HIGH_CREDIT_BANK_KEYWORDS.some((kw) => name.includes(kw))
}

/** 日期字符串比较：a 是否早于 b（非法日期返回 false） */
export function isDateBefore(a: string, b: string): boolean {
  if (!a || !b) return false
  const ta = new Date(a).getTime()
  const tb = new Date(b).getTime()
  if (isNaN(ta) || isNaN(tb)) return false
  return ta < tb
}

/**
 * 模板 W 列：期末未到期背书或贴现金额
 * = IF(到期日 < 截止日期, 0, IF(流转日期 < 到期日, 本期背书 + 本期贴现, 0))
 *
 * 空白日期按 0 比较（与 Excel 一致：未填截止日期时只看流转日期是否早于到期日）；
 * 认不出的日期不出数。原实现按「状态 + 到期日晚于截止日期取票面金额」，不看流转日期、
 * 到期日等于截止日期时取 0，与模板不同（spec oo-writeback-template-parity-closure R2）。
 *
 * @formula IF(到期日 < 截止日期, 0, IF(流转日期 < 到期日, 本期背书 + 本期贴现, 0))
 * @name 期末未到期背书或贴现金额（W 列）
 * @category 计算
 * @sheet D1-7
 * @id d1-7.unexpired-endorsed-discounted
 * @order 50
 * @template W 列
 * @source 空白日期按 0 比较（calcUnexpiredEndorsedDiscounted）
 * @owner useD1MemoReconciliation
 */
export function calcUnexpiredEndorsedDiscounted(
  endorsed: number,
  discounted: number,
  maturityDate: string,
  transferDate: string,
  cutoffDate: string,
): number {
  const maturity = memoDateKey(maturityDate)
  const cutoff = memoDateKey(cutoffDate)
  const transfer = memoDateKey(transferDate)
  if (maturity === null || cutoff === null || transfer === null) return 0
  if (maturity < cutoff) return 0
  return transfer < maturity ? endorsed + discounted : 0
}

/**
 * 终止确认建议：高信用银行承兑贴现/背书倾向终止确认；商业承兑及低信用倾向不终止确认
 *
 * @formula 状态为贴现 / 背书：商业承兑 → 否；承兑人属 6 家大型银行 + 9 家上市股份制银行 → 是；其余 → 否
 * @name 终止确认建议
 * @category logic_check
 * @sheet D1-7
 * @id d1-7.derecognition-suggestion
 * @order 80
 * @source 默认建议，可改（suggestDerecognized）
 * @owner useD1MemoReconciliation
 */
export function suggestDerecognized(
  status: string,
  acceptor: string,
  noteType: string,
): string {
  if (status !== '贴现' && status !== '背书') return ''
  if (noteType.includes('商业')) return '否'
  if (isHighCreditBank(acceptor)) return '是'
  return '否'
}

/**
 * 信用评级建议：商业承兑 → 其他；高信用银行承兑 → AA；其余 → A
 *
 * @formula 商业承兑 → 其他；高信用银行承兑 → AA；其余 → A
 * @name 信用评级建议
 * @category logic_check
 * @sheet D1-7
 * @id d1-7.credit-rating-suggestion
 * @order 90
 * @source 默认建议，可改（suggestCreditRating）
 * @owner useD1MemoReconciliation
 */
export function suggestCreditRating(acceptor: string, noteType: string): string {
  if (noteType.includes('商业')) return '其他'
  if (isHighCreditBank(acceptor)) return 'AA'
  return 'A'
}

// ─── 业务模式与列报项目判定（QA矩阵IF公式） ──────────────────────────────────

/**
 * QA矩阵业务模式判定：根据4个 Y/N 答案返回业务模式描述
 *
 * D1-6 业务模式分析，逐分支对应源模板 B21 的 IF(AND(...)) 嵌套公式（Q1 = 现在是否大额频繁背书 /
 * 贴现且终止确认，Q2 = 现在持有目的是否交易性或按公允价值管理，Q3 / Q4 = 未来预期的同两问）：
 * 1. Q1=是 ∧ Q2=否 → 收取合同现金流量和出售（应收款项融资）
 * 2. Q1=是 ∧ Q2=是 → 其他业务模式
 * 3. Q3=是 ∧ Q4≠是 → 收取合同现金流量和出售
 * 4. Q4=是 → 其他业务模式
 * 5. 其余 → 以收取合同现金流量为目标
 *
 * 🔴 旧实现与模板相反（Q1=是 ∧ Q2=否 判成「收取合同现金流量为目标」，Q3 完全没用），
 *    模板默认答案（是 / 否 / 否 / 否）因此把应收款项融资判成了应收票据。四问都没答时返回 ''（未判断）。
 */
export const D1_MODE_COLLECT = '属于以收取合同现金流量为目标的业务模式'
export const D1_MODE_COLLECT_AND_SELL = '属于以收取合同现金流量和出售金融资产为目标的业务模式'
export const D1_MODE_OTHER = '属于其他业务模式'

/**
 * @formula 四问都未答 → 未判断；Q1=是 ∧ Q2=否 → 收取合同现金流量和出售；Q1=是 ∧ Q2=是 → 其他业务模式；Q3=是 ∧
 *   Q4≠是 → 收取合同现金流量和出售；Q4=是 → 其他业务模式；其余 → 以收取合同现金流量为目标
 * @name 业务模式判定
 * @category logic_check
 * @sheet D1-6
 * @id d1-6.business-mode
 * @order 10
 * @template B21
 * @source 模板 B21 嵌套 IF（determineBusinessMode）；Q1 / Q2 为现在、Q3 / Q4 为未来预期
 * @owner useD1BusinessMode
 */
export function determineBusinessMode(
  q1: 'Y' | 'N' | '', q2: 'Y' | 'N' | '', q3: 'Y' | 'N' | '', q4: 'Y' | 'N' | ''
): string {
  if (!q1 && !q2 && !q3 && !q4) return ''
  if (q1 === 'Y' && q2 === 'N') return D1_MODE_COLLECT_AND_SELL
  if (q1 === 'Y' && q2 === 'Y') return D1_MODE_OTHER
  if (q3 === 'Y' && q4 !== 'Y') return D1_MODE_COLLECT_AND_SELL
  if (q4 === 'Y') return D1_MODE_OTHER
  return D1_MODE_COLLECT
}

/**
 * 列报项目判定：根据业务模式返回列报科目
 *
 * D1-6 判定结果 → D1-1 列报分类映射。
 * 注意判定顺序：'收取合同现金流量和出售金融资产' 必须先于 '收取合同现金流量为目标' 判断，
 * 因为前者字符串包含子串 '收取合同现金流量'，顺序颠倒会导致误匹配。
 * - 收取合同现金流量和出售金融资产 → 应收款项融资
 * - 收取合同现金流量为目标 → 应收票据
 * - 其他业务模式 → 以公允价值计量且其变动计入当期损益的金融资产
 * - 其余 → ''
 *
 * @formula 收取合同现金流量和出售金融资产 → 应收款项融资；收取合同现金流量为目标 → 应收票据；其他业务模式 →
 *   以公允价值计量且其变动计入当期损益的金融资产
 * @name 列报项目判定
 * @category logic_check
 * @sheet D1-6
 * @id d1-6.report-item
 * @order 20
 * @source 业务模式 → 列报科目（determineReportItem）
 * @owner useD1BusinessMode
 */
export function determineReportItem(businessMode: string): string {
  if (businessMode.includes('收取合同现金流量和出售金融资产')) {
    return '应收款项融资'
  }
  if (businessMode.includes('收取合同现金流量为目标')) {
    return '应收票据'
  }
  if (businessMode.includes('其他业务模式')) {
    return '以公允价值计量且其变动计入当期损益的金融资产'
  }
  return ''
}

// ─── 坏账分类表派生列（读时推导，禁止持久化）─────────────────────────────────

/** 坏账分类行的最小形状（仅派生列所需字段）。 */
export interface ClassRowDerivable {
  balance: number
  provision: number
  ratio: number
  lossRate: number
  bookValue: number
}

/**
 * 重算单行的三个派生列（纯函数）。
 *
 * 口径取自应收票据校验预设（`note_check_preset_formulas.json` 的 `F4-*`）：
 * - `F4-25` 比例(%)          = 该行账面余额 ÷ **合计行**账面余额 × 100
 * - `F4-12` 预期信用损失率(%) = 坏账准备 ÷ 账面余额 × 100
 * - `F4-11` 账面价值          = 账面余额 − 坏账准备
 *
 * 🔴 三列必须**读时推导**，不能持久化后再用：
 * 历史实现把 `ratio` 存进行对象、只在编辑时用**编辑前**的合计做分母重算被编辑的那一行，
 * 组件层又把两个不同分母的 `ratio` 相加（银承 / 商承）→ 浏览器实测「按组合计提坏账准备」
 * 行显示 162.50%（应 100.00%），且错值已随同步进入附注。
 * 比率乘 100 由展示层 `fmtPct` / 同步层 `pct()` 负责，此处一律存分数。
 */
export function deriveClassRow<T extends ClassRowDerivable>(row: T, totalBalance: number): T {
  return {
    ...row,
    ratio: safeDivide(row.balance, totalBalance),
    lossRate: safeDivide(row.provision, row.balance),
    bookValue: calcNetValue(row.balance, row.provision),
  }
}

/**
 * 批量重算派生列（分母统一取传入的合计账面余额）。
 *
 * @formula 比例 = 行余额 ÷ 合计余额；预期信用损失率 = 坏账准备 ÷ 账面余额；账面价值 = 账面余额 −
 *   坏账准备（读时推导）
 * @name 附注（上市 / 国企）· ②按计提方法分类派生列
 * @category 计算
 * @sheet 附注上市,附注国企
 * @id note.class-derived-columns
 * @order 20
 * @source F4-25 / F4-12 / F4-11（deriveClassRows）；聚合行按聚合后金额重算（ratioOf）
 * @owner useD1Disclosure
 */
export function deriveClassRows<T extends ClassRowDerivable>(
  rows: readonly T[],
  totalBalance: number,
): T[] {
  return rows.map((r) => deriveClassRow(r, totalBalance))
}

/**
 * 部分 ÷ 整体（分数），整体为 0 时返回 0。
 *
 * 组件层聚合行（如国企「按组合计提坏账准备」= 银承 + 商承）必须用本函数按
 * **聚合后的金额**重算，禁止把成员行的比率相加。
 */
export function ratioOf(part: number, whole: number): number {
  return safeDivide(part, whole)
}
