/**
 * D1-1 审定表「本期确认无业务（金额为 0）」标记（spec consol-note-d1-refresh-integrity D-2，需求 R1.5）。
 *
 * 审定表全零与「还没填」从金额上分不出来，由编制人显式勾选；不靠金额推断。
 * 存为 D1 底稿条目 `D1-1-zero-confirmed`，remark = `{"confirmed", "confirmedBy", "confirmedAt"}`，走宿主写入口（CAS）。
 * 后端读取：`d1_note_export_confirmation.d1_zero_confirmed`（导出前同期对照把 0 当已确认值；勾了却有金额出矛盾提示）。
 */
import type { D1AdjudicationTotals, D1ResponseMap } from './d1AdjudicationModel'
import type { ChecklistItem } from './useD1FormData'

export const D1_ZERO_CONFIRMED_KEY = 'D1-1-zero-confirmed'

export interface D1ZeroConfirmation {
  confirmed: boolean
  confirmedBy: string
  confirmedAt: string
}

export function readD1ZeroConfirmation(map: D1ResponseMap): D1ZeroConfirmation {
  const raw = map.get(D1_ZERO_CONFIRMED_KEY)?.remark
  let parsed: unknown = null
  try {
    parsed = typeof raw === 'string' && raw ? JSON.parse(raw) : null
  } catch {
    parsed = null
  }
  const obj = parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : {}
  return {
    confirmed: obj.confirmed === true,
    confirmedBy: typeof obj.confirmedBy === 'string' ? obj.confirmedBy : '',
    confirmedAt: typeof obj.confirmedAt === 'string' ? obj.confirmedAt : '',
  }
}

/** 勾选 / 取消都写一条（取消也留下操作人与时间）。 */
export function buildD1ZeroConfirmationItem(confirmed: boolean, by: string, at: string): ChecklistItem {
  return {
    item_id: D1_ZERO_CONFIRMED_KEY,
    conclusion: null,
    remark: JSON.stringify({ confirmed, confirmedBy: by, confirmedAt: at }),
  }
}

/** 审定表是否有金额：与后端口径一致 = hasData，或审定净值任一期非零（坏账只有调整时）。 */
export function d1AdjudicationHasAmounts(totals: D1AdjudicationTotals): boolean {
  if (totals.hasData) return true
  return Math.abs(totals.netTotal.currentAudited) >= 0.005 || Math.abs(totals.netTotal.priorAudited) >= 0.005
}
