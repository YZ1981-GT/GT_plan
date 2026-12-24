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
import { isReadonlyProjectionRow } from './formulaRowKind'

/** 值的显示单位：缺省 = 金额；ratio = 比率（显示百分比）；bool = 1/0 判定（显示是 / 否）；count = 笔数（整数千分位） */
export type SurfacedValueUnit = 'ratio' | 'bool' | 'count'

export interface SurfacedValuePart {
  label?: string | null
  value?: number | string | boolean | null
  value_key?: string | null
  unit?: SurfacedValueUnit | string | null
}

export interface SurfacedCheckStatus {
  status?: 'not_executed' | string | null
  ok?: boolean | null
  diff?: number | null
  at?: string | null
  reason_code?: string | null
  reason?: string | null
  message?: string | null
}

export interface SurfacedSourceHealth {
  status?: 'fresh' | 'stale' | 'missing' | 'invalid' | 'no_source' | 'unknown' | string | null
  text?: string | null
  reason?: string | null
  expected_count?: number | null
  actual_count?: number | null
  invalid_row_count?: number | null
  source_updated_at?: string | null
  provenance_updated_at?: string | null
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
  source_health?: SurfacedSourceHealth | null
  degraded?: boolean | null
  template_ref?: string | null
  instance_key?: string | null
  readonly?: boolean | null
  formula_description?: string | null
  formula_source?: string | null
  /** 推送独占行的推送规则编号：说明列不显示，只放悬浮 */
  push_rule_id?: string | null
  /** 后端对「没有值」条目的说明（为什么没有值 / 去哪改）；有值时后端不带 */
  value_hint?: SurfacedValueHint | null
}

export interface SurfacedValueHint { text?: string | null; title?: string | null; warn?: boolean | null }

/** 公式执行结果（键 = row_code ‖ id），只用到 value */
export type FormulaResults = Record<string, { value?: number | null } | null | undefined>

export interface SurfacedDrillTarget { key?: string; prefixes?: string[] }

export interface SurfacedCheckBadge { type: 'success' | 'danger' | 'info'; text: string; at?: string; detail?: string }
export interface SurfacedSourceHealthView { type: 'success' | 'info' | 'warning' | 'error'; title: string; detail: string }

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
 * - count：整数千分位、不带小数（3 → 3，1234 → 1,234）；非整数不截断，按金额显示
 * 非数值原样。悬浮说明另取原值（surfacedValueTitle），不经本函数。
 */
export function fmtRecorded(v: unknown, unit?: string | null): string {
  if (unit === 'bool') {
    if (v === true) return '是'
    if (v === false) return '否'
  }
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n)) return String(v)
  if (unit === 'bool' && (n === 1 || n === 0)) return n === 1 ? '是' : '否'
  if (unit === 'count' && Number.isInteger(n)) return fmtAmount(n === 0 ? 0 : n, 0, true)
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

/**
 * 勾稽徽标：一致 / 差异 X（带符号原值，两位小数千分位）/ 未刷新；at 为格式化后的运行完成时间。
 * 判定型勾稽（diff 为 null，只有是否一致）不一致时显示「不一致」，不显示差额。
 */
export function surfacedCheckBadge(row: SurfacedRow | null | undefined): SurfacedCheckBadge | null {
  const cs = row?.check_status
  if (!cs || typeof cs !== 'object') return null
  let badge: SurfacedCheckBadge
  if (cs.status === 'not_executed') {
    badge = { type: 'info', text: '数据不足', detail: cs.reason || cs.message || '当前数据不足，暂不能执行该项核对' }
  } else if (cs.ok === true) badge = { type: 'success', text: '一致' }
  else if (cs.ok === false) badge = { type: 'danger', text: typeof cs.diff === 'number' ? `差异 ${fmtAmount(cs.diff, 2, true)}` : '不一致' }
  else badge = { type: 'info', text: '未刷新' }
  const at = cs.at ? fmtRunTime(cs.at) : null
  return at ? { ...badge, at } : badge
}

/** 同一科目的 surfaced 行携带同一 health，只显示一次。 */
export function surfacedSourceHealth(rows: SurfacedRow[]): SurfacedSourceHealthView | null {
  const health = rows.find(row => row?.source_health)?.source_health
  if (!health || typeof health !== 'object' || !health.text) return null
  const type: SurfacedSourceHealthView['type'] = health.status === 'fresh' ? 'success'
    : health.status === 'no_source' ? 'info'
      : health.status === 'invalid' || health.status === 'unknown' ? 'error' : 'warning'
  return { type, title: health.text, detail: health.reason || '未提供具体原因' }
}

/** 逻辑审核条目没有勾稽结果绑定时的提示 */
export function surfacedRealtimeHint(row: SurfacedRow | null | undefined): string | null {
  if (!row || row.formula_category !== 'logic_check') return null
  return row.check_status ? null : SURFACED_REALTIME_HINT
}

/** 「页面实时计算」标签悬浮：后端给了不出值的具体理由就用理由，否则用通用说明 */
export function surfacedRealtimeHintTitle(row: SurfacedRow | null | undefined): string {
  return row?.value_hint?.title || SURFACED_REALTIME_HINT_TITLE
}

/**
 * 「计算值」列没有任何值时的说明（后端 `value_hint`）：如「无记录」「页面计算」「2 行未识别」。
 * 有值（执行结果 / 已记录值）时返回 null；逻辑审核行不在值列显示（由「页面实时计算」标签与勾稽徽标表达）。
 */
export function surfacedValueHint(row: SurfacedRow | null | undefined, results?: FormulaResults | null): SurfacedValueHint | null {
  if (!row || row.formula_category === 'logic_check') return null
  const hint = row.value_hint
  if (!hint || typeof hint !== 'object' || !hint.text) return null
  return surfacedValueText(row, results) === null ? hint : null
}

export function surfacedDegradedTag(row: SurfacedRow | null | undefined): string | null {
  return row?.degraded === true ? SURFACED_DEGRADED_TAG : null
}

export function surfacedTemplateTip(row: SurfacedRow | null | undefined): string | null {
  return row?.template_ref ? `模板单元格：${row.template_ref}` : null
}

// ── 说明列 / 来源列（spec formula-center-generalization-and-coverage C11，R11.1~R11.3） ──
// 元数据与静态目录的文字不改；只在显示时把结尾的代码标识符挪进悬浮提示。

const ASCII_IDENT_RE = /^[A-Za-z_$][A-Za-z0-9_$]*$/
/** 结尾的全角括号段（括号内不再含括号） */
const TRAILING_PAREN_RE = /（([^（）]*)）$/
/** 括号内标识符之间的分隔：顿号 / 全角或半角逗号 / 斜杠（元数据里三种都有） */
const SYMBOL_SEP_RE = /[、，,/]/

/** 按分隔拆段；每段都是 ASCII 标识符才返回标识符列表，否则 null */
function identifierList(inner: string, sep: RegExp): string[] | null {
  const parts = inner.split(sep).map(s => s.trim())
  return parts.length && parts.every(p => ASCII_IDENT_RE.test(p)) ? parts : null
}

/**
 * 拆出说明结尾的「（A）」「（A、B）」「（A，B）」「（A / B）」：括号内每段都是 ASCII 标识符才拆，
 * 否则原样返回、symbols 为空（如「（经 readX 合并）」含中文，不拆）。
 */
export function splitDescription(text: string): { text: string; symbols: string[] } {
  const src = typeof text === 'string' ? text : ''
  const m = TRAILING_PAREN_RE.exec(src)
  const symbols = m ? identifierList(m[1], SYMBOL_SEP_RE) : null
  return m && symbols ? { text: src.slice(0, m.index), symbols } : { text: src, symbols: [] }
}

function descriptionOf(row: SurfacedRow | null | undefined): { text: string; symbols: string[] } {
  const raw = row?.formula_description || ''
  return isReadonlyProjectionRow(row) ? splitDescription(raw) : { text: raw, symbols: [] }
}

/** 「说明」列显示文字：只读投影行去掉结尾的代码标识符，其余行原样 */
export function surfacedDescriptionText(row: SurfacedRow | null | undefined): string {
  return descriptionOf(row).text
}

/** 「说明」列悬浮：「实现：A、B」、推送规则编号与模板单元格提示，换行拼接；都没有返回 undefined */
export function surfacedDescriptionTitle(row: SurfacedRow | null | undefined): string | undefined {
  const { symbols } = descriptionOf(row)
  const lines = [symbols.length ? `实现：${symbols.join('、')}` : '', row?.push_rule_id ? `规则：${row.push_rule_id}` : '',
    surfacedTemplateTip(row) || ''].filter(Boolean)
  return lines.length ? lines.join('\n') : undefined
}

/** 只读投影行的来源按「/」拆分后每段都是 ASCII 标识符（前端模块名）时返回模块列表，否则 null */
function sourceModules(row: SurfacedRow | null | undefined): string[] | null {
  const src = (row?.formula_source || '').trim()
  return src && isReadonlyProjectionRow(row) ? identifierList(src, /\//) : null
}

/** 「来源」列显示文字：来源全是模块名 ⇒「{所属表} 页面计算」，否则原样 */
export function surfacedSourceText(row: SurfacedRow | null | undefined): string {
  if (sourceModules(row)) return [row?.row_code || '', '页面计算'].filter(Boolean).join(' ')
  return row?.formula_source || ''
}

/** 「来源」列悬浮：「模块：useD2Adjudication / useD2CrossSheet」；来源不是模块名返回 undefined */
export function surfacedSourceTitle(row: SurfacedRow | null | undefined): string | undefined {
  const modules = sourceModules(row)
  return modules ? `模块：${modules.join(' / ')}` : undefined
}

/** 实例展开行（带 instance_key）缩进显示；instance_key 本身不显示 */
export function surfacedIndent(row: SurfacedRow | null | undefined): boolean {
  return !!row?.instance_key
}
