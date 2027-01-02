/** 公式行搜索/只读/计算类型/未配置筛选（从 FormulaManagerDialog 拆出的纯函数）。 */
import { canonicalFormulaCategory } from './formulaCategory'
import { formulaParticipationLabel } from './formulaRowKind'

export type FormulaCategoryFilter = 'all' | 'auto_calc' | 'logic_check' | 'reasonability' | 'no_formula'

/**
 * 判断报表行是否"需要公式"：标题行、「其中」补充披露行、占位行等不需要。
 * 合计行有 is_total_row 标记但可能已配 ROW() 公式，不排除。
 */
export function rowNeedsFormula(r: any): boolean {
  const name = (r.row_name || '').trim()
  // 标题行：以冒号结尾（流动资产：/非流动资产：/流动负债：/二、投资活动产生的现金流量：）
  if (name.endsWith('：') || name.endsWith(':')) return false
  // 「其中」补充披露行（其中：应收股利/其中：原材料 等，仅展示无独立取数公式）
  if (name.startsWith('其中：') || name.startsWith('其中:')) return false
  // 「#其中」变体（部分模板用 # 标注补充行）
  if (name.startsWith('#其中') || name.startsWith('＃其中')) return false
  // △占位行（△买入返售金融资产 等，表示该行次对该企业可能不适用）
  if (name.startsWith('△') || name.startsWith('-') || name.startsWith('—')) return false
  // 纯占位/空名
  if (!name) return false
  return true
}

export function filterFormulaRows<T extends Record<string, any>>(
  rows: T[],
  opts: { search?: string; hideReadonly?: boolean; category?: string } = {},
): T[] {
  let out = rows
  const q = String(opts.search || '').trim().toLowerCase()
  if (q) {
    out = out.filter(r =>
      (r.row_code || '').toLowerCase().includes(q) ||
      (r.row_name || '').toLowerCase().includes(q) ||
      (r.formula || '').toLowerCase().includes(q) ||
      (r.id || '').toLowerCase().includes(q) ||
      (r.formula_category || '').toLowerCase().includes(q) ||
      (r.formula_description || '').toLowerCase().includes(q)
    )
  }
  if (opts.hideReadonly) out = out.filter(r => formulaParticipationLabel(r) !== '只读说明')
  const cat = String(opts.category || 'all')
  if (cat === 'all') return out
  if (cat === 'no_formula') return out.filter(r => !r.formula && rowNeedsFormula(r))
  return out.filter(r => r.formula && canonicalFormulaCategory(r.formula_category) === cat)
}

export function countFormulaCategories(rows: any[]) {
  const count = (c: string) => rows.filter(r => r.formula && canonicalFormulaCategory(r.formula_category) === c).length
  return { auto_calc: count('auto_calc'), logic_check: count('logic_check'), reasonability: count('reasonability') }
}
