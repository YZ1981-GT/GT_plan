/** 匹配方式中文名（与后端 consol_note_workbench_excel.MATCH_LABELS 同口径）。 */
export const MATCH_LABELS: Record<string, string> = {
  confirmed: '已确认', template: '规则模板', static_map: '章节映射', name_exact: '表名相同',
  title_path: '标题相近', title_similar: '标题相似', manual: '手工',
  exact: '行名相同', alias: '别名', global_alias: '通用别名', exact_id: '下推行', aging_bucket: '账龄区间',
  history: '历史规则', previous_year: '上年规则', fuzzy: '模糊', position: '按位置', total_row: '合计行',
  total_ignored: '合计 / 小计忽略',
}
