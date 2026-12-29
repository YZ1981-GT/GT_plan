/**
 * 截止测试跨期判定纯函数
 * ~60行，无 Vue 依赖
 */

/** 截止面板判定模式（不是窗口取侧，取侧见 CutoffWindowSide） */
export type CutoffDirection = 'post_cutoff' | 'pre_cutoff' | 'window'
export type CutoffStatus = '可能跨期' | '待检查' | '正常' | '待补单据日期'
/** 缺单据日期：不判正常、也不判跨期（R4.7） */
export const PENDING_DOCUMENT_DATE = '待补单据日期' as const
/** 窗口取侧（ADR-8）：截止日前 / 截止日后 / 两侧 */
export type CutoffWindowSide = 'pre' | 'post' | 'both'

/**
 * 解析日期字符串为 Date，避免时区偏移
 */
function parseDate(dateStr: string): Date | null {
  const d = new Date(dateStr + 'T00:00:00')
  return isNaN(d.getTime()) ? null : d
}

/**
 * 格式化 Date 为 YYYY-MM-DD
 */
function formatDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

/**
 * 计算日期窗口范围
 */
export function computeDateRange(
  cutoffDate: string,
  daysBefore: number,
  daysAfter: number,
): { start: string; end: string } {
  const base = parseDate(cutoffDate)
  if (!base) return { start: cutoffDate, end: cutoffDate }

  const start = new Date(base)
  start.setDate(start.getDate() - daysBefore)

  const end = new Date(base)
  end.setDate(end.getDate() + daysAfter)

  return { start: formatDate(start), end: formatDate(end) }
}

/**
 * 窗口取侧 → 实际查询区间（ADR-8，后端 voucher_sampling_cutoff_params.side_window 同口径）：
 * pre = 截止日前 N 天到截止日当天；post = 截止日次日到后 M 天；both = 前 N 天到后 M 天。
 */
export function sideQueryRange(
  cutoffDate: string,
  daysBefore: number,
  daysAfter: number,
  side: CutoffWindowSide,
): { start: string; end: string } {
  const both = computeDateRange(cutoffDate, daysBefore, daysAfter)
  if (side === 'pre') return { start: both.start, end: cutoffDate }
  if (side === 'post') return { start: computeDateRange(cutoffDate, 0, 1).end, end: both.end }
  return both
}

/** YYYY-MM-DD（可带时间）→ 规范日期串；非法为 null。只比较日期，不受时区影响。 */
function isoDay(value: unknown): string | null {
  const text = String(value ?? '').trim().slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return null
  const d = parseDate(text)
  return d && formatDate(d) === text ? text : null
}

/**
 * 截止判定（R4.7，设计 §4.5；后端 voucher_sampling_cutoff_params.cutoff_status_of 同口径）：
 * 凭证日期与单据日期都有：分处截止日两侧为「可能跨期」，否则「正常」；
 * 缺任一日期为「待补单据日期」，不判跨期。截止面板「开始提取」「一键取数」都用它。
 */
export function cutoffStatusOf(
  voucherDate: unknown,
  documentDate: unknown,
  cutoffDate: unknown,
): CutoffStatus {
  const vd = isoDay(voucherDate)
  const dd = isoDay(documentDate)
  const cd = isoDay(cutoffDate)
  if (!vd || !dd || !cd) return PENDING_DOCUMENT_DATE
  return (vd <= cd) !== (dd <= cd) ? '可能跨期' : '正常'
}

/**
 * 截止测试跨期判定纯函数
 *
 * @param voucherDate - 凭证日期 (YYYY-MM-DD)
 * @param cutoffDate - 截止基准日 (YYYY-MM-DD)
 * @param direction - 判定模式
 * @param amount - 金额（借方为正、贷方为负）
 * @param daysBefore - 前窗口天数 (default 5)
 * @param daysAfter - 后窗口天数 (default 5，R4.4 统一前后各 5 天；原 10)
 *
 * 单日期 + 方向的旧判定；截止面板两个按钮已改用 cutoffStatusOf（R4.7），本函数只为既有调用方保留。
 */
export function determineCutoffStatus(
  voucherDate: string,
  cutoffDate: string,
  direction: CutoffDirection,
  amount: number,
  daysBefore: number = 5,
  daysAfter: number = 5,
): CutoffStatus {
  const vd = parseDate(voucherDate)
  const cd = parseDate(cutoffDate)
  if (!vd || !cd) return '正常'

  const vTime = vd.getTime()
  const cTime = cd.getTime()

  if (direction === 'post_cutoff') {
    return vTime > cTime && amount > 0 ? '可能跨期' : '正常'
  }

  if (direction === 'pre_cutoff') {
    return vTime < cTime && amount < 0 ? '可能跨期' : '正常'
  }

  // direction === 'window'
  const { start, end } = computeDateRange(cutoffDate, daysBefore, daysAfter)
  const startTime = parseDate(start)!.getTime()
  const endTime = parseDate(end)!.getTime()

  return vTime >= startTime && vTime <= endTime ? '待检查' : '正常'
}
