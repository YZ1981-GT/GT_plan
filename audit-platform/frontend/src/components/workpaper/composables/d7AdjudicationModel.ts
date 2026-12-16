/**
 * D7 合同负债审定表 D7-1 模型（纯函数，单一来源）：审定表页、披露表、附注推送、公式管理来源记录都读这一份；
 * 后端 `formula_hub/d7_adjudication.py` 是它的移植，夹具 `backend/tests/fixtures/d7_adjudication_parity.json` 前后端对拍。
 *
 * 口径（spec d5-d6-d7-formula-hub-linkage §3，与 D3 同构）：
 * - 按性质（四类固定行）：D7-2 有行时 期初 未审 / 调整 / 重分类 = SUMIF(E / F / G)，期末 调整 / 重分类 = SUMIF(R / S)，
 *   期末未审派生值 = SUMIF(Q 期末未审余额)；D7-2 没有行时取审定表手工格。「减：计入其他非流动负债」手工。
 *   🔴 原先未审取 D7-2「期末审定」、调整取 D7-3 汇总表（借方当 AJE、贷方当 RJE）⇒ 调整算两遍。
 * - 按账龄（项目账龄配置段）：期末审定派生 = Σ 期末审定账龄[段]，期末调整 / 重分类 = 审定表手工格（拆分说明），
 *   期末未审派生 = 审定派生 − 调整 − 重分类；期初：D7-2 有行时期初审定 = Σ 期初审定账龄[段]、期初未审 = 期初审定 −
 *   手工期初调整 − 手工期初重分类，没有行时全手工。
 */
import {
  buildClassRow, classCellId, classRows, detailTotalOf, looseReason, manualClassRow, minusTotals, parseNum,
  readClassDetailRows, sum, totalOf, unclassifiedOf,
  type ClassModelRow, type ClassSpec, type Getter, type Totals, type Unclassified,
} from './shared/classAdjudicationModel'

export const D7_DETAIL_ITEM = 'D7-2-rows'
export const D7_TB_CURRENT = 'D7-1-adj-aging-trial-balance-currentAudited'
export const D7_TB_PRIOR = 'D7-1-adj-aging-trial-balance-priorAudited'
export const D7_DEDUCTION_KEY = 'non-current-deduction'

export const D7_NATURE_ROWS: ReadonlyArray<readonly [string, string]> = Object.freeze([
  ['revenue', '预收货款'],
  ['development', '开发项目预收款'],
  ['engineering', '预收工程款'],
  ['other', '其他'],
] as const)

/** 默认 THREE_YEAR 段 key → 旧 rowKey（保留已录手工格 `D7-1-adj-aging-{rowKey}-{field}`） */
export const D7_LEGACY_AGING_ROWKEY: Readonly<Record<string, string>> = Object.freeze({
  within1: 'within-1-year',
  y1to2: '1-to-2-years',
  y2to3: '2-to-3-years',
  over3: 'over-3-years',
})

export const D7_SPEC: ClassSpec = Object.freeze({
  detailItem: D7_DETAIL_ITEM,
  cellPrefix: 'D7-1-adj',
  classField: 'natureType',
  nameField: 'companyName',
  columns: Object.freeze({
    E: 'priorUnadjusted', F: 'priorAje', G: 'priorRje', H: 'priorAudited',
    Q: 'endUnadjusted', R: 'endAje', S: 'endRje', T: 'endAudited',
  }),
})

export interface D7Segment { key: string; label: string }

export interface D7AdjudicationModel {
  hasDetail: boolean
  nature: { rows: ClassModelRow[]; subtotal: Totals; deduction: ClassModelRow; total: Totals }
  aging: { rows: ClassModelRow[]; total: Totals }
  /** 试算平衡表数（期末取推送锚点，期初手工）；没有值为 null */
  trialBalance: { current: number | null; prior: number | null }
  unclassified: Unclassified
  /** 明细合计 − 各账龄段之和（期末审定 / 期初审定） */
  agingGap: { current: number; prior: number }
  detailTotal: ReturnType<typeof detailTotalOf>
}

export function d7AgingRowKey(segKey: string): string {
  return D7_LEGACY_AGING_ROWKEY[segKey] ?? segKey
}

export function d7CellItemId(section: 'nature' | 'aging', rowKey: string, field: string): string {
  return classCellId(D7_SPEC, section, rowKey, field)
}

const box = (v: unknown): Record<string, unknown> =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {}

function numOrNull(raw: string | null | undefined): number | null {
  if (raw == null || String(raw).trim() === '') return null
  return parseNum(raw)
}

/**
 * @formula 未审 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet D7-1
 * @id d7-1.audited
 * @order 10
 * @source 各行审定金额，读审定表模型时现算（readD7AdjudicationModel）
 * @owner useD7Adjudication
 *
 * @formula 小计 − 计入其他非流动负债的合同负债
 * @name 合同负债合计
 * @category 计算
 * @sheet D7-1
 * @id d7-1.contract-liability-total
 * @order 30
 * @source 按性质区块小计扣减计入其他非流动负债的部分（readD7AdjudicationModel、minusTotals）
 * @owner useD7Adjudication
 *
 * @formula 各性质 / 账龄区块的 AJE / RJE = 同组 D7-2 明细行 AJE / RJE 之和
 * @name 调整取自 D7-2 明细
 * @category 取数
 * @sheet D7-1
 * @id d7-1.adjustment-from-detail
 * @order 80
 * @source 审定表各区块调整随 D7-2 明细聚合；已审批 2205 调整由后端统一刷新带入 D7-2 明细（readD7AdjudicationModel、d7_adjustment_bringin）
 * @owner useD7Adjudication
 */
export function readD7AdjudicationModel(get: Getter, segments: readonly D7Segment[]): D7AdjudicationModel {
  const rows = readClassDetailRows(D7_SPEC, get(D7_DETAIL_ITEM))
  const hasDetail = rows.length > 0
  const manual = (rowKey: string, field: string) => parseNum(get(d7CellItemId('aging', rowKey, field)))

  const natureRows = classRows(get, D7_SPEC, rows, 'nature', D7_NATURE_ROWS.map(([k, l]) => [k, l, l] as const))
  const subtotal = totalOf(natureRows)
  const deduction = manualClassRow(get, D7_SPEC, 'nature', D7_DEDUCTION_KEY, '减：计入其他非流动负债的合同负债')

  const segSum = (b: 'agingAudited' | 'agingPrior', key: string) => sum(rows.map((r) => parseNum(box(r.raw[b])[key])))
  const agingRows = segments.map((seg) => {
    const rk = d7AgingRowKey(seg.key)
    const curAje = manual(rk, 'currentAje')
    const curRje = manual(rk, 'currentRje')
    const priorAje = manual(rk, 'priorAje')
    const priorRje = manual(rk, 'priorRje')
    const audited = segSum('agingAudited', seg.key)
    const priorUnadj = hasDetail ? segSum('agingPrior', seg.key) - priorAje - priorRje : manual(rk, 'priorUnadjusted')
    return buildClassRow(get, D7_SPEC, 'aging', rk, seg.label, [priorUnadj, priorAje, priorRje], curAje, curRje,
      hasDetail ? audited - curAje - curRje : 0)
  })

  const detailTotal = detailTotalOf(rows)
  const segAudited = sum(segments.map((s) => segSum('agingAudited', s.key)))
  const segPrior = sum(segments.map((s) => segSum('agingPrior', s.key)))
  return {
    hasDetail,
    nature: { rows: natureRows, subtotal, deduction, total: minusTotals(subtotal, totalOf([deduction])) },
    aging: { rows: agingRows, total: totalOf(agingRows) },
    trialBalance: { current: numOrNull(get(D7_TB_CURRENT)), prior: numOrNull(get(D7_TB_PRIOR)) },
    unclassified: unclassifiedOf(rows, new Set(D7_NATURE_ROWS.map(([, l]) => l))),
    agingGap: hasDetail
      ? { current: detailTotal.endAudited - segAudited, prior: detailTotal.priorAudited - segPrior }
      : { current: 0, prior: 0 },
    detailTotal,
  }
}

/** 审定表模型不完整的原因（附注主表改取试算表、来源点名）；完整返回 null。 */
export function d7GapReason(model: D7AdjudicationModel): string | null {
  if (!model.hasDetail) return 'D7-2 明细表还没有行'
  return looseReason('D7-2', 'D7-1', '款项性质不在四类之内', model.unclassified)
}
