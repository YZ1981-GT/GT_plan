/**
 * 披露表推给附注时按实际内容出行 —— 零 Vue 依赖纯函数。
 *
 * 底稿披露 Tab 为方便录入预置了模板默认行（13 个税种、实收资本各出资方等），附注里这些行若没有任何数，
 * 只是一排空行。推送载荷（不是底稿录入界面）按本模块去掉「默认行且金额全空 / 全零」的行，附注表格只剩有内容的行。
 *
 * 🔴 只给分类表（按项目 / 税种 / 出资方列示）用；变动表的结构行（期初 / 本期增加 / 期末）即使为零也要保留，
 * 不能套用。合计 / 小计行（`is_total`）一律保留，由调用方按留下的行重算。
 *
 * spec: .kiro/specs/_archive/198-disclosure-dynamic-rows-from-workpaper/ R2
 */

export type DynamicRowValue = unknown

/** 金额是否「无内容」：null / undefined / 空串 / 0 / 非数字字符串 */
export function isEmptyAmount(value: DynamicRowValue): boolean {
  if (value === null || value === undefined) return true
  if (typeof value === 'string') {
    const s = value.replace(/[,\s]/g, '')
    if (!s) return true
    const n = Number(s)
    return !Number.isFinite(n) || n === 0
  }
  if (typeof value === 'number') return !Number.isFinite(value) || value === 0
  return false
}

export interface PruneEmptyRowsOptions<T> {
  /** 返回 true 的行无论金额都保留（如用户手工新增的行、有文字说明的行） */
  keep?: (row: T) => boolean
}

/**
 * 去掉 `amountKeys` 全部无内容的行；`is_total` 行与 `keep` 命中的行保留。不改入参。
 */
export function pruneEmptyDefaultRows<T extends object>(
  rows: readonly T[],
  amountKeys: readonly string[],
  options: PruneEmptyRowsOptions<T> = {},
): T[] {
  return rows.filter((row) => {
    if (!row || typeof row !== 'object') return false
    const rec = row as Record<string, unknown>
    if (rec.is_total === true) return true
    if (options.keep?.(row)) return true
    return amountKeys.some((key) => !isEmptyAmount(rec[key]))
  })
}
