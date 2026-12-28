/** 公式行编辑范围与层级判定（从 FormulaManagerDialog 拆出的纯函数）。 */
import { resolveSaveDispatch } from './formulaRowKind'

export function isProjectStandard(standard?: string): boolean {
  return !!standard && standard.startsWith('project:')
}

export function isPresetFormulaSource(row: any): boolean {
  const src = row?.formula_source || ''
  return src.startsWith('check_presets.') || src === '试算表审定数' || src === '报表行次引用'
}

export function rowEditScopeOf(row: any, ctx: {
  selectedNodeKey: string
  activeReportType?: string
  projectId?: string
  reportStandardByType: Record<string, string>
}): string {
  if (ctx.selectedNodeKey === 'tb_detail') return '本项目试算表'
  const target = resolveSaveDispatch(row)
  if (target === 'wp') return '本底稿单元格'
  if (target === 'note') return '本项目附注章节'
  const standard = row.applicable_standard || ctx.reportStandardByType[ctx.activeReportType || '']
  if ((ctx.projectId && row._slot_key) || isProjectStandard(standard)) return '本项目报表'
  return '报表模板'
}
