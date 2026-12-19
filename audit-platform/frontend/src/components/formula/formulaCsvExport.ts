/**
 * formulaCsvExport.ts — 公式管理批量导出 CSV 的纯序列化（spec formula-ux-improvement-batch R4 / D4）。
 *
 * 列 = 行次 / 项目 / 公式 / 分类 / 来源 / 计算值；字段转义逗号、引号、换行；
 * 输出带 BOM（\uFEFF）前缀，Excel 打开中文不乱码。
 */

export interface CsvExportRow {
  row_code?: string | null
  row_name?: string | null
  formula?: string | null
  formula_category?: string | null
  formula_source?: string | null
  /** 计算值显示文本；取不到留空 */
  computed?: string | null
}

const HEADER = ['行次', '项目', '公式', '分类', '来源', '计算值']

function escapeCell(value: string): string {
  if (/[",\r\n]/.test(value)) {
    return `"${value.replace(/"/g, '""')}"`
  }
  return value
}

function cellText(value: unknown): string {
  return value == null ? '' : String(value)
}

export function rowsToCsv(rows: CsvExportRow[]): string {
  const lines = [HEADER.join(',')]
  for (const row of rows || []) {
    lines.push([
      row.row_code, row.row_name, row.formula,
      row.formula_category, row.formula_source, row.computed,
    ].map((v) => escapeCell(cellText(v))).join(','))
  }
  return '\uFEFF' + lines.join('\r\n')
}