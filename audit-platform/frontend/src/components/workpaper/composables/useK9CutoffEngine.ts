/**
 * K9 管理费用 — 截止测试引擎（纯函数，无副作用）
 * 科目：6602管理费用（损益类/借方科目）
 *
 * 职责：
 * - 跨期判断 isCrossPeriod：判断两个日期是否分属不同会计期间
 * - 自动抽样 autoSampleCutoff：从序时账提取期末±N天凭证作为截止测试样本
 *
 * 截止测试双向：
 * - K9-6 记账凭证 → 原始凭证（真实性认定）
 * - K9-7 原始凭证 → 记账凭证（完整性认定）
 *
 * 所有函数为纯函数，便于PBT验证。
 * 与平台 useCutoffAutoSampling 配合（该composable负责API调用，本引擎负责纯计算）。
 *
 * Spec: .kiro/specs/k9-admin-expenses/
 * Validates: Requirements 5.3-5.4, 9.7
 *
 * 收敛（cutoff-test-architecture-convergence Wave1）：isCrossPeriod 委托 cutoffCanonical
 * 单一真源（natural-month 模式），行为等价（P8 已锁定）。
 */
import { crossesByNaturalMonth } from './cutoffCanonical'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 序时账分录条目（从 tb_ledger 或 ledger API 取得） */
export interface LedgerEntry {
  /** 唯一标识 */
  id?: string
  /** 凭证号 */
  voucherNo?: string
  /** 凭证日期 YYYY-MM-DD */
  voucherDate: string
  /** 摘要 */
  summary?: string
  /** 科目编码 */
  accountCode?: string
  /** 借方金额 */
  debitAmount?: number
  /** 贷方金额 */
  creditAmount?: number
  /** 原始凭证日期 YYYY-MM-DD */
  sourceDocDate?: string
}

/** 截止测试样本条目 */
export interface CutoffSample {
  /** 源序时账分录 */
  entry: LedgerEntry
  /** 相对期末的方向：before=期末前记账，after=期末后记账 */
  direction: 'before_period_end' | 'after_period_end'
  /** 距期末天数（正=期末后，负=期末前） */
  daysDiff: number
}

// ─── Helper: 安全解析日期 ────────────────────────────────────────────────────

/**
 * 安全解析日期字符串为 Date 对象
 * 支持 YYYY-MM-DD 格式，返回 null 如果无效
 */
function safeParseDate(dateStr: string | null | undefined): Date | null {
  if (!dateStr || typeof dateStr !== 'string') return null
  const trimmed = dateStr.trim()
  if (!trimmed) return null
  // 严格匹配 YYYY-MM-DD 格式
  const match = trimmed.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!match) return null
  const year = parseInt(match[1], 10)
  const month = parseInt(match[2], 10)
  const day = parseInt(match[3], 10)
  // 基本范围校验
  if (month < 1 || month > 12 || day < 1 || day > 31) return null
  const d = new Date(year, month - 1, day)
  // 验证构造出的日期与输入一致（防止溢出，如2月30日→3月2日）
  if (d.getFullYear() !== year || d.getMonth() !== month - 1 || d.getDate() !== day) return null
  return d
}

/**
 * 计算两个日期之间的天数差
 * 结果 = target - base（正数表示target在base之后，负数表示之前）
 */
function calcDaysDiff(target: Date, base: Date): number {
  const msPerDay = 24 * 60 * 60 * 1000
  // 去除时间部分只比较日期
  const targetDay = new Date(target.getFullYear(), target.getMonth(), target.getDate()).getTime()
  const baseDay = new Date(base.getFullYear(), base.getMonth(), base.getDate()).getTime()
  return Math.round((targetDay - baseDay) / msPerDay)
}

// ─── Core Functions ──────────────────────────────────────────────────────────

/**
 * 跨期判断：判断原始凭证日期(sourceDate)与记账日期(bookDate)是否分属不同会计期间
 *
 * 逻辑：
 * - 解析 sourceDate 和 bookDate 为日期
 * - 以 periodEnd (如 "2025-12-31") 确定会计年度边界
 * - 比较两个日期的 year+month，若不同则为跨期
 * - 任一日期无效时返回 false（无法判断视为不跨期）
 *
 * Validates: Requirements 5.4, 9.7
 *
 * @param sourceDate 原始凭证日期 YYYY-MM-DD
 * @param bookDate 记账日期 YYYY-MM-DD
 * @param _periodEnd 会计期间截止日 YYYY-MM-DD（预留扩展，当前以自然月比较）
 * @returns true=跨期（两日期分属不同会计期间），false=同期或无法判断
 *
 * @formula 记账日期与原始凭证日期 自然月(年+月)不同即跨期
 * @name 跨期判定(V2S)
 * @category logic_check
 * @sheet K9-6
 * @id k9-6.is-cross-period
 * @order 10
 * @source 记账→原始（isCrossPeriod / crossesByNaturalMonth）
 *
 * @formula 原始凭证日期与记账日期 自然月不同即跨期
 * @name 跨期判定(S2V)
 * @category logic_check
 * @sheet K9-7
 * @id k9-7.is-cross-period
 * @order 10
 * @source 原始→记账完整性（isCrossPeriod）
 */
export function isCrossPeriod(sourceDate: string, bookDate: string, _periodEnd: string): boolean {
  // 薄封装：委托 cutoffCanonical.crossesByNaturalMonth（natural-month 单一真源，
  // 年+月不同即跨期；任一日期非法 → false）。行为等价（P8 已锁定）。
  return crossesByNaturalMonth(sourceDate, bookDate)
}

/**
 * 自动从序时账提取期末±days天凭证作为截止测试样本
 *
 * 逻辑：
 * - 解析 periodEnd 为截止基准日
 * - 计算日期窗口 [periodEnd - days, periodEnd + days]
 * - 筛选 ledger 中 voucherDate 在窗口内的条目
 * - 计算每条样本距期末的天数差和方向
 *
 * Validates: Requirements 5.3, 9.7
 *
 * @param ledger 序时账分录数组
 * @param periodEnd 会计期间截止日 YYYY-MM-DD（如 "2025-12-31"）
 * @param days 期末前后天数（默认5天，即±5天窗口共10天）
 * @returns 截止测试样本数组（含方向和天数差）
 */
export function autoSampleCutoff(
  ledger: LedgerEntry[],
  periodEnd: string,
  days: number = 5,
): CutoffSample[] {
  if (!Array.isArray(ledger) || ledger.length === 0) return []

  const endDate = safeParseDate(periodEnd)
  if (!endDate) return []

  // 确保 days 为非负整数
  const safeDays = Math.max(0, Math.floor(days))

  // 计算日期窗口
  const msPerDay = 24 * 60 * 60 * 1000
  const windowStart = new Date(endDate.getTime() - safeDays * msPerDay)
  const windowEnd = new Date(endDate.getTime() + safeDays * msPerDay)

  const samples: CutoffSample[] = []

  for (const entry of ledger) {
    const entryDate = safeParseDate(entry.voucherDate)
    if (!entryDate) continue

    // 判断凭证日期是否在窗口内（含边界）
    if (entryDate >= windowStart && entryDate <= windowEnd) {
      const diff = calcDaysDiff(entryDate, endDate)
      const direction: CutoffSample['direction'] = diff <= 0
        ? 'before_period_end'
        : 'after_period_end'

      samples.push({
        entry,
        direction,
        daysDiff: diff,
      })
    }
  }

  return samples
}
