/**
 * formulaSurfacedRowView.ts — 公式管理「只读投影行」（D1 实例公式清单等 surfaced 条目）的展示判定
 *   （spec d1-formula-center-value-and-binding-closure design C7，R4.5 / R4.6 / R6.6 / R6.7 / R7.1~R7.3）
 *
 * 纯函数，无 Vue 依赖；`FormulaManagerDialog.vue` 只做模板绑定与调用。
 * 后端 `GET /api/workpapers/{wp}/formulas` 的 surfaced 条目可选字段：
 *   - single：`current_value` / `value_key` / `value_unit`（ratio / bool，缺省金额）
 *   - parts ：`current_values: [{label, value, value_key, unit}]`（无记录的段 value 为 null）
 *   - rows  ：`value_summary: {count, value_key_prefixes}`
 *   - 勾稽  ：`check_status: {ok, diff, at}`（ok 为 null 表示最近一次刷新没有勾稽结果）
 *   - `degraded` / `template_ref` / `instance_key`
 */
import { fmtAmount, parseServerTime } from '@/utils/formatters'

/** 值的显示单位：缺省 = 金额；ratio = 比率（显示百分比）；bool = 1/0 判定（显示是 / 否） */
export type SurfacedValueUnit = 'ratio' | 'bool'

export interface SurfacedValuePart {
  label?: string | null
  value?: number | string | boolean | null
  value_key?: string | null
  unit?: SurfacedValueUnit | string | null
}

export interface SurfacedCheckStatus {
  ok?: boolean | null
  diff?: number | null
  at?: string | null
}

export interface SurfacedRow {
  row_code?: string | null
  id?: string | null
  formula_category?: string | null
  current_value?: unknown
  value_key?: string | null
  value_unit?: SurfacedValueUnit | string | null
  current_values?: SurfacedValuePart[] | null
  value_summary?: { count?: number | null; value_key_prefixes?: string[] | null } | null
  check_status?: SurfacedCheckStatus | null
  degraded?: boolean | null
  template_ref?: string | null
  instance_key?: string | null
}

/** 公式执行结果（键 = row_code ‖ id），只用到 value */
export type FormulaResults = Record<string, { value?: number | null } | null | undefined>

export interface SurfacedDrillTarget { key?: string; prefixes?: string[] }

export interface SurfacedCheckBadge { type: 'success' | 'danger' | 'info'; text: string; at?: string }

export const SURFACED_DEGRADED_TAG = '未读到本底稿，显示通用公式'
export const SURFACED_REALTIME_HINT = '页面实时计算'
export const SURFACED_REALTIME_HINT_TITLE = '该勾稽在底稿页面打开时实时计算，请在对应表查看结果'

function resultValue(row: SurfacedRow, results: FormulaResults | null | undefined): number | null {
  const v = results?.[row.row_code || row.id || '']?.value
  return typeof v === 'number' ? v : null
}

function isBlank(v: unknown): boolean {
  return v == null || v === ''
}

/**
 * 已记录值的显示：
 * - 金额（缺省）：两位小数千分位，同「计算值」列；0 显示 0.00（已记录的 0 不等于「没有值」）
 * - ratio：百分比两位小数（0.0801 → 8.01%）
 * - bool：1 / true → 是，0 / false → 否；其他值按金额显示
 * 非数值原样。悬浮说明另取原值（surfacedValueTitle），不经本函数。
 */
function fmtRecorded(v: unknown, unit?: string | null): string {
  if (unit === 'bool') {
    if (v === true) return '是'
    if (v === false) return '否'
  }
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n)) return String(v)
  if (unit === 'bool' && (n === 1 || n === 0)) return n === 1 ? '是' : '否'
  if (unit === 'ratio') {
    const pct = (n * 100).toFixed(2)
    return `${pct === '-0.00' ? '0.00' : pct}%`
  }
  return fmtAmount(n, 2, true)
}

function recordedParts(row: SurfacedRow): SurfacedValuePart[] {
  return Array.isArray(row.current_values) ? row.current_values.filter(p => p && typeof p === 'object') : []
}

function rowCount(row: SurfacedRow): number {
  const n = row.value_summary?.count
  return typeof n === 'number' && n >= 1 ? n : 0
}

/**
 * 单值回退：执行结果没有数值、行带 `current_value` 时返回其格式化文本，否则 null。
 * （原 FormulaManagerDialog 内的同名函数，迁入本模块，执行结果改为显式传入。）
 */
export function surfacedCurrentValue(row: SurfacedRow | null | undefined, results?: FormulaResults | null): string | null {
  if (!row) return null
  if (resultValue(row, results) !== null) return null
  if (isBlank(row.current_value)) return null
  return fmtRecorded(row.current_value, row.value_unit)
}

export function surfacedCurrentValueTitle(row: SurfacedRow): string {
  return [`当前值 ${String(row.current_value)}`, row.value_key ? `值来源：${row.value_key}` : ''].filter(Boolean).join('；')
}

/**
 * 「计算值」列文本：执行结果有数值 → 执行结果；否则 current_value → current_values（各段以「 / 」拼接，
 * 无记录段显示「—」）→ value_summary（「N 行」）；都没有返回 null（列内显示「—」）。
 */
export function surfacedValueText(row: SurfacedRow | null | undefined, results?: FormulaResults | null): string | null {
  if (!row) return null
  const r = resultValue(row, results)
  if (r !== null) return fmtAmount(r)
  const single = surfacedCurrentValue(row, results)
  if (single !== null) return single
  const parts = recordedParts(row)
  if (parts.length) return parts.map(p => (isBlank(p.value) ? '—' : fmtRecorded(p.value, p.unit))).join(' / ')
  const count = rowCount(row)
  return count ? `${count} 行` : null
}

/** 「计算值」悬浮说明：值与值来源键，可下钻时提示点击 */
export function surfacedValueTitle(row: SurfacedRow): string {
  if (!isBlank(row.current_value)) return surfacedCurrentValueTitle(row)
  const parts = recordedParts(row)
  if (parts.length) {
    const lines = parts.map(p => `${p.label || '未命名段'}：${isBlank(p.value) ? '无记录' : String(p.value)}${p.value_key ? `（值来源：${p.value_key}）` : ''}`)
    return [...lines, '点击在「数据链路」查看这些值来源'].join('；')
  }
  const count = rowCount(row)
  if (count) {
    const prefixes = row.value_summary?.value_key_prefixes ?? []
    return [`共 ${count} 行有值来源记录`, prefixes.length ? `值来源键前缀：${prefixes.join('、')}` : '',
      '点击在「数据链路」查看逐行值来源'].filter(Boolean).join('；')
  }
  return ''
}

/** 点击计算值的下钻目标：单值 → 值来源键；多段 / 逐行 → 键前缀；没有可下钻的键返回 null */
export function surfacedDrillTarget(row: SurfacedRow | null | undefined): SurfacedDrillTarget | null {
  if (!row) return null
  if (!isBlank(row.current_value)) return row.value_key ? { key: row.value_key } : null
  const parts = recordedParts(row)
  if (parts.length) {
    const keys = [...new Set(parts.map(p => p.value_key).filter((k): k is string => !!k))]
    return keys.length ? { prefixes: keys } : null
  }
  if (rowCount(row)) {
    const prefixes = (row.value_summary?.value_key_prefixes ?? []).filter((p): p is string => !!p)
    return prefixes.length ? { prefixes } : null
  }
  return null
}

/** 本地时间 yyyy-MM-dd HH:mm；解析失败返回 null */
function fmtRunTime(at: string): string | null {
  const d = parseServerTime(at)
  if (Number.isNaN(d.getTime())) return null
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/** 勾稽徽标：一致 / 差异 X（带符号原值，两位小数千分位）/ 未刷新；at 为格式化后的运行完成时间 */
export function surfacedCheckBadge(row: SurfacedRow | null | undefined): SurfacedCheckBadge | null {
  const cs = row?.check_status
  if (!cs || typeof cs !== 'object') return null
  let badge: SurfacedCheckBadge
  if (cs.ok === true) badge = { type: 'success', text: '一致' }
  else if (cs.ok === false) badge = { type: 'danger', text: typeof cs.diff === 'number' ? `差异 ${fmtAmount(cs.diff, 2, true)}` : '差异' }
  else badge = { type: 'info', text: '未刷新' }
  const at = cs.at ? fmtRunTime(cs.at) : null
  return at ? { ...badge, at } : badge
}

/** 逻辑审核条目没有勾稽结果绑定时的提示 */
export function surfacedRealtimeHint(row: SurfacedRow | null | undefined): string | null {
  if (!row || row.formula_category !== 'logic_check') return null
  return row.check_status ? null : SURFACED_REALTIME_HINT
}

export function surfacedDegradedTag(row: SurfacedRow | null | undefined): string | null {
  return row?.degraded === true ? SURFACED_DEGRADED_TAG : null
}

export function surfacedTemplateTip(row: SurfacedRow | null | undefined): string | null {
  return row?.template_ref ? `模板单元格：${row.template_ref}` : null
}

/** 实例展开行（带 instance_key）缩进显示；instance_key 本身不显示 */
export function surfacedIndent(row: SurfacedRow | null | undefined): boolean {
  return !!row?.instance_key
}
