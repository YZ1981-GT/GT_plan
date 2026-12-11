/**
 * 按分类 SUMIF 明细的审定表行（D5 / D6 / D7 共用，纯函数）。后端 `formula_hub/class_model.py` 是它的移植，
 * 各科目夹具 `backend/tests/fixtures/d{5,6,7}_adjudication_parity.json` 前后端逐值对拍。
 *
 * 口径（spec d5-d6-d7-formula-hub-linkage §2，与 D3 审定表按性质区同一规则）：
 * - 明细有行 ⇒ 期初 未审 / 账项调整 / 重分类调整、期末 账项调整 / 重分类调整 = 明细同分类之和；
 *   期末未审派生值 = 明细同分类「期末未审」之和，走逐格四态；
 * - 明细没有行 ⇒ 全取审定表手工格。`perClassManual`（D6 动态分类）改为逐行：明细里没有该分类的行才取手工格。
 * 🔴 原先未审取明细「期末审定」再加审定表上的调整 ⇒ 调整算两遍。
 */
import { resolvePerCellDerivedState, type DerivedCellState } from './dynamicAdjudicationRows'

export type Getter = (itemId: string) => string | null | undefined
export type Letter = 'E' | 'F' | 'G' | 'H' | 'Q' | 'R' | 'S' | 'T'

export interface ClassSpec {
  detailItem: string
  /** 审定表格键前缀（`D7-1-adj` ⇒ `D7-1-adj-{区}-{行}-{字段}`；区为空时省略） */
  cellPrefix: string
  classField: string
  columns: Readonly<Record<Letter, string>>
  nameField?: string
  /** 明细分类为空时记成哪个分类（D6 记「其他」）；不设 = 照原值（空串） */
  emptyClass?: string
  /** 分类只认这些值，其余记 `fallbackClass`（D6-3 计提方式：非 group 一律 single，同页面 normalizeRow） */
  allowedClasses?: readonly string[]
  fallbackClass?: string
  perClassManual?: boolean
}

export interface PeriodAmounts { unadjusted: number; aje: number; rje: number; audited: number }
export interface CellOverride { state: DerivedCellState; stored: number; snap: number; derived: number }

export interface ClassModelRow {
  section: string
  rowKey: string
  label: string
  prior: PeriodAmounts
  current: PeriodAmounts
  /** 期末未审派生值；null = 手工格 */
  derivedCurrentUnadjusted: number | null
  override?: CellOverride
}

export interface ClassDetailRow extends Record<Letter, number> {
  cls: string
  name: string
  rowId: unknown
  raw: Record<string, unknown>
}

export interface Totals { prior: PeriodAmounts; current: PeriodAmounts }

export function parseNum(val: unknown): number {
  if (val === null || val === undefined || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  if (!isFinite(n)) return 0
  return n
}

export function parseRows(raw: string | null | undefined): Record<string, unknown>[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((r) => r && typeof r === 'object' && !Array.isArray(r)) : []
  } catch {
    return []
  }
}

export function readClassDetailRows(spec: ClassSpec, raw: string | null | undefined): ClassDetailRow[] {
  return parseRows(raw).map((r: any) => {
    let cls: string = typeof r[spec.classField] === 'string' ? r[spec.classField] : ''
    if (spec.allowedClasses && !spec.allowedClasses.includes(cls)) cls = spec.fallbackClass ?? ''
    else if (!cls && spec.emptyClass !== undefined) cls = spec.emptyClass
    const row = { cls, name: spec.nameField ? String(r[spec.nameField] ?? '') : '', rowId: r.rowId, raw: r } as ClassDetailRow
    for (const [letter, field] of Object.entries(spec.columns) as Array<[Letter, string]>) row[letter] = parseNum(r[field])
    return row
  })
}

export function classCellId(spec: ClassSpec, section: string, rowKey: string, field: string): string {
  return [spec.cellPrefix, section, rowKey, field].filter(Boolean).join('-')
}

export const amounts = (unadjusted: number, aje: number, rje: number): PeriodAmounts =>
  ({ unadjusted, aje, rje, audited: unadjusted + aje + rje })

export const sum = (values: number[]): number => values.reduce((s, v) => s + v, 0)

function cellOrNull(get: Getter, itemId: string): number | null {
  const raw = get(itemId)
  if (raw == null || raw === '') return null
  const n = Number(raw)
  return Number.isFinite(n) ? n : null
}

export function buildClassRow(get: Getter, spec: ClassSpec, section: string, rowKey: string, label: string,
  prior: [number, number, number], curAje: number, curRje: number, derived: number | null,
  manualCurrent = 0): ClassModelRow {
  const base = { section, rowKey, label, prior: amounts(...prior) }
  if (derived === null) {
    return { ...base, current: amounts(manualCurrent, curAje, curRje), derivedCurrentUnadjusted: null }
  }
  const id = classCellId(spec, section, rowKey, 'currentUnadjusted')
  const r = resolvePerCellDerivedState(cellOrNull(get, id), cellOrNull(get, `${id}-snap`), derived)
  return {
    ...base,
    current: amounts(r.display, curAje, curRje),
    derivedCurrentUnadjusted: derived,
    ...(r.state === 'S2' || r.state === 'S4'
      ? { override: { state: r.state, stored: r.stored ?? 0, snap: r.snap ?? 0, derived: r.derived } }
      : {}),
  }
}

export function manualClassRow(get: Getter, spec: ClassSpec, section: string, rowKey: string, label: string): ClassModelRow {
  const m = (f: string) => parseNum(get(classCellId(spec, section, rowKey, f)))
  return buildClassRow(get, spec, section, rowKey, label, [m('priorUnadjusted'), m('priorAje'), m('priorRje')],
    m('currentAje'), m('currentRje'), null, m('currentUnadjusted'))
}

/** `classes` = `[rowKey, 显示名, 明细分类值]` */
export function classRows(get: Getter, spec: ClassSpec, rows: ClassDetailRow[], section: string,
  classes: ReadonlyArray<readonly [string, string, string]>): ClassModelRow[] {
  const hasDetail = rows.length > 0
  return classes.map(([rowKey, label, match]) => {
    const mine = rows.filter((r) => r.cls === match)
    const useDetail = spec.perClassManual ? mine.length > 0 : hasDetail
    if (!useDetail) return manualClassRow(get, spec, section, rowKey, label)
    const s = (letter: Letter) => sum(mine.map((r) => r[letter]))
    return buildClassRow(get, spec, section, rowKey, label, [s('E'), s('F'), s('G')], s('R'), s('S'), s('Q'))
  })
}

export function totalOf(rows: ReadonlyArray<{ prior: PeriodAmounts; current: PeriodAmounts }>): Totals {
  const add = (p: 'prior' | 'current') => amounts(
    sum(rows.map((r) => r[p].unadjusted)), sum(rows.map((r) => r[p].aje)), sum(rows.map((r) => r[p].rje)))
  return { prior: add('prior'), current: add('current') }
}

/** 逐分量 a − b（扣减行 / 净值） */
export function minusTotals(a: Totals, b: Totals): Totals {
  const sub = (p: 'prior' | 'current') => amounts(a[p].unadjusted - b[p].unadjusted, a[p].aje - b[p].aje, a[p].rje - b[p].rje)
  return { prior: sub('prior'), current: sub('current') }
}

/** 已存行键在前，明细里新出现的分类按出现顺序接在后面（去重） */
export function dynamicClasses(rows: ClassDetailRow[], storedKeys: readonly string[]): string[] {
  const out: string[] = []
  for (const key of [...storedKeys, ...rows.map((r) => r.cls)]) {
    if (key && !out.includes(key)) out.push(key)
  }
  return out
}

export function readStoredKeys(raw: string | null | undefined): string[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((k): k is string => typeof k === 'string') : []
  } catch {
    return []
  }
}

export interface Unclassified { count: number; endAudited: number; endUnadjusted: number; priorAudited: number }

export function unclassifiedOf(rows: ClassDetailRow[], labels: ReadonlySet<string>): Unclassified {
  const loose = rows.filter((r) => !labels.has(r.cls))
  return {
    count: loose.length,
    endAudited: sum(loose.map((r) => r.T)),
    endUnadjusted: sum(loose.map((r) => r.Q)),
    priorAudited: sum(loose.map((r) => r.H)),
  }
}

export function detailTotalOf(rows: ClassDetailRow[]) {
  return {
    endUnadjusted: sum(rows.map((r) => r.Q)), endAudited: sum(rows.map((r) => r.T)),
    priorUnadjusted: sum(rows.map((r) => r.E)), priorAudited: sum(rows.map((r) => r.H)),
  }
}

export const CLASS_TOLERANCE = 0.005

const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function looseReason(detailLabel: string, adjudicationLabel: string, what: string, u: Unclassified): string | null {
  if (u.count && (Math.abs(u.endAudited) >= CLASS_TOLERANCE || Math.abs(u.endUnadjusted) >= CLASS_TOLERANCE
    || Math.abs(u.priorAudited) >= CLASS_TOLERANCE)) {
    return `${detailLabel} 明细表有 ${u.count} 行${what}（期末审定合计 ${money(u.endAudited)}），未汇总进 ${adjudicationLabel} 审定表`
  }
  return null
}
