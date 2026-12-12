/**
 * D2-3「带入调整」目标行（spec formula-hub-data-chain-closure §8.11）：有子行的分类列子行、没子行的分类列小计行；
 * 按名称猜目标只认子行名（显示名带分类前缀），小计行不参与猜测。
 */
import { describe, expect, it } from 'vitest'

import { createEmptySubRow, type BadDebtRow } from '../useD2BadDebt'
import { badDebtBringInRows } from '../d2BadDebtBringIn'
import { guessTargetRowKey } from '../useAdjudicationAdjustmentPull'

function fixed(category: BadDebtRow['category'], label: string): BadDebtRow {
  return { ...createEmptySubRow(category), rowId: `fixed-${category}`, label, isSubRow: false, isFixed: true }
}
function sub(category: BadDebtRow['category'], rowId: string, label: string, aje = 0): BadDebtRow {
  return { ...createEmptySubRow(category), rowId, label, currentAje: aje }
}

const SECTIONS = [
  { title: '按单项计提', rows: [sub('individual', 'i1', '阜阳市人民医院', 30), sub('individual', 'i2', ''), fixed('individual', '按单项计提小计')] },
  { title: '按账龄组合', rows: [fixed('aging', '账龄组合小计')] },
  { title: '按客户类型组合', rows: [sub('customer-type', 'c1', '公立医院'), fixed('customer-type', '客户类型组合小计')] },
]

describe('badDebtBringInRows', () => {
  it('有子行列子行（跳过没名称的）、没子行列小计行；带当前 AJE', () => {
    const rows = badDebtBringInRows(SECTIONS)
    expect(rows.map((r) => r.rowKey)).toEqual(['i1', 'fixed-aging', 'c1'])
    expect(rows[0]).toMatchObject({ name: '按单项计提 · 阜阳市人民医院', match: '阜阳市人民医院', aje: 30 })
    expect(rows[1]).toMatchObject({ name: '按账龄组合（账龄组合小计）', match: '' })
  })

  it('按子行名猜目标；摘要没写客户名且不兜底时留空，不落到小计行', () => {
    const rows = badDebtBringInRows(SECTIONS)
    expect(guessTargetRowKey({ description: '补提阜阳市人民医院坏账', accountNames: ['坏账准备-应收账款'] }, rows,
      { fallback: false })).toBe('i1')
    expect(guessTargetRowKey({ description: '补提坏账准备', accountNames: ['坏账准备-应收账款'] }, rows,
      { fallback: false })).toBe('')
    // 小计行名里含「账龄组合」：摘要写了也不猜到小计行
    expect(guessTargetRowKey({ description: '账龄组合', accountNames: [] }, rows, { fallback: false })).toBe('')
  })
})
