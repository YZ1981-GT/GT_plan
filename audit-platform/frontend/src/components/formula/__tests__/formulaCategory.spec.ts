/**
 * formulaCategory.spec.ts — 公式分类口径归一纯函数 + FormulaManagerDialog 接线守卫
 *
 * 背景（2026-12-21 公式管理 D~N 体检发现）：底稿 surfaced 行的 formula_category 是中文
 * 「取数/计算/logic_check」，而 FormulaManagerDialog 的分类 tab 与过滤按
 * auto_calc/logic_check/reasonability 判等 ⇒ 底稿节点下「自动运算」tab 恒 0、
 * 计算/取数行进不了任何分类 tab。修法：过滤/计数/行样式前先经 canonicalFormulaCategory 归一。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { canonicalFormulaCategory } from '../formulaCategory'

describe('canonicalFormulaCategory 归一规则', () => {
  it('中文取数/计算 → auto_calc，logic_check 原样', () => {
    expect(canonicalFormulaCategory('取数')).toBe('auto_calc')
    expect(canonicalFormulaCategory('计算')).toBe('auto_calc')
    expect(canonicalFormulaCategory('logic_check')).toBe('logic_check')
  })

  it('规范英文值与中文口语别名互通', () => {
    expect(canonicalFormulaCategory('auto_calc')).toBe('auto_calc')
    expect(canonicalFormulaCategory('reasonability')).toBe('reasonability')
    expect(canonicalFormulaCategory('自动运算')).toBe('auto_calc')
    expect(canonicalFormulaCategory('逻辑审核')).toBe('logic_check')
    expect(canonicalFormulaCategory('合理性')).toBe('reasonability')
  })

  it('未知值/空值不误归（只读溯源不进任何分类 tab；null/空串 → 空串）', () => {
    expect(canonicalFormulaCategory('只读溯源')).toBe('只读溯源')
    expect(canonicalFormulaCategory('')).toBe('')
    expect(canonicalFormulaCategory(null)).toBe('')
    expect(canonicalFormulaCategory(undefined)).toBe('')
  })
})

describe('FormulaManagerDialog 分类过滤/计数接线（防回退）', () => {
  const src = readFileSync(resolve(__dirname, '..', 'FormulaManagerDialog.vue'), 'utf-8')
  const filterSrc = readFileSync(resolve(__dirname, '..', 'formulaRowFilter.ts'), 'utf-8')

  it('filteredRows 分类过滤走归一函数（不再直接 === formula_category）', () => {
    expect(src).toContain('filterFormulaRows(currentRows.value')
    expect(filterSrc).toContain("canonicalFormulaCategory(r.formula_category) === cat")
    expect(filterSrc).not.toContain('r.formula && r.formula_category === cat')
  })

  it('categoryCounts 三项计数走归一函数', () => {
    expect(src).toContain('countFormulaCategories(currentRows.value)')
    expect(filterSrc).toContain("canonicalFormulaCategory(r.formula_category) === c")
  })

  it('「应用自动运算」收集行时排除只读投影行（只读行的 formula 是说明文字不是可执行表达式）', () => {
    const applyBlock = src.slice(src.indexOf('const formulaRows = currentRows.value.filter'))
    expect(applyBlock.slice(0, 400)).toContain('!isReadonlyProjectionRow(r)')
  })
})
