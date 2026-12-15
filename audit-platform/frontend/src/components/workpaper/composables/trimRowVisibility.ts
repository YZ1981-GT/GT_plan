/**
 * 已裁剪程序行的显示规则（spec c-class-one-click-trim R4.3~R4.5，纯函数）。
 *
 * - 程序表（GtAProgramConsole）：默认隐藏不适用的程序行，开关可显示；
 *   理由带派生前缀的行是渲染时按底稿表裁剪投影出来的，不提供逐行「恢复执行」（回 C 类一键裁剪弹窗恢复）。
 * - 程序裁剪页（ProcedureTrimming）：统计筛选为空、没在搜索、没打开「显示已裁剪」时，去掉已保存为裁剪且仍是裁剪的行；
 *   本次刚改成裁剪（或刚改回执行）、尚未保存的行仍显示。点统计卡片筛选、搜索（含复核定位）时照常列出。
 */

/** 与后端 `sheet_trim_state.DERIVED_PREFIXES` 一致（后端守卫读本文件核对） */
export const DERIVED_TRIM_PREFIXES = ['随底稿表裁剪：', '随 C 类一键裁剪：'] as const

export function isDerivedTrim(row: { status?: string | null; trim_reason?: string | null }): boolean {
  const reason = String(row.trim_reason ?? '')
  return row.status === 'not_applicable' && DERIVED_TRIM_PREFIXES.some((p) => reason.startsWith(p))
}

export function displayedProgramRows<T extends { status?: string | null }>(rows: T[], showTrimmed: boolean): T[] {
  return showTrimmed ? rows : rows.filter((r) => r.status !== 'not_applicable')
}

export function isSavedTrimmed(row: { status?: string | null }): boolean {
  return row.status === 'not_applicable' || row.status === 'skip'
}

export function displayedProcedureRows<T extends { _savedTrimmed?: boolean; _applicable?: boolean }>(
  rows: T[], opts: { statsFilter: string; showTrimmed: boolean; searching?: boolean },
): T[] {
  if (opts.statsFilter || opts.showTrimmed || opts.searching) return rows
  return rows.filter((r) => !(r._savedTrimmed && !r._applicable))
}
