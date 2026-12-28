/**
 * 底稿工作台的已裁剪过滤（C 类一键裁剪 / 粗裁口径，与项目看板统计一致）。
 *
 * WorkpaperWorkbenchView 从行数门伴生抽出（line-budget only-decrease 棘轮）：
 * - filterTrimmed：列表过滤（默认隐藏已整张裁掉的底稿，开关打开时全量显示）；
 * - trimStatsFor：进度卡片同口径统计（已裁不计分母）。
 * `trimmed` / `trim_reason` 字段由 `/wp-index`、`/working-papers-all` 的 `trim_state=1` 返回。
 */
export type TrimFlaggedRow = { trimmed?: boolean; trim_reason?: string | null }

/** 底稿列表行过滤：showTrimmed=false 时隐藏已整张裁掉的底稿（未带 trim_state 数据的行原样通过）。 */
export function filterTrimmed<T extends TrimFlaggedRow>(rows: readonly T[], showTrimmed: boolean): T[] {
  if (showTrimmed) return rows as T[]
  return rows.filter((w) => w.trimmed !== true)
}

/** 已裁底稿行数（开关角标；从全量数，被过滤掉的也要数进来）。 */
export function trimmedCountOf<T extends TrimFlaggedRow>(rows: readonly T[]): number {
  return rows.filter((w) => w.trimmed === true).length
}

/** 循环进度统计的行归集：已整张裁掉的底稿不计入（与项目看板统计一致）。 */
export function isTrimmedRow<T extends TrimFlaggedRow>(row: T): boolean {
  return row.trimmed === true
}
