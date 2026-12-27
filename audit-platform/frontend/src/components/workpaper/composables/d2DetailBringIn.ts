/**
 * D2 审定表「带入调整」落到 D2-2 明细客户行（spec formula-hub-data-chain-closure §8.11）。
 *
 * D2-1 的调整列在明细表有行时按「信用风险组合方式」SUMIF D2-2 各行 AJE / RJE（`d2AdjudicationModel`），审定表自己的
 * 手工调整格不参与 ⇒ 原先弹窗把调整写进审定表分类行，明细有行时**带入后什么都没变**。现在明细有行就让人选客户行，
 * 写进该行的审计调整 / 重分类调整并按模板公式重算；明细没有行仍写审定表分类行（与原来一样）。
 *
 * 台账 `D2-adj-central-applied` 与后端 `formula_hub/d2_adjustment_bringin.py` 共用：后端自动带入分配无歧义的已审批调整
 * （记 `by: 'backend'`），弹窗手工带入记 `by: 'manual'`，台账里的分录组弹窗不再列出。
 */
import { readCentralAppliedGroupIds, recordManualCentralApplied } from './adjudicationCentralLedger'
import { recalcRow, type DetailRow } from './useD2Detail'
import { roundCents } from '@/utils/decimal'

export const D2_DETAIL_ITEM = 'D2-detail-rows'
export const D2_ADJ_CENTRAL_APPLIED_ITEM = 'D2-adj-central-applied'

function parseRows(raw: string | null | undefined): Record<string, any>[] {
  try {
    const rows = JSON.parse(raw || '[]')
    return Array.isArray(rows) ? rows.filter((r) => r && typeof r === 'object') : []
  } catch {
    return []
  }
}

const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : Number(v) || 0)

/** 带入目标：D2-2 有客户名的行（rowKey = 行 id）；明细没有行返回空数组（调用方改用审定表分类行）。 */
export function detailBringInRows(raw: string | null | undefined): Array<{ rowKey: string; name: string; aje: number; rje: number }> {
  return parseRows(raw)
    .filter((r) => String(r.rowId ?? '') && String(r.customerName ?? '').trim())
    .map((r) => ({ rowKey: String(r.rowId), name: String(r.customerName).trim(), aje: num(r.currentAje), rje: num(r.currentRje) }))
}

/** 把某客户行的 AJE / RJE 设成 `value` 并重算该行（期末审定 = 期末未审 + AJE + RJE）；找不到行原样返回。 */
export function setDetailAdjustment(raw: string | null | undefined, rowId: string, field: 'aje' | 'rje', value: number): string {
  const rows = parseRows(raw)
  const row = rows.find((r) => String(r.rowId) === rowId)
  if (!row) return raw || '[]'
  row[field === 'rje' ? 'currentRje' : 'currentAje'] = roundCents(value)
  recalcRow(row as DetailRow)
  return JSON.stringify(rows)
}

export function readD2CentralAppliedGroupIds(raw: string | null | undefined): string[] {
  return readCentralAppliedGroupIds(raw)
}

export function recordD2ManualCentralApplied(
  raw: string | null | undefined,
  groupIds: readonly string[],
  allocations: ReadonlyArray<{ rowKey: string; aje: number; rje: number }>,
): string {
  return recordManualCentralApplied(raw, groupIds, allocations)
}
