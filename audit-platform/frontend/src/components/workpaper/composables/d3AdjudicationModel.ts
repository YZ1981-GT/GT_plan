/**
 * D3 预收账款审定表 D3-1 模型（纯函数，单一来源）：审定表页（useD3Adjudication）、附注推送、公式管理来源记录都读这一份；
 * 后端 `formula_hub/d3_adjudication.py` 是它的移植，夹具 `backend/tests/fixtures/d3_adjudication_parity.json` 前后端对拍。
 *
 * 口径（权威模板 审定表D3-1，spec d3-d4-formula-hub-linkage §3.1）：
 * - 按性质：D3-2 有行时 期初 未审 / 调整 / 重分类 = SUMIF(E / F / G)，期末 调整 / 重分类 = SUMIF(R / S)，
 *   期末未审派生值 = SUMIF(Q 期末未审)；D3-2 没有行时取审定表手工格 `D3-adj-nature-{rowKey}-{field}`。
 *   🔴 原先期末未审取 SUMIF(T 期末审定) 再加审定表手工调整 ⇒ 调整双计；期初只能手工。
 * - 按账龄（项目账龄配置段）：期末审定派生值 = Σ 期末审定账龄[段]，期末调整 / 重分类 = 审定表手工格（拆分说明），
 *   期末未审派生值 = 审定派生 − 调整 − 重分类；期初：D3-2 有行时期初审定 = Σ 期初审定账龄[段]、期初未审 = 期初审定 −
 *   手工期初调整 − 手工期初重分类，没有行时全手工。
 * - 期末未审保留逐格四态（OO 覆盖的格显示覆盖值，`resolvePerCellDerivedState`）。
 */
import { parseNum } from './useD3FormulaEngine'
import { D3_NATURE_CATEGORIES } from './d3NatureCategories'
import { resolvePerCellDerivedState, type DerivedCellState } from './shared/dynamicAdjudicationRows'

export const D3_DETAIL_ITEM = 'D3-det-rows'
export const D3_TB_ANCHOR = 'D3-adj-trial-balance-amount'
/** 期初试算平衡表数（2203 年初余额），公式推送写入 */
export const D3_TB_ANCHOR_PRIOR = 'D3-adj-trial-balance-amount-prior'

/** 默认 THREE_YEAR 段 key → 旧 rowKey（保留已录手工格 `D3-adj-aging-{rowKey}-{field}`） */
export const D3_LEGACY_AGING_ROWKEY: Readonly<Record<string, string>> = Object.freeze({
  within1: 'within-1-year',
  y1to2: '1-to-2-years',
  y2to3: '2-to-3-years',
  over3: 'over-3-years',
})

export interface D3Segment { key: string; label: string }
export interface D3PeriodAmounts { unadjusted: number; aje: number; rje: number; audited: number }
export interface D3CellOverride { state: DerivedCellState; stored: number; snap: number; derived: number }

export interface D3ModelRow {
  section: 'nature' | 'aging'
  rowKey: string
  label: string
  prior: D3PeriodAmounts
  current: D3PeriodAmounts
  /** 期末未审的派生值（四态的 derived） */
  derivedCurrentUnadjusted: number
  /** 期末未审被覆盖（S2 / S4）时的四态信息 */
  override?: D3CellOverride
}

export interface D3ModelSection { rows: D3ModelRow[]; total: { prior: D3PeriodAmounts; current: D3PeriodAmounts } }

export interface D3AdjudicationModel {
  hasDetail: boolean
  nature: D3ModelSection
  aging: D3ModelSection
  /** 款项性质不在四类的明细行：不进任何性质行 */
  unclassified: { count: number; endAudited: number; endUnadjusted: number; priorAudited: number }
  /** 明细合计 − 各账龄段之和（期末审定 / 期初审定） */
  agingGap: { current: number; prior: number }
  detailTotal: { endUnadjusted: number; endAudited: number; priorUnadjusted: number; priorAudited: number }
}

type Getter = (itemId: string) => string | null | undefined

interface DetailRow {
  nature: string
  E: number; F: number; G: number; H: number
  Q: number; R: number; S: number; T: number
  agingPrior: Record<string, unknown>
  agingAudited: Record<string, unknown>
}

function parseArray(raw: string | null | undefined): Record<string, unknown>[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((r) => r && typeof r === 'object' && !Array.isArray(r)) : []
  } catch {
    return []
  }
}

const box = (v: unknown): Record<string, unknown> =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {}

export function readD3DetailRows(raw: string | null | undefined): DetailRow[] {
  return parseArray(raw).map((r: any) => ({
    nature: typeof r.nature === 'string' ? r.nature : '',
    E: parseNum(r.priorUnadjusted), F: parseNum(r.priorAdjustment), G: parseNum(r.priorReclass),
    H: parseNum(r.priorAudited),
    Q: parseNum(r.endUnadjusted), R: parseNum(r.endAje), S: parseNum(r.endRje), T: parseNum(r.endAudited),
    agingPrior: box(r.agingPrior), agingAudited: box(r.agingAudited),
  }))
}

export function d3CellItemId(section: 'nature' | 'aging', rowKey: string, field: string): string {
  return `D3-adj-${section}-${rowKey}-${field}`
}

export function d3AgingRowKey(segKey: string): string {
  return D3_LEGACY_AGING_ROWKEY[segKey] ?? segKey
}

const amounts = (unadjusted: number, aje: number, rje: number): D3PeriodAmounts =>
  ({ unadjusted, aje, rje, audited: unadjusted + aje + rje })

const sum = (values: number[]): number => values.reduce((s, v) => s + v, 0)

function cellOrNull(get: Getter, itemId: string): number | null {
  const raw = get(itemId)
  if (raw == null || raw === '') return null
  const n = Number(raw)
  return Number.isFinite(n) ? n : null
}

function buildRow(get: Getter, section: 'nature' | 'aging', rowKey: string, label: string,
  prior: [number, number, number], curAje: number, curRje: number, derived: number): D3ModelRow {
  const id = (f: string) => d3CellItemId(section, rowKey, f)
  const r = resolvePerCellDerivedState(cellOrNull(get, id('currentUnadjusted')), cellOrNull(get, `${id('currentUnadjusted')}-snap`), derived)
  return {
    section, rowKey, label,
    prior: amounts(...prior),
    current: amounts(r.display, curAje, curRje),
    derivedCurrentUnadjusted: derived,
    ...(r.state === 'S2' || r.state === 'S4'
      ? { override: { state: r.state, stored: r.stored ?? 0, snap: r.snap ?? 0, derived: r.derived } }
      : {}),
  }
}

function total(rows: D3ModelRow[]): D3ModelSection['total'] {
  const add = (p: 'prior' | 'current') => amounts(
    sum(rows.map((r) => r[p].unadjusted)), sum(rows.map((r) => r[p].aje)), sum(rows.map((r) => r[p].rje)))
  return { prior: add('prior'), current: add('current') }
}

export function readD3AdjudicationModel(get: Getter, segments: readonly D3Segment[]): D3AdjudicationModel {
  const rows = readD3DetailRows(get(D3_DETAIL_ITEM))
  const hasDetail = rows.length > 0
  const manual = (section: 'nature' | 'aging', rowKey: string, field: string) => parseNum(get(d3CellItemId(section, rowKey, field)))

  const natureRows = D3_NATURE_CATEGORIES.map(({ rowKey, label }) => {
    const mine = rows.filter((r) => r.nature === label)
    const pick = (field: 'E' | 'F' | 'G' | 'R' | 'S', manualField: string) =>
      hasDetail ? sum(mine.map((r) => r[field])) : manual('nature', rowKey, manualField)
    return buildRow(get, 'nature', rowKey, label,
      [pick('E', 'priorUnadjusted'), pick('F', 'priorAje'), pick('G', 'priorRje')],
      pick('R', 'currentAje'), pick('S', 'currentRje'),
      hasDetail ? sum(mine.map((r) => r.Q)) : 0)
  })

  const agingRows = segments.map((seg) => {
    const rowKey = d3AgingRowKey(seg.key)
    const curAje = manual('aging', rowKey, 'currentAje')
    const curRje = manual('aging', rowKey, 'currentRje')
    const priorAje = manual('aging', rowKey, 'priorAje')
    const priorRje = manual('aging', rowKey, 'priorRje')
    const audited = sum(rows.map((r) => parseNum(r.agingAudited[seg.key])))
    const priorAudited = sum(rows.map((r) => parseNum(r.agingPrior[seg.key])))
    const priorUnadj = hasDetail ? priorAudited - priorAje - priorRje : manual('aging', rowKey, 'priorUnadjusted')
    return buildRow(get, 'aging', rowKey, seg.label, [priorUnadj, priorAje, priorRje], curAje, curRje,
      hasDetail ? audited - curAje - curRje : 0)
  })

  const labels = new Set(D3_NATURE_CATEGORIES.map((c) => c.label))
  const loose = rows.filter((r) => !labels.has(r.nature))
  const segAudited = sum(segments.map((s) => sum(rows.map((r) => parseNum(r.agingAudited[s.key])))))
  const segPrior = sum(segments.map((s) => sum(rows.map((r) => parseNum(r.agingPrior[s.key])))))
  const detailTotal = {
    endUnadjusted: sum(rows.map((r) => r.Q)), endAudited: sum(rows.map((r) => r.T)),
    priorUnadjusted: sum(rows.map((r) => r.E)), priorAudited: sum(rows.map((r) => r.H)),
  }
  return {
    hasDetail,
    nature: { rows: natureRows, total: total(natureRows) },
    aging: { rows: agingRows, total: total(agingRows) },
    unclassified: {
      count: loose.length,
      endAudited: sum(loose.map((r) => r.T)),
      endUnadjusted: sum(loose.map((r) => r.Q)),
      priorAudited: sum(loose.map((r) => r.H)),
    },
    agingGap: hasDetail
      ? { current: detailTotal.endAudited - segAudited, prior: detailTotal.priorAudited - segPrior }
      : { current: 0, prior: 0 },
    detailTotal,
  }
}

const TOLERANCE = 0.005

/** 审定表模型不完整的原因（附注主表改取试算表、来源点名）；完整返回 null。 */
export function d3GapReason(model: D3AdjudicationModel): string | null {
  if (!model.hasDetail) return 'D3-2 明细表还没有行'
  const u = model.unclassified
  if (u.count && (Math.abs(u.endAudited) >= TOLERANCE || Math.abs(u.endUnadjusted) >= TOLERANCE
    || Math.abs(u.priorAudited) >= TOLERANCE)) {
    return `D3-2 明细表有 ${u.count} 行款项性质不在四类之内（期末审定合计 ${u.endAudited.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}），未汇总进 D3-1 审定表`
  }
  return null
}
