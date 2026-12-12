/**
 * D2 审定表 D2-1 模型（纯函数，单一来源）：审定表页（useD2Adjudication）与披露表（useD2CrossSheet
 * .adjudicationForDisclosure）同读这一份；后端 `formula_hub/d2_adjudication.py` 是它的移植，
 * 夹具 `backend/tests/fixtures/d2_adjudication_parity.json` 前后端对拍。
 *
 * 口径（权威模板 审定表D2-1）：
 * - 各分类行期末未审 / 审计调整 / 重分类 = D2-2 明细按「信用风险组合方式」SUMIF（明细表有行时，含真零）；
 *   明细表没有行时取审定表手工录入 `D2-adj-{rowKey}-{period}-{part}`；
 * - 期初未审 = D2-2 同分类期初审定（明细有行时），期初调整只取手工录入；
 * - 审定 = 未审 + 审计调整 + 重分类；
 * - 坏账准备 = D2-3 三区固定小计行（`isFixed`）的期初 / 期末审定；净值 = 原值合计 − 坏账准备合计。
 *
 * 🔴 原先披露表用另一套「手工优先、明细兜底」（`||`），审定表页是「明细优先」：审定表上看不到的旧手工值会进附注
 * （spec formula-hub-data-chain-closure §8.8）。
 */
import { parseNum, getAuditedAmount } from './useD2FormulaEngine'

export const D2_DETAIL_ITEM = 'D2-detail-rows'
export const D2_BD_KEYS = {
  individual: 'D2-bd-individual-rows',
  aging: 'D2-bd-aging-rows',
  customerType: 'D2-bd-customer-rows',
} as const

export type D2AggKey = keyof typeof D2_BD_KEYS

export const D2_CLASS_ROWS: ReadonlyArray<{
  rowKey: 'individual' | 'aging' | 'customer-type'
  aggKey: D2AggKey
  classification: string
  label: string
}> = [
  { rowKey: 'individual', aggKey: 'individual', classification: '单项计提', label: '应收账款-单项计提' },
  { rowKey: 'aging', aggKey: 'aging', classification: '账龄组合', label: '应收账款-账龄组合' },
  { rowKey: 'customer-type', aggKey: 'customerType', classification: '客户类型组合', label: '应收账款-客户类型组合' },
]

export interface D2PeriodAmounts { unadjusted: number; aje: number; rje: number; audited: number }
export interface D2ClassTotals {
  rowKey: string
  label: string
  classification: string
  prior: D2PeriodAmounts
  current: D2PeriodAmounts
}
export interface D2PeriodPair { prior: number; current: number }
export interface D2AdjudicationTotals {
  /** D2-2 明细表有行（分类行取明细 SUMIF；否则取审定表手工录入） */
  hasDetail: boolean
  classes: D2ClassTotals[]
  total: { prior: D2PeriodAmounts; current: D2PeriodAmounts }
  provision: Record<D2AggKey, D2PeriodPair> & { total: D2PeriodPair; hasRows: boolean }
  net: D2PeriodPair
  /** 「信用风险组合方式」不是三类之一的明细行：不进任何分类行 */
  unclassified: { count: number; currentUnadjusted: number; currentAudited: number; priorAudited: number }
}

type Getter = (itemId: string) => string | null | undefined

interface SumifRow { cls: string; currentUnadjusted: number; currentAje: number; currentRje: number; priorAudited: number; currentAudited: number }

function parseArray(raw: string | null | undefined): Record<string, unknown>[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((r) => r && typeof r === 'object') : []
  } catch {
    return []
  }
}

/** D2-2 明细行（与审定表 SUMIF 同口径：`creditRiskClassification || AI`，金额兼容旧列名 S / Z / AA）。 */
export function readD2DetailRows(raw: string | null | undefined): SumifRow[] {
  return parseArray(raw).map((row: any) => ({
    cls: row.creditRiskClassification || row.AI || '',
    currentUnadjusted: parseNum(row.currentUnadjusted ?? row.S),
    currentAje: parseNum(row.currentAje ?? row.Z),
    currentRje: parseNum(row.currentRje ?? row.AA),
    priorAudited: parseNum(row.priorAudited),
    currentAudited: parseNum(row.currentAudited),
  }))
}

const amounts = (unadjusted: number, aje: number, rje: number): D2PeriodAmounts =>
  ({ unadjusted, aje, rje, audited: getAuditedAmount(unadjusted, aje, rje) })

export function readD2AdjudicationTotals(get: Getter): D2AdjudicationTotals {
  const rows = readD2DetailRows(get(D2_DETAIL_ITEM))
  const hasDetail = rows.length > 0
  const manual = (rowKey: string, period: string, part: string) => parseNum(get(`D2-adj-${rowKey}-${period}-${part}`))
  const sum = (cls: string, field: keyof Omit<SumifRow, 'cls'>) =>
    rows.filter((r) => r.cls === cls).reduce((s, r) => s + (r[field] || 0), 0)

  const classes: D2ClassTotals[] = D2_CLASS_ROWS.map(({ rowKey, classification, label }) => {
    const pick = (field: keyof Omit<SumifRow, 'cls'>, period: string, part: string) =>
      hasDetail ? sum(classification, field) : manual(rowKey, period, part)
    return {
      rowKey, label, classification,
      prior: amounts(pick('priorAudited', 'prior', 'unadjusted'), manual(rowKey, 'prior', 'aje'), manual(rowKey, 'prior', 'rje')),
      current: amounts(pick('currentUnadjusted', 'current', 'unadjusted'), pick('currentAje', 'current', 'aje'),
        pick('currentRje', 'current', 'rje')),
    }
  })
  const add = (period: 'prior' | 'current') => amounts(
    classes.reduce((s, c) => s + c[period].unadjusted, 0),
    classes.reduce((s, c) => s + c[period].aje, 0),
    classes.reduce((s, c) => s + c[period].rje, 0),
  )
  const total = { prior: add('prior'), current: add('current') }

  let hasRows = false
  const byArea = {} as Record<D2AggKey, D2PeriodPair>
  for (const key of Object.keys(D2_BD_KEYS) as D2AggKey[]) {
    const fixed = parseArray(get(D2_BD_KEYS[key])).find((r) => r.isFixed)
    if (fixed) hasRows = true
    byArea[key] = { prior: parseNum(fixed?.priorAudited), current: parseNum(fixed?.currentAudited) }
  }
  const provisionTotal = {
    prior: byArea.individual.prior + byArea.aging.prior + byArea.customerType.prior,
    current: byArea.individual.current + byArea.aging.current + byArea.customerType.current,
  }
  const known = new Set(D2_CLASS_ROWS.map((c) => c.classification))
  const loose = rows.filter((r) => !known.has(r.cls))
  return {
    hasDetail,
    classes,
    total,
    provision: { ...byArea, total: provisionTotal, hasRows },
    net: {
      prior: total.prior.audited - provisionTotal.prior,
      current: total.current.audited - provisionTotal.current,
    },
    unclassified: {
      count: loose.length,
      currentUnadjusted: loose.reduce((s, r) => s + r.currentUnadjusted, 0),
      currentAudited: loose.reduce((s, r) => s + r.currentAudited, 0),
      priorAudited: loose.reduce((s, r) => s + r.priorAudited, 0),
    },
  }
}
