/**
 * D4 营业收入审定表 D4-1 派生行口径（纯函数，单一来源）：审定表页（useD4Adjudication 派生行）、附注主表推送、公式管理
 * 来源记录都读这一份；后端 `formula_hub/d4_adjudication.py` 是它的移植，夹具
 * `backend/tests/fixtures/d4_adjudication_parity.json` 前后端对拍（spec d3-d4-formula-hub-linkage §4.1）。
 *
 * 口径（权威模板 D4-2 / D4-3）：
 * - 主营（D4-2 按 `product` 归并）：本期未审 = Σ 1~12 月（N），本期审计调整 = O `auditAdjustment`，
 *   上期未审 = Q `priorUnadjusted`，上期审计调整 = R `priorAdjustment`；
 * - 其他业务（D4-3 按 `item` 归并）：本期未审 / 账项调整 = `currentUnadjusted` / `currentAdjustment`，上期同理。
 *
 * 🔴 原先派生行本期未审 = 月份之和 + 审计调整（= D4-2 审定数 P），D4-1 再加一遍行上的 AJE ⇒ 调整双计；
 *    上期同样取了 Q + R。重分类调整 D4-2 / D4-3 没有列，仍在 D4-1 行上手工录入。
 */
import { parseNum } from './useD4FormulaEngine'

export const D4_MAIN_DETAIL_ITEM = 'D4-2-rows'
export const D4_OTHER_DETAIL_ITEM = 'D4-3-rows'
export const D4_UNNAMED = '未命名'

export interface D4DetailAmounts {
  currentUnadjusted: number
  currentAje: number
  priorUnadjusted: number
  priorAje: number
}

export interface D4DetailGroup extends D4DetailAmounts { label: string; rows: number }

export interface D4DetailAggregates {
  main: D4DetailGroup[]
  other: D4DetailGroup[]
  /** 两张明细合计（审定 = 未审 + 审计调整） */
  total: { main: D4DetailAmounts & { currentAudited: number; priorAudited: number }; other: D4DetailAmounts & { currentAudited: number; priorAudited: number } }
  hasDetail: boolean
  /** 没填产品 / 项目的明细行数（归并到「未命名」） */
  unnamed: { main: number; other: number }
}

type Getter = (itemId: string) => string | null | undefined

function parseArray(raw: string | null | undefined): Record<string, unknown>[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((r) => r && typeof r === 'object' && !Array.isArray(r)) : []
  } catch {
    return []
  }
}

const zero = (): D4DetailAmounts => ({ currentUnadjusted: 0, currentAje: 0, priorUnadjusted: 0, priorAje: 0 })

function group(rows: Record<string, unknown>[], nameField: 'product' | 'item',
  amounts: (r: any) => D4DetailAmounts): { groups: D4DetailGroup[]; unnamed: number } {
  const byName = new Map<string, D4DetailGroup>()
  let unnamed = 0
  for (const r of rows) {
    const raw = (r as any)[nameField]
    const name = typeof raw === 'string' && raw ? raw : D4_UNNAMED
    if (name === D4_UNNAMED) unnamed += 1
    const g = byName.get(name) ?? { label: name, rows: 0, ...zero() }
    const a = amounts(r)
    g.currentUnadjusted += a.currentUnadjusted
    g.currentAje += a.currentAje
    g.priorUnadjusted += a.priorUnadjusted
    g.priorAje += a.priorAje
    g.rows += 1
    byName.set(name, g)
  }
  return { groups: [...byName.values()], unnamed }
}

function sumGroups(groups: D4DetailGroup[]) {
  const t = zero()
  for (const g of groups) {
    t.currentUnadjusted += g.currentUnadjusted
    t.currentAje += g.currentAje
    t.priorUnadjusted += g.priorUnadjusted
    t.priorAje += g.priorAje
  }
  return { ...t, currentAudited: t.currentUnadjusted + t.currentAje, priorAudited: t.priorUnadjusted + t.priorAje }
}

export function readD4DetailAggregates(get: Getter): D4DetailAggregates {
  const mainRows = parseArray(get(D4_MAIN_DETAIL_ITEM))
  const otherRows = parseArray(get(D4_OTHER_DETAIL_ITEM))
  const main = group(mainRows, 'product', (r) => ({
    currentUnadjusted: (Array.isArray(r.months) ? r.months.map(parseNum) : []).reduce((s: number, v: number) => s + v, 0),
    currentAje: parseNum(r.auditAdjustment),
    priorUnadjusted: parseNum(r.priorUnadjusted),
    priorAje: parseNum(r.priorAdjustment),
  }))
  const other = group(otherRows, 'item', (r) => ({
    currentUnadjusted: parseNum(r.currentUnadjusted),
    currentAje: parseNum(r.currentAdjustment),
    priorUnadjusted: parseNum(r.priorUnadjusted),
    priorAje: parseNum(r.priorAdjustment),
  }))
  return {
    main: main.groups,
    other: other.groups,
    total: { main: sumGroups(main.groups), other: sumGroups(other.groups) },
    hasDetail: mainRows.length > 0 || otherRows.length > 0,
    unnamed: { main: main.unnamed, other: other.unnamed },
  }
}
