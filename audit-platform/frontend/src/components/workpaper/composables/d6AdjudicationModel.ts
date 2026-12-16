/**
 * D6 合同资产审定表 D6-1 模型（纯函数，单一来源）：审定表页、附注推送、公式管理来源记录都读这一份；
 * 后端 `formula_hub/d6_adjudication.py` 是它的移植，夹具 `backend/tests/fixtures/d6_adjudication_parity.json` 前后端对拍。
 *
 * 口径（spec d5-d6-d7-formula-hub-linkage §5）：
 * - 一、原值：按 D6-2 合同类型分行（空记「其他」；顺序 = 已存行键 `D6-1-adj-block1-rowKeys` 后接明细新出现的类型）。
 *   有明细行的类型：期初 未审 / 调整 / 重分类、期末 调整 / 重分类 = D6-2 同类型之和，期末未审派生值 = 同类型期末未审之和
 *   （逐格四态）；没有明细行的类型（手工加的行）取审定表手工格。
 *   🔴 原先未审取 D6-2「审定」再加 D6-1 行上的调整 ⇒ 调整算两遍；打开页面时还把试算表叶子科目写进原值区手工格。
 * - 二、坏账准备：按 D6-3 计提方式分行（single / group，其余记 single），规则同上。
 * - 各区「减：列示于其他非流动资产」手工；区合计 = 小计 − 扣减。三、净值 = 原值 − 坏账（逐行按行键对齐、小计 / 合计按区相减）。
 * - 试算平衡表数 `D6-1-tb-amount`（推送锚点）。
 */
import {
  classCellId, classRows, detailTotalOf, manualClassRow, minusTotals, parseNum, readClassDetailRows,
  readStoredKeys, dynamicClasses, totalOf,
  type ClassModelRow, type ClassSpec, type Getter, type Totals,
} from './shared/classAdjudicationModel'

export const D6_DETAIL_ITEM = 'D6-2-rows'
export const D6_PROVISION_ITEM = 'D6-3-rows'
export const D6_TB_CURRENT = 'D6-1-tb-amount'
export const D6_BLOCK1_KEYS = 'D6-1-adj-block1-rowKeys'
export const D6_BLOCK2_KEYS = 'D6-1-adj-block2-rowKeys'
export const D6_PROVISION_LABELS: Readonly<Record<string, string>> = Object.freeze({
  single: '按单项评估计提', group: '按组合评估计提',
})

const COLUMNS = Object.freeze({
  E: 'priorUnadjusted', F: 'priorAje', G: 'priorRje', H: 'priorAudited',
  Q: 'endUnadjusted', R: 'endAje', S: 'endRje', T: 'endAudited',
} as const)

export const D6_GROSS_SPEC: ClassSpec = Object.freeze({
  detailItem: D6_DETAIL_ITEM, cellPrefix: 'D6-1-adj', classField: 'contractType', nameField: 'customerName',
  columns: COLUMNS, emptyClass: '其他', perClassManual: true,
})

export const D6_PROVISION_SPEC: ClassSpec = Object.freeze({
  detailItem: D6_PROVISION_ITEM, cellPrefix: 'D6-1-adj', classField: 'category', nameField: 'itemName',
  columns: COLUMNS, allowedClasses: Object.freeze(['single', 'group']), fallbackClass: 'single', perClassManual: true,
})

export interface D6Block {
  rows: ClassModelRow[]
  subtotal: Totals
  deduction: ClassModelRow
  total: Totals
}

export interface D6NetRow { rowKey: string; label: string; prior: ClassModelRow['prior']; current: ClassModelRow['current'] }

export interface D6AdjudicationModel {
  hasDetail: boolean
  hasProvisionDetail: boolean
  gross: D6Block
  provision: D6Block
  net: { rows: D6NetRow[]; subtotal: Totals; deduction: Totals; total: Totals }
  trialBalance: { current: number | null }
  detailTotal: ReturnType<typeof detailTotalOf>
  provisionTotal: ReturnType<typeof detailTotalOf>
}

export function d6CellItemId(block: 'block1' | 'block2', rowKey: string, field: string): string {
  return classCellId(D6_GROSS_SPEC, block, rowKey, field)
}

function block(get: Getter, spec: ClassSpec, section: 'block1' | 'block2', keysItem: string,
  label: (key: string) => string): { block: D6Block; rows: ReturnType<typeof readClassDetailRows> } {
  const rows = readClassDetailRows(spec, get(spec.detailItem))
  const keys = dynamicClasses(rows, readStoredKeys(get(keysItem)))
  const out = classRows(get, spec, rows, section, keys.map((k) => [k, label(k), k] as const))
  const subtotal = totalOf(out)
  const deduction = manualClassRow(get, spec, section, 'deduction', '减：列示于其他非流动资产的合同资产')
  return { block: { rows: out, subtotal, deduction, total: minusTotals(subtotal, totalOf([deduction])) }, rows }
}

const ZERO = { prior: { unadjusted: 0, aje: 0, rje: 0, audited: 0 }, current: { unadjusted: 0, aje: 0, rje: 0, audited: 0 } }

/**
 * @formula 期初审定 + 借方发生 − 贷方发生
 * @name 期末未审(借方科目)
 * @category 计算
 * @sheet D6-1
 * @id d6-1.end-unadjusted
 * @order 10
 * @source 借方科目期末未审，按合同类型取 D6-2 明细合计（readD6AdjudicationModel）
 * @owner useD6Adjudication
 *
 * @formula 未审 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet D6-1
 * @id d6-1.audited
 * @order 20
 * @source 各审定列，读审定表模型时现算（readD6AdjudicationModel）
 * @owner useD6Adjudication
 *
 * @formula 小计 − 减:列示于其他非流动资产的合同资产
 * @name 区块合计
 * @category 计算
 * @sheet D6-1
 * @id d6-1.block-total
 * @order 40
 * @source 各区块合计行，减列示于其他非流动资产的部分（readD6AdjudicationModel、minusTotals）
 * @owner useD6Adjudication
 *
 * @formula 合同资产原值 − 坏账准备
 * @name 净值
 * @category 计算
 * @sheet D6-1
 * @id d6-1.net-value-rows
 * @order 30
 * @source 三区块逐行净值 = 原值 − 坏账准备（readD6AdjudicationModel、minusTotals）
 * @owner useD6Adjudication
 *
 * @formula 按合同类型 SUM(D6-2 期末审定/期初审定)
 * @name 原值从 D6-2 聚合
 * @category 取数
 * @sheet D6-1
 * @id d6-1.original-value-aggregation
 * @order 60
 * @source 原值区块按合同类型取 D6-2 明细期末 / 期初审定汇总（readD6AdjudicationModel、classRows）
 * @owner useD6Adjudication
 *
 * @formula 按分类 SUM(D6-3 期末审定/期初审定)
 * @name 坏账准备从 D6-3 聚合
 * @category 取数
 * @sheet D6-1
 * @id d6-1.impairment-aggregation
 * @order 70
 * @source 坏账准备区块按计提方式取 D6-3 明细期末 / 期初审定汇总（readD6AdjudicationModel、classRows）
 * @owner useD6Adjudication
 */
export function readD6AdjudicationModel(get: Getter): D6AdjudicationModel {
  const g = block(get, D6_GROSS_SPEC, 'block1', D6_BLOCK1_KEYS, (k) => k)
  const p = block(get, D6_PROVISION_SPEC, 'block2', D6_BLOCK2_KEYS, (k) => D6_PROVISION_LABELS[k] ?? k)
  const keys: string[] = []
  for (const r of [...g.block.rows, ...p.block.rows]) if (!keys.includes(r.rowKey)) keys.push(r.rowKey)
  const netRows = keys.map((rowKey) => {
    const a = g.block.rows.find((r) => r.rowKey === rowKey) ?? ZERO
    const b = p.block.rows.find((r) => r.rowKey === rowKey) ?? ZERO
    const label = g.block.rows.find((r) => r.rowKey === rowKey)?.label
      ?? p.block.rows.find((r) => r.rowKey === rowKey)?.label ?? rowKey
    return { rowKey, label, ...minusTotals(a, b) }
  })
  const tb = get(D6_TB_CURRENT)
  return {
    hasDetail: g.rows.length > 0,
    hasProvisionDetail: p.rows.length > 0,
    gross: g.block,
    provision: p.block,
    net: {
      rows: netRows,
      subtotal: minusTotals(g.block.subtotal, p.block.subtotal),
      deduction: minusTotals(totalOf([g.block.deduction]), totalOf([p.block.deduction])),
      total: minusTotals(g.block.total, p.block.total),
    },
    trialBalance: { current: tb == null || String(tb).trim() === '' ? null : parseNum(tb) },
    detailTotal: detailTotalOf(g.rows),
    provisionTotal: detailTotalOf(p.rows),
  }
}

/** 审定表模型不完整的原因；完整返回 null。 */
export function d6GapReason(model: D6AdjudicationModel): string | null {
  return model.hasDetail ? null : 'D6-2 明细表还没有行'
}
