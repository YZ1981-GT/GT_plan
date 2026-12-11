/**
 * D3 附注「账龄超过1年的重要预收账款」行集（国企 / 上市共用，纯函数）。
 *
 * 源模板两张披露表的这一节逐格指向 D3-5「账龄1年以上的预收账款检查表」（国企 R12~R14、上市 R16~R18）：
 * 单位名称 / 期末余额 / 未偿还或未结转的原因 = D3-5 的 对方单位名称 / 期末余额 / 未结转或未偿还的原因。
 * （模板引用列整体错了一列、原因列是 `#REF!`，按 D3-5 表头取对应列。）
 *
 * 「重要」由审计员在 D3-5 里挑：D3-5 有行就只列 D3-5 的行；D3-5 还没填才回退 D3-2 明细派生的
 * 全部超 1 年客户（升级零回归，同 F1 的做法）。回退行的「原因」留空 —— 原来塞的是账龄段名，
 * 账龄不是未结转的原因。
 */
import { parseNum } from './useD3FormulaEngine'

export const D3_LONG_TERM_ITEM = 'D3-lt-rows'
/** 低于 1 分的超 1 年账龄按 0 算（浮点尾差不进披露） */
const CENT = 0.005

export interface D3LongTermSheetRow {
  customerName: string
  endBalance: number
  reason: string
}

export interface D3LongTermCrossRow {
  customerName?: string
  endAudited?: unknown
  overOneYear?: unknown
}

export interface D3LongTermDisclosureRow {
  rowId: string
  label: string
  endAmount: number
  priorAmount: number
  reason: string
  source: 'd3-5' | 'd3-2' | 'manual'
}

export function parseD3LongTermSheetRows(json: string | null | undefined): D3LongTermSheetRow[] {
  if (!json) return []
  let raw: unknown
  try { raw = JSON.parse(json) } catch { return [] }
  if (!Array.isArray(raw)) return []
  return raw
    .filter((r) => r && typeof r === 'object')
    .map((r: any) => ({
      customerName: String(r.customerName ?? '').trim(),
      endBalance: parseNum(r.endBalance),
      reason: String(r.reason ?? '').trim(),
    }))
    .filter((r) => r.customerName !== '')
}

export function buildD3LongTermDisclosureRows(input: {
  sheetRows: readonly D3LongTermSheetRow[]
  crossRows: readonly D3LongTermCrossRow[]
  dynamicRows: readonly { rowId: string; label: string; endAmount: number; priorAmount: number; reason?: string }[]
}): D3LongTermDisclosureRow[] {
  const { sheetRows, crossRows, dynamicRows } = input
  const sourced: D3LongTermDisclosureRow[] = sheetRows.length
    ? sheetRows.map((r, i) => ({
        // 「cs-」前缀 = 页面按取数行只读显示（D3TabDisclosure*.vue 按前缀判断）
        rowId: `cs-d35-${i}-${r.customerName}`, label: r.customerName, endAmount: r.endBalance,
        priorAmount: 0, reason: r.reason, source: 'd3-5' as const,
      }))
    : crossRows
        .filter((r) => r.overOneYear === undefined || parseNum(r.overOneYear) >= CENT)
        .map((r) => ({
          rowId: `cs-lt-${String(r.customerName ?? '')}`, label: String(r.customerName ?? ''),
          endAmount: parseNum(r.endAudited), priorAmount: 0, reason: '', source: 'd3-2' as const,
        }))
  const manual = dynamicRows.map((r) => ({
    rowId: r.rowId, label: r.label, endAmount: parseNum(r.endAmount), priorAmount: parseNum(r.priorAmount),
    reason: String(r.reason ?? ''), source: 'manual' as const,
  }))
  return [...sourced, ...manual]
}
