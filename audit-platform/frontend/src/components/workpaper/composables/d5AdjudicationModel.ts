/**
 * D5 应收款项融资审定表 D5-1 模型（纯函数，单一来源）：审定表页、披露表、公式管理来源记录都读这一份；
 * 后端 `formula_hub/d5_adjudication.py` 是它的移植，夹具 `backend/tests/fixtures/d5_adjudication_parity.json` 前后端对拍。
 *
 * 口径（权威模板 审定表D5，spec d5-d6-d7-formula-hub-linkage §4）：
 * - 应收票据 / 应收账款：D5-2 有行时 期初 未审 / 调整 / 重分类 = SUMIF(C / D / E)，期末 调整 / 重分类 = SUMIF(M / N)，
 *   期末未审派生值 = SUMIF(L 期末未审余额，含被审计单位重分类)；D5-2 没有行时取审定表手工格。
 *   🔴 原先期末未审取 SUMIF(O 期末审定) 再加 D5-3 调整合计（同一笔调整还同时加到两行）+ 会话累加 ⇒ 调整算两遍以上。
 * - 减：其他综合收益-公允价值变动：期末未审派生 = 小计期末审定 − D5-4 公允价值合计（D5-4 没有行时手工），其余手工。
 * - 公允价值合计 = 小计 − OCI 变动；试算平衡表数 期末 `D5-1-tb-amount` / 期初 `D5-1-adj-trial-balance-priorUnadjusted`
 *   （公式推送锚点 TB('1124')，§9 G4）。
 */
import {
  buildClassRow, classCellId, classRows, detailTotalOf, looseReason, manualClassRow, minusTotals, parseNum,
  parseRows, readClassDetailRows, sum, totalOf, unclassifiedOf,
  type ClassModelRow, type ClassSpec, type Getter, type Totals, type Unclassified,
} from './shared/classAdjudicationModel'

export const D5_DETAIL_ITEM = 'D5-2-rows'
export const D5_FAIR_VALUE_ITEM = 'D5-4-rows'
export const D5_TB_CURRENT = 'D5-1-tb-amount'
export const D5_TB_PRIOR = 'D5-1-adj-trial-balance-priorUnadjusted'
export const D5_OCI_KEY = 'oci-change'

export const D5_CATEGORY_ROWS: ReadonlyArray<readonly [string, string]> = Object.freeze([
  ['notes-receivable', '应收票据'],
  ['accounts-receivable', '应收账款'],
] as const)

export const D5_SPEC: ClassSpec = Object.freeze({
  detailItem: D5_DETAIL_ITEM,
  cellPrefix: 'D5-1-adj',
  classField: 'category',
  nameField: 'itemName',
  columns: Object.freeze({
    E: 'priorUnadjusted', F: 'priorAje', G: 'priorRje', H: 'priorAudited',
    Q: 'endUnadjusted', R: 'endAje', S: 'endRje', T: 'endAudited',
  }),
})

export interface D5AdjudicationModel {
  hasDetail: boolean
  rows: ClassModelRow[]
  subtotal: Totals
  oci: ClassModelRow
  fairValueTotal: Totals
  /** D5-4 公允价值合计（期末）；D5-4 没有行为 null */
  fairValue: number | null
  trialBalance: { current: number | null; prior: number | null }
  unclassified: Unclassified
  detailTotal: ReturnType<typeof detailTotalOf>
}

export function d5CellItemId(rowKey: string, field: string): string {
  return classCellId(D5_SPEC, '', rowKey, field)
}

function numOrNull(raw: string | null | undefined): number | null {
  if (raw == null || String(raw).trim() === '') return null
  return parseNum(raw)
}

/**
 * @formula 未审 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet D5-1
 * @id d5-1.audited
 * @order 10
 * @source 各行审定金额，读审定表模型时现算（readD5AdjudicationModel）
 * @owner useD5Adjudication
 *
 * @formula 小计 − 减:OCI 公允价值变动
 * @name 公允价值合计
 * @category 计算
 * @sheet D5-1
 * @id d5-1.fair-value-total
 * @order 40
 * @source D5 特殊审定表结构：小计扣减其他综合收益变动（readD5AdjudicationModel、minusTotals）
 * @owner useD5Adjudication
 *
 * @formula 按类别(应收票据/应收账款) SUM(D5-2 期末审定/期初审定)
 * @name 按类别从 D5-2 聚合
 * @category 取数
 * @sheet D5-1
 * @id d5-1.category-aggregation
 * @order 20
 * @source 审定表按类别取 D5-2 明细期末 / 期初审定汇总（readD5AdjudicationModel、classRows）
 * @owner useD5Adjudication
 */
export function readD5AdjudicationModel(get: Getter): D5AdjudicationModel {
  const rows = readClassDetailRows(D5_SPEC, get(D5_DETAIL_ITEM))
  const classRowsOut = classRows(get, D5_SPEC, rows, '', D5_CATEGORY_ROWS.map(([k, l]) => [k, l, l] as const))
  const subtotal = totalOf(classRowsOut)
  const fvRows = parseRows(get(D5_FAIR_VALUE_ITEM))
  const fairValue = fvRows.length ? sum(fvRows.map((r) => parseNum(r.fairValue))) : null
  // 公允价值变动只按 D5-4 测算了的项目计：Σ(票面金额 − 公允价值)；D5-4 没列的明细按账面计量、没有变动。
  // 🔴 原先 = 小计期末审定 − D5-4 公允价值合计，要求 D5-4 覆盖两类全部明细；「从 D5-2 导入」只导应收票据，
  //    没测算的明细余额会整笔被当成变动扣掉（2026-12-16 公式中心推广批 1 发现）。
  const fairValueChange = fvRows.length
    ? sum(fvRows.map((r) => parseNum(r.faceValue) - parseNum(r.fairValue)))
    : null
  const m = (f: string) => parseNum(get(d5CellItemId(D5_OCI_KEY, f)))
  const ociLabel = '减：其他综合收益-公允价值变动'
  const oci = fairValueChange === null
    ? manualClassRow(get, D5_SPEC, '', D5_OCI_KEY, ociLabel)
    : buildClassRow(get, D5_SPEC, '', D5_OCI_KEY, ociLabel, [m('priorUnadjusted'), m('priorAje'), m('priorRje')],
      m('currentAje'), m('currentRje'), fairValueChange)
  return {
    hasDetail: rows.length > 0,
    rows: classRowsOut,
    subtotal,
    oci,
    fairValueTotal: minusTotals(subtotal, totalOf([oci])),
    fairValue,
    trialBalance: { current: numOrNull(get(D5_TB_CURRENT)), prior: numOrNull(get(D5_TB_PRIOR)) },
    unclassified: unclassifiedOf(rows, new Set(D5_CATEGORY_ROWS.map(([, l]) => l))),
    detailTotal: detailTotalOf(rows),
  }
}

/** 审定表模型不完整的原因；完整返回 null。 */
export function d5GapReason(model: D5AdjudicationModel): string | null {
  if (!model.hasDetail) return 'D5-2 明细表还没有行'
  return looseReason('D5-2', 'D5-1', '类别不是应收票据 / 应收账款', model.unclassified)
}
