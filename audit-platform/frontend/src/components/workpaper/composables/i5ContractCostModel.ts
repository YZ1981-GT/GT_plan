import { addAmount, quantize } from '@/utils/decimal'
import { newUuid } from '@/utils/uuid'

export type I5ContractCostVariant = 'listed' | 'soe'

/** 金额格取数：非有限数（含 NaN / ±Infinity）按 0 */
function finiteAmount(value: unknown): number {
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}

export interface I5ContractCostCategory {
  id: string
  label: string
}

export interface I5ContractCostRow {
  key: string
  label: string
  values: Record<string, number>
}

export interface I5ContractCostState {
  categories: I5ContractCostCategory[]
  rows: I5ContractCostRow[]
  policyCapitalization: string
  policyShortTerm: string
}

const ROWS: Record<I5ContractCostVariant, Array<{ key: string; label: string }>> = {
  listed: [
    { key: 'opening', label: '期初余额' },
    { key: 'increase', label: '本年增加' },
    { key: 'amortization', label: '本年摊销' },
    { key: 'impairment', label: '本年计提减值损失' },
    { key: 'closing', label: '期末余额' },
  ],
  soe: [
    { key: 'opening', label: '期初余额' },
    { key: 'increase', label: '本年增加' },
    { key: 'amortization', label: '本年摊销' },
    { key: 'closing', label: '期末余额' },
  ],
}

function categoryId(): string {
  return `contract_${newUuid().replace(/-/g, '').slice(0, 16)}`
}

export function emptyI5ContractCostState(
  variant: I5ContractCostVariant,
): I5ContractCostState {
  const categories = [{ id: 'cat_1', label: '[佣金支出]' }]
  return {
    categories,
    rows: ROWS[variant].map((row) => ({ ...row, values: { cat_1: 0 } })),
    policyCapitalization: '',
    policyShortTerm: '',
  }
}

export function normalizeI5ContractCostState(
  raw: unknown,
  variant: I5ContractCostVariant,
): I5ContractCostState {
  const fallback = emptyI5ContractCostState(variant)
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback
  const source = raw as any
  const categories: I5ContractCostCategory[] = Array.isArray(source.categories)
    ? source.categories
      .map((category: any) => ({ id: String(category?.id || ''), label: String(category?.label || '') }))
      .filter((category: I5ContractCostCategory) => category.id && category.label.trim())
    : []
  const effectiveCategories = categories.length ? categories : fallback.categories
  const byKey = new Map(
    (Array.isArray(source.rows) ? source.rows : []).map((row: any) => [String(row?.key || ''), row]),
  )
  const rows = ROWS[variant].map((definition) => {
    const saved: any = byKey.get(definition.key)
    const values: Record<string, number> = {}
    effectiveCategories.forEach((category) => {
      const value = Number(saved?.values?.[category.id])
      values[category.id] = Number.isFinite(value) ? value : 0
    })
    return { ...definition, values }
  })
  const state = {
    categories: effectiveCategories,
    rows,
    policyCapitalization: String(source.policyCapitalization || ''),
    policyShortTerm: String(source.policyShortTerm || ''),
  }
  recalculateI5ContractCostClosing(state)
  return state
}

export function renameI5ContractCostCategory(
  state: I5ContractCostState,
  id: string,
  label: string,
): boolean {
  const name = String(label || '').trim()
  const category = state.categories.find((item) => item.id === id)
  if (!category || !name) return false
  if (state.categories.some((item) => item.id !== id && item.label.trim() === name)) return false
  category.label = name
  return true
}

export function addI5ContractCostCategory(
  state: I5ContractCostState,
  label: string,
): boolean {
  const name = String(label || '').trim()
  if (!name || state.categories.some((category) => category.label.trim() === name)) return false
  const id = categoryId()
  state.categories.push({ id, label: name })
  state.rows.forEach((row) => { row.values[id] = 0 })
  recalculateI5ContractCostClosing(state)
  return true
}

export function removeI5ContractCostCategory(
  state: I5ContractCostState,
  id: string,
): boolean {
  if (state.categories.length <= 1) return false
  const index = state.categories.findIndex((category) => category.id === id)
  if (index < 0) return false
  state.categories.splice(index, 1)
  state.rows.forEach((row) => { delete row.values[id] })
  recalculateI5ContractCostClosing(state)
  return true
}

export function recalculateI5ContractCostClosing(state: I5ContractCostState): void {
  const byKey = new Map(state.rows.map((row) => [row.key, row]))
  const opening = byKey.get('opening')
  const increase = byKey.get('increase')
  const amortization = byKey.get('amortization')
  const impairment = byKey.get('impairment')
  const closing = byKey.get('closing')
  if (!closing) return
  state.categories.forEach((category) => {
    const at = (row: I5ContractCostRow | undefined) => finiteAmount(row?.values[category.id])
    // 期末 = 期初 + 本年增加 − 本年摊销 − 本年计提减值（Decimal 计算，四舍五入到分）
    closing.values[category.id] = quantize(
      addAmount(at(opening), at(increase)).minus(addAmount(at(amortization), at(impairment))),
    ).toNumber()
  })
}

export function updateI5ContractCostValue(
  state: I5ContractCostState,
  rowKey: string,
  categoryIdValue: string,
  value: unknown,
): void {
  if (rowKey === 'closing') return
  const row = state.rows.find((item) => item.key === rowKey)
  if (!row || !state.categories.some((category) => category.id === categoryIdValue)) return
  const number = Number(value)
  row.values[categoryIdValue] = Number.isFinite(number) ? number : 0
  recalculateI5ContractCostClosing(state)
}

export function i5ContractCostRowTotal(row: I5ContractCostRow): number {
  return quantize(addAmount(...Object.values(row.values).map(finiteAmount))).toNumber()
}

/**
 * 合同取得成本表列：项目 + 动态类别（稳定 id 作列 key）+ 合计。
 * 上市 / 国企列结构相同（只有行集不同），零入参按默认单类别出列（覆盖率扫描可直接调）。
 */
export function buildI5ContractCostColumns(state: I5ContractCostState = emptyI5ContractCostState('listed')) {
  return [
    { key: 'label', label: '项  目', is_label: true, flat: true },
    ...state.categories.map((category) => ({
      key: category.id,
      label: category.label,
      format: 'amount' as const,
      flat: true,
    })),
    { key: '合计', label: '合计', format: 'amount' as const, flat: true },
  ]
}

export function buildI5ContractCostRows(state: I5ContractCostState): Record<string, unknown>[] {
  return state.rows.map((row) => ({
    label: row.label,
    ...row.values,
    合计: i5ContractCostRowTotal(row),
    row_type: 'data',
  }))
}
