/** 公式行健康度/建议/覆盖度统计（从 FormulaManagerDialog 拆出的纯函数）。 */
import { isReadonlyProjectionRow } from './formulaRowKind'
import { rowNeedsFormula } from './formulaRowFilter'

function meaningfulRows(rows: any[]): any[] {
  return rows.filter(r => rowNeedsFormula(r) && !isReadonlyProjectionRow(r))
}

export function formulaHealthPercent(rows: any[]): number | null {
  const meaningful = meaningfulRows(rows)
  if (!meaningful.length) return null
  const withFormula = meaningful.filter(r => r.formula).length
  return Math.round((withFormula / meaningful.length) * 100)
}

export function formulaHealthDesc(rows: any[]): string {
  const meaningful = meaningfulRows(rows)
  const withFormula = meaningful.filter(r => r.formula).length
  return `${withFormula}/${meaningful.length} 已配置`
}

export function formulaSuggestionsOf(rows: any[]): Array<{
  row_code: string; row_name: string; formula: string; formula_type: string; id: any
}> {
  if (!rows.length) return []
  return rows.filter((r: any) =>
    rowNeedsFormula(r)
    && !isReadonlyProjectionRow(r)
    && !r.formula
    && r._upstream?.formula,
  ).map((r: any) => ({
    row_code: r.row_code,
    row_name: r.row_name || '',
    formula: r._upstream.formula,
    formula_type: r._upstream.formula_category || 'auto_calc',
    id: r.id,
  }))
}

export function surfacedCoverageSummaryOf(rows: any[]): {
  total: number; withValue: number; realtime: number; noRecord: number
} | null {
  const picked = rows.filter((r: any) =>
    r.formula && !r.readonly && r.formula_source !== '底稿公式(wp_formula)'
    && (r.value_hint || r.current_value != null || r.current_values || r.check_status))
  if (!picked.length) return null
  const withValue = picked.filter((r: any) => r.current_value != null || r.current_values || r.check_status).length
  const hintRows = picked.filter((r: any) => r.value_hint && typeof r.value_hint === 'object')
  const realtime = hintRows.filter((r: any) => r.value_hint?.text === '页面计算').length
  const noRecord = hintRows.filter((r: any) => r.value_hint?.text === '无记录').length
  return { total: picked.length, withValue, realtime, noRecord }
}
