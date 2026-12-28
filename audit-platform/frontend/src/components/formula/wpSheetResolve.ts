/** 底稿 sheet 编码归一与 ACNR 目录条目解析（从 FormulaManagerDialog 拆出的纯函数）。 */
import { matchRowToSelectedSheet } from './sheetIdentityMatch'

export interface AcnrSheetLike {
  domain?: string
  parent_wp_code?: string | null
  sheet_code?: string | null
  sheet_name?: string | null
  sheet_name_aliases?: string[] | null
}

export function normalizeWpCode(value: string): string {
  return (value || '').trim().toLowerCase().replace(/—/g, '-').replace(/_/g, '-')
}

export function normalizeWpSheetCode(sheetName: string, _wpCode: string): string {
  return normalizeWpCode(sheetName)
}

// 右栏「当前页公式」sheet 归属匹配：结构化精确等值 + fail-closed（Task 1.2 / ADR-FMC-01）。
export function matchesWpExtractionSheet(row: any, sheetCode: string, _wpCode: string): boolean {
  if (!sheetCode) return true
  if (row?.stable_sheet_key || (Array.isArray(row?.sheet_codes) && row.sheet_codes.length) || row?.sheet_name) {
    return matchRowToSelectedSheet(row, sheetCode)
  }
  const anchor = normalizeWpCode(String(row?.anchor || row?.target_cell || ''))
  const code = normalizeWpCode(sheetCode)
  if (!anchor || !code) return false
  return anchor === code || anchor.startsWith(`${code}-`)
}

/** 该 ACNR 条目的 sheet 名/别名/编码是否指向 `sheetName` 这一页。 */
export function matchesSheetIdentity(s: AcnrSheetLike, sheetName: string): boolean {
  const canonical = normalizeWpCode(s.sheet_code || '')
  const names = [s.sheet_name, ...(s.sheet_name_aliases || [])].filter(Boolean).map(String)
  const normalizedName = normalizeWpCode(sheetName)
  return names.includes(sheetName)
    || (!!canonical && normalizedName === canonical)
    || (!!canonical && normalizedName.endsWith(canonical))
}

/**
 * 把调用页的 sheet 名解析成 ACNR 目录条目。
 *
 * 两轮匹配：
 *  1. 宿主自有页 —— ACNR 的 `parent_wp_code` 与宿主 wp_code 同源（原有口径，优先）。
 *  2. 跨循环共享页 —— 不限 parent，但要求该页在宿主 render-config 的 sheet 集里。
 * 两轮都要求唯一命中，避免同名页误定位。
 */
export function resolveCurrentWpSheet<T extends AcnrSheetLike>(
  sheets: T[], wpCode: string, sheetName: string, hostSheetCodeSet: Set<string>,
): T | null {
  const name = (sheetName || '').trim()
  if (!name) return null
  const requested = normalizeWpCode(wpCode)
  const wpSheets = sheets.filter((s) => s.domain === 'wp')

  const owned = wpSheets.filter((s) => {
    const parent = normalizeWpCode(s.parent_wp_code || '')
    if (!(parent === requested || requested.startsWith(`${parent}-`))) return false
    return matchesSheetIdentity(s, name)
  })
  if (owned.length === 1) return owned[0]

  if (!hostSheetCodeSet.size) return null
  const shared = wpSheets.filter((s) => {
    const canonical = normalizeWpCode(s.sheet_code || '')
    if (!canonical || !hostSheetCodeSet.has(canonical)) return false
    return matchesSheetIdentity(s, name)
  })
  return shared.length === 1 ? shared[0] : null
}
