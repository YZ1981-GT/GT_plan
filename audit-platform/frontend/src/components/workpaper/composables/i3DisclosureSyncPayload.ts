/**
 * I3 商誉披露 → disclosure_notes sync payload
 * - 上市：note_template_listed §五、28
 * - 国企：note_template_soe §八、29
 */
import {
  I3_CGU_AUTOFILL_DESCRIPTION,
  I3_DISCLOSURE_SHEET_NAME,
  I3_LEGACY_OBSOLETE_TABLES,
  I3_LISTED_SUBTABLE,
  I3_NOTE_SECTION,
  I3_SOE_SUBTABLE,
  isI3DisclosureApplicable,
  resolveI3CurrentStandard,
  type I3DisclosureVariant,
} from './i3NoteSectionMap'
import type { I3DisclosureMatrixRow, I3DisclosureDynamicRow } from './useI3Disclosure'
import { matrixRowSyncAmounts } from './useI3Disclosure'
import type { ColumnDef } from './disclosureColumnDefs'
import { roundCents } from '@/utils/decimal'

export interface I3SyncFromWorkpaperPayload {
  wp_id: string
  sheet_name: string
  section_id: string
  current_standard: string
  sub_table_data: Record<string, Record<string, unknown>[]>
  /** 列头元数据（disclosure-table-sync-convergence）：label 取自 I3TabDisclosure el-table-column */
  columns?: Record<string, ColumnDef[]>
}

// 商誉账面原值变动表（两级表头：本期增加/本期减少含子列）
const I3_BOOK_VALUE_COLUMNS: ColumnDef[] = [
  { key: 'label', label: '被投资单位名称或形成商誉的事项', is_label: true },
  { key: '期初余额', label: '期初余额', format: 'amount' },
  { key: 'inc_merge', label: '企业合并形成', group: '本期增加', format: 'amount' },
  { key: 'inc_jv', label: '取得构成业务的共同经营的利益份额形成', group: '本期增加', format: 'amount' },
  { key: 'inc_other', label: '其他', group: '本期增加', format: 'amount' },
  { key: 'dec_disposal', label: '处置', group: '本期减少', format: 'amount' },
  { key: 'dec_other', label: '其他', group: '本期减少', format: 'amount' },
  { key: '期末余额', label: '期末余额', format: 'amount' },
]

// 商誉减值准备变动表（两级表头）
const I3_IMPAIRMENT_COLUMNS: ColumnDef[] = [
  { key: 'label', label: '被投资单位名称或形成商誉的事项', is_label: true },
  { key: '期初余额', label: '期初余额', format: 'amount' },
  { key: 'inc_provision', label: '计提', group: '本期增加', format: 'amount' },
  { key: 'inc_other', label: '其他增加', group: '本期增加', format: 'amount' },
  { key: 'dec_disposal', label: '处置', group: '本期减少', format: 'amount' },
  { key: 'dec_other', label: '其他减少', group: '本期减少', format: 'amount' },
  { key: '期末余额', label: '期末余额', format: 'amount' },
]

// 国企商誉变动表 flat 5 列（对齐 fix_note_i_cycle_structure.py I3_SOE_TABLE1/2）
const I3_SOE_FLAT_COLUMNS: ColumnDef[] = [
  { key: 'label', label: '被投资单位名称或形成商誉的事项', is_label: true, flat: true },
  { key: '期初余额', label: '期初余额', format: 'amount', flat: true },
  { key: '本期增加', label: '本期增加', format: 'amount', flat: true },
  { key: '本期减少', label: '本期减少', format: 'amount', flat: true },
  { key: '期末余额', label: '期末余额', format: 'amount', flat: true },
]

/** Word 为「关键假设行 × 动态资产组列」，列键由稳定 rowId 派生。 */
function assumptionColumnKey(row: { rowId: string; label: string }, index: number): string {
  const stable = String(row.rowId || '').replace(/[^A-Za-z0-9_-]/g, '_')
  return `asset_group_${stable || index + 1}`
}

function buildAssumptionColumns(
  params: NonNullable<I3DisclosureSyncSnapshot['assumptionParams']>,
): ColumnDef[] {
  return [
    { key: 'label', label: '关键假设', is_label: true, flat: true },
    ...params
      .filter((param) => param.label.trim())
      .map((param, index) => ({
        key: assumptionColumnKey(param, index),
        label: param.label,
        format: 'percent' as const,
        flat: true,
      })),
  ]
}

// 2026.01 Word 是三级表头：项目 | 业绩承诺完成情况（本期 / 上期 × 承诺业绩、实际业绩、完成率）| 商誉减值金额（本期 / 上期）。
// 附注列模型只有两级：顶层保留「业绩承诺完成情况」，中间一级写进子列名「本期-承诺业绩」
// （平台约定，G5「账面余额-金额」同款；标题行库按连字符拆层，与合并附注三级表头同一语义键）。
const I3_PERFORMANCE_GROUP = '业绩承诺完成情况'
const I3_PERFORMANCE_COLUMNS: ColumnDef[] = [
  { key: 'label', label: '项目', is_label: true },
  { key: '本期承诺业绩', label: '本期-承诺业绩', group: I3_PERFORMANCE_GROUP, format: 'amount' },
  { key: '本期实际业绩', label: '本期-实际业绩', group: I3_PERFORMANCE_GROUP, format: 'amount' },
  { key: '本期完成率', label: '本期-完成率', group: I3_PERFORMANCE_GROUP, format: 'percent' },
  { key: '上期承诺业绩', label: '上期-承诺业绩', group: I3_PERFORMANCE_GROUP, format: 'amount' },
  { key: '上期实际业绩', label: '上期-实际业绩', group: I3_PERFORMANCE_GROUP, format: 'amount' },
  { key: '上期完成率', label: '上期-完成率', group: I3_PERFORMANCE_GROUP, format: 'percent' },
  { key: '本期商誉减值', label: '本期', group: '商誉减值金额', format: 'amount' },
  { key: '上期商誉减值', label: '上期', group: '商誉减值金额', format: 'amount' },
]

export interface I3DisclosureSyncSnapshot {
  bookValueRows: I3DisclosureMatrixRow[]
  impairmentRows: I3DisclosureMatrixRow[]
  cguRows?: I3DisclosureDynamicRow[]
  /** 减值测试过程 / 关键假设 / 敏感性 / 结论 / 其他 */
  noteProcess?: string
  noteAssumptions?: string
  noteSensitivity?: string
  noteResult?: string
  noteOther?: string
  noteCgu?: string
  /** 业绩承诺行（上市） */
  performanceRows?: Array<{
    rowId: string
    name: string
    currentCommitment: number
    currentActual: number
    currentCompletionRate: string
    priorCommitment: number
    priorActual: number
    priorCompletionRate: string
    currentImpairment: number
    priorImpairment: number
  }>
  /** 关键假设参数：每行代表一个资产组，builder 转置成 Word 的假设行 × 资产组列。 */
  assumptionParams?: Array<{
    rowId: string
    label: string
    grossMargin?: string
    growthRate?: string
    discountRate?: string
  }>
}

function _hasAmt(r: I3DisclosureMatrixRow, layer: 'bookValue' | 'impairment'): boolean {
  const a = matrixRowSyncAmounts(r, layer)
  return Math.abs(r.beginBalance) + Math.abs(a.increase) + Math.abs(a.decrease) + Math.abs(a.endBalance) > 0.005
    || !!(r.investee && r.investee.trim() && r.investee !== '合计')
}

export function buildI3MovementSubTable(
  rows: I3DisclosureMatrixRow[],
  layer: 'bookValue' | 'impairment' = 'bookValue',
): Record<string, unknown>[] {
  const data = rows.filter((r) => !r.investee.includes('合计') && _hasAmt(r, layer))
  const mapped = data.map((r) => {
    const a = matrixRowSyncAmounts(r, layer)
    return {
      label: r.investee,
      期初余额: Number(r.beginBalance) || 0,
      本期增加: a.increase,
      本期减少: a.decrease,
      期末余额: a.endBalance,
      row_type: 'data' as const,
    }
  })
  const begin = mapped.reduce((s, r) => s + Number(r.期初余额), 0)
  const inc = mapped.reduce((s, r) => s + Number(r.本期增加), 0)
  const dec = mapped.reduce((s, r) => s + Number(r.本期减少), 0)
  return [
    ...mapped,
    {
      label: '合计',
      期初余额: begin,
      本期增加: inc,
      本期减少: dec,
      期末余额: roundCents(begin + inc - dec),
      is_total: true,
      row_type: 'total' as const,
    },
  ]
}

function buildAssumptionParamTable(
  params: NonNullable<I3DisclosureSyncSnapshot['assumptionParams']>,
): Record<string, unknown>[] {
  const active = params.filter((param) => param.label.trim())
  const metricRows: Array<{ label: string; field: 'grossMargin' | 'growthRate' | 'discountRate' }> = [
    { label: '毛利率', field: 'grossMargin' },
    { label: '增长率', field: 'growthRate' },
    { label: '折现率', field: 'discountRate' },
  ]
  return metricRows.map((metric) => {
    const row: Record<string, unknown> = { label: metric.label, row_type: 'data' as const }
    active.forEach((param, index) => {
      row[assumptionColumnKey(param, index)] = param[metric.field] || ''
    })
    return row
  })
}

function buildPerformanceTable(
  rows: NonNullable<I3DisclosureSyncSnapshot['performanceRows']>,
): Record<string, unknown>[] {
  return rows
    .filter((row) => row.name.trim())
    .map((row) => ({
      label: row.name,
      本期承诺业绩: Number(row.currentCommitment) || 0,
      本期实际业绩: Number(row.currentActual) || 0,
      本期完成率: row.currentCompletionRate || '',
      上期承诺业绩: Number(row.priorCommitment) || 0,
      上期实际业绩: Number(row.priorActual) || 0,
      上期完成率: row.priorCompletionRate || '',
      本期商誉减值: Number(row.currentImpairment) || 0,
      上期商誉减值: Number(row.priorImpairment) || 0,
      row_type: 'data' as const,
    }))
}

function cguNarrative(snap: I3DisclosureSyncSnapshot): string {
  const rows = (snap.cguRows || []).filter((row) => row.name.trim())
  const detail = rows.map((row) => {
    const amount = Number(row.amount) || 0
    const basis = [row.description, row.remark]
      .map((item) => String(item || '').trim())
      .filter((item) => item && item !== I3_CGU_AUTOFILL_DESCRIPTION)
      .join('；')
    return `${row.name}：分摊商誉账面金额 ${amount.toLocaleString('zh-CN')} 元${basis ? `；${basis}` : ''}。`
  }).join('\n')
  return [snap.noteCgu, detail].filter((item) => String(item || '').trim()).join('\n')
}

function buildNoteTexts(snap: I3DisclosureSyncSnapshot, variant: I3DisclosureVariant): Record<string, unknown>[] {
  // 合并键是 section；title 是附注正文里的小标题（后端缺 title 时会拿 section 键当标题）
  const notes: Array<{ section: string; title: string; text: string }> = []
  const push = (section: string, title: string, text?: string) => {
    const t = (text || '').trim()
    if (t) notes.push({ section, title, text: t })
  }
  if (variant === 'listed') {
    push('listed-cgu', '商誉分摊至资产组（组合）情况', cguNarrative(snap))
    push('listed-process', '商誉减值测试过程及方法', snap.noteProcess)
    push('listed-assumptions', '减值测试关键假设', snap.noteAssumptions)
    push('listed-sensitivity', '敏感性分析', snap.noteSensitivity)
    push('listed-result', '减值测试结论', snap.noteResult)
    push('listed-other', '其他说明', snap.noteOther)
  } else {
    // 国企：合并为一篇减值测试说明
    const soeMain = [
      snap.noteProcess,
      snap.noteAssumptions,
      snap.noteResult,
      snap.noteOther,
    ].filter((x) => (x || '').trim()).join('\n\n')
    push('soe-impairment-method', '商誉减值测试过程、关键假设及结论', soeMain)
    push('soe-cgu', '商誉分摊至资产组情况', cguNarrative(snap))
  }
  return notes as unknown as Record<string, unknown>[]
}

export function buildI3ListedSubTableData(snap: I3DisclosureSyncSnapshot): Record<string, Record<string, unknown>[]> {
  const out: Record<string, Record<string, unknown>[]> = {
    [I3_LISTED_SUBTABLE.bookValue]: buildI3MovementSubTable(snap.bookValueRows, 'bookValue'),
    [I3_LISTED_SUBTABLE.impairment]: buildI3MovementSubTable(snap.impairmentRows, 'impairment'),
    _removed_table_keys: [...I3_LEGACY_OBSOLETE_TABLES] as unknown as Record<string, unknown>[],
  }
  if (snap.assumptionParams?.length) {
    out[I3_LISTED_SUBTABLE.assumptions] = buildAssumptionParamTable(snap.assumptionParams)
  }
  if (snap.performanceRows?.length) {
    out[I3_LISTED_SUBTABLE.performance] = buildPerformanceTable(snap.performanceRows)
  }
  const notes = buildNoteTexts(snap, 'listed')
  if (notes.length) out._note_texts = notes
  return out
}

export function buildI3SoeSubTableData(snap: I3DisclosureSyncSnapshot): Record<string, Record<string, unknown>[]> {
  const out: Record<string, Record<string, unknown>[]> = {
    [I3_SOE_SUBTABLE.bookValue]: buildI3MovementSubTable(snap.bookValueRows, 'bookValue'),
    [I3_SOE_SUBTABLE.impairment]: buildI3MovementSubTable(snap.impairmentRows, 'impairment'),
  }
  const notes = buildNoteTexts(snap, 'soe')
  if (notes.length) out._note_texts = notes
  return out
}

export function buildI3ListedSyncPayloads(
  wpId: string,
  applicableStandards: readonly string[] | null | undefined,
  snap: I3DisclosureSyncSnapshot,
): I3SyncFromWorkpaperPayload[] {
  const variant: I3DisclosureVariant = 'listed'
  if (!isI3DisclosureApplicable(variant, applicableStandards)) return []
  return [{
    wp_id: wpId,
    sheet_name: I3_DISCLOSURE_SHEET_NAME.listed,
    section_id: I3_NOTE_SECTION.listed,
    current_standard: resolveI3CurrentStandard(variant, applicableStandards),
    sub_table_data: buildI3ListedSubTableData(snap),
    columns: {
      [I3_LISTED_SUBTABLE.bookValue]: I3_BOOK_VALUE_COLUMNS,
      [I3_LISTED_SUBTABLE.impairment]: I3_IMPAIRMENT_COLUMNS,
      [I3_LISTED_SUBTABLE.assumptions]: buildAssumptionColumns(snap.assumptionParams || []),
      [I3_LISTED_SUBTABLE.performance]: I3_PERFORMANCE_COLUMNS,
    },
  }]
}

export function buildI3SoeSyncPayloads(
  wpId: string,
  applicableStandards: readonly string[] | null | undefined,
  snap: I3DisclosureSyncSnapshot,
): I3SyncFromWorkpaperPayload[] {
  const variant: I3DisclosureVariant = 'soe'
  if (!isI3DisclosureApplicable(variant, applicableStandards)) return []
  return [{
    wp_id: wpId,
    sheet_name: I3_DISCLOSURE_SHEET_NAME.soe,
    section_id: I3_NOTE_SECTION.soe,
    current_standard: resolveI3CurrentStandard(variant, applicableStandards),
    sub_table_data: buildI3SoeSubTableData(snap),
    columns: {
      [I3_SOE_SUBTABLE.bookValue]: I3_SOE_FLAT_COLUMNS,
      [I3_SOE_SUBTABLE.impairment]: I3_SOE_FLAT_COLUMNS,
    },
  }]
}
