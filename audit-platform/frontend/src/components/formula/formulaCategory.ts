/**
 * formulaCategory.ts — 公式分类口径归一（单一真源）
 *
 * 背景：分类存在两套口径——
 *   - report 行 / wp_formula 契约：auto_calc | logic_check | reasonability
 *   - 底稿 surfaced 行（后端元数据原样下发）：取数 | 计算 | logic_check
 * FormulaManagerDialog 的分类 tab 与过滤按第一套判等，导致底稿节点下「自动运算」
 * tab 计数恒 0、计算/取数行进不了任何分类 tab（只能在「全部」里看）。
 * 本模块把两套口径归一到 tab 口径（取数/计算 → auto_calc），仅用于过滤/计数/行样式；
 * 展示标签仍走各自原文（categoryLabel），不丢细节。
 */

/** 已知口语分类 → tab 口径。 */
const CATEGORY_ALIAS: Record<string, string> = {
  取数: 'auto_calc',
  计算: 'auto_calc',
  自动运算: 'auto_calc',
  逻辑审核: 'logic_check',
  逻辑判断: 'logic_check',
  合理性: 'reasonability',
  提示合理性: 'reasonability',
}

/**
 * 把分类归一到 tab 口径。未知值原样返回（如「只读溯源」不进任何分类 tab，与改动前一致）。
 */
export function canonicalFormulaCategory(raw: unknown): string {
  if (raw == null) return ''
  const s = String(raw).trim()
  if (!s) return ''
  const lower = s.toLowerCase()
  if (CATEGORY_ALIAS[s]) return CATEGORY_ALIAS[s]
  if (CATEGORY_ALIAS[lower]) return CATEGORY_ALIAS[lower]
  return lower
}
