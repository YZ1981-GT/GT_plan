/**
 * 截止表参数（spec voucher-sampling-subject-rules R4.1 / R4.3 / R4.13，ADR-6 / ADR-8）
 *
 * 每张截止表的窗口参数存在 checklist 条目里，页面与一键抽凭读写同一份；后端读写见
 * `backend/app/services/voucher_sampling_cutoff_params.py`（三种存法，读法与这里一一对应）：
 * - cycle（I2 / I6 页面 `*-sample-criteria`）：由 useCycleCutoff 自己读写；
 * - k8（`K8-6-criteria` / `K8-7-criteria`）：旧版只有 sampleDays，读入时前后都取它；
 * - window（`L8-5-cutoff-window`、`D4-17-cutoff-window`、`D4-18-cutoff-window`）：
 *   {daysBefore, daysAfter, windowSide, excludeClosing, amountMin}，截止日另存在各自的日期键。
 * 没保存过参数时：前后各 5 天、排除结转凭证、取侧按该表默认（账到单据 pre、单据到账 post），截止日取项目审计期末。
 */
import { fetchProjectAuditPhase } from '@/composables/useProjectAuditPhase'
import type { CutoffWindowSide } from './cutoffJudgment'

export const DEFAULT_CUTOFF_DAYS = 5
export const CUTOFF_DAYS_MIN = 1
export const CUTOFF_DAYS_MAX = 60
const WINDOW_SIDES: readonly CutoffWindowSide[] = ['pre', 'post', 'both']

export const WINDOW_SIDE_OPTIONS: ReadonlyArray<{ value: CutoffWindowSide; label: string }> = [
  { value: 'pre', label: '截止日前' },
  { value: 'post', label: '截止日后' },
  { value: 'both', label: '截止日前后两侧' },
]

/**
 * 截止表没保存过参数时的默认取侧（与后端 BatchTarget.cutoff_side 同表；键是一键抽凭的表 item_id）。
 * 账到单据看期前入账（提前 / 多记），单据到账看期后入账（推迟 / 漏记）；L8-5 期前 / 期后固定一侧。
 */
export const DEFAULT_WINDOW_SIDE: Readonly<Record<string, CutoffWindowSide>> = Object.freeze({
  'I2-13-rows': 'pre',
  'I2-14-rows': 'post',
  'I6-5-rows': 'pre',
  'I6-6-rows': 'post',
  'K8-6-rows': 'pre',
  'K8-7-rows': 'post',
  'D4-17-rows': 'pre',
  'D4-18-rows': 'post',
  'L8-5-pre-period': 'pre',
  'L8-5-post-period': 'post',
})

/** 读 remark：JSON 字符串或对象；读不出来为 null */
export function parseStored(raw: unknown): Record<string, unknown> | null {
  const value = raw && typeof raw === 'object' && 'remark' in (raw as object)
    ? (raw as { remark?: unknown; conclusion?: unknown }).remark ?? (raw as { conclusion?: unknown }).conclusion
    : raw
  if (value && typeof value === 'object' && !Array.isArray(value)) return value as Record<string, unknown>
  if (typeof value !== 'string' || !value.trim()) return null
  try {
    const parsed = JSON.parse(value)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null
  } catch {
    return null
  }
}

/** 天数：照后端 `_days` 读（非数字用默认），限定 1~60 */
export function cutoffDaysOf(raw: unknown, fallback = DEFAULT_CUTOFF_DAYS): number {
  const n = Math.trunc(Number(raw))
  return Math.min(CUTOFF_DAYS_MAX, Math.max(CUTOFF_DAYS_MIN, Number.isFinite(n) && n ? n : fallback))
}

export function windowSideOf(raw: unknown, fallback: CutoffWindowSide): CutoffWindowSide {
  return WINDOW_SIDES.includes(raw as CutoffWindowSide) ? (raw as CutoffWindowSide) : fallback
}

/** 是否排除结转损益凭证：只认布尔，其余按默认排除（R4.2） */
export function excludeClosingOf(raw: unknown): boolean {
  return typeof raw === 'boolean' ? raw : true
}

/** 抽凭方向只认这三个字面量；别的（含空）不当方向，避免 string 混进 CutoffConfig */
export function directionFilterOf(raw: unknown): 'debit' | 'credit' | 'all' | undefined {
  if (raw === 'debit' || raw === 'credit' || raw === 'all') return raw
  return undefined
}

function amountOf(raw: unknown): number {
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : 0
}

/** 规范日期串；非法为 '' */
export function isoDateOf(raw: unknown): string {
  const text = String(raw ?? '').trim().slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(Date.parse(text)) ? text : ''
}

// ─── window 存法（L8-5 / D4-17 / D4-18）──────────────────────────────────────

export interface CutoffWindowParams {
  daysBefore: number
  daysAfter: number
  windowSide: CutoffWindowSide
  excludeClosing: boolean
  amountMin: number
}

export function readWindowParams(stored: unknown, defaultSide: CutoffWindowSide): CutoffWindowParams {
  const s = parseStored(stored) ?? {}
  return {
    daysBefore: cutoffDaysOf(s.daysBefore),
    daysAfter: cutoffDaysOf(s.daysAfter),
    windowSide: windowSideOf(s.windowSide, defaultSide),
    excludeClosing: excludeClosingOf(s.excludeClosing),
    amountMin: amountOf(s.amountMin),
  }
}

/** 合并写回：只改窗口字段，已存的其他字段原样保留 */
export function mergeWindowParams(stored: unknown, params: CutoffWindowParams): Record<string, unknown> {
  return {
    ...(parseStored(stored) ?? {}),
    daysBefore: cutoffDaysOf(params.daysBefore),
    daysAfter: cutoffDaysOf(params.daysAfter),
    windowSide: params.windowSide,
    excludeClosing: params.excludeClosing,
    amountMin: amountOf(params.amountMin),
  }
}

// ─── k8 存法（K8-6 / K8-7）───────────────────────────────────────────────────

export interface K8CutoffCriteria {
  daysBefore: number
  daysAfter: number
  windowSide: CutoffWindowSide
  excludeClosing: boolean
  sampleCount: number
  firstEngagement: boolean
}

/** 读 K8 截止标准：有 daysBefore / daysAfter 用它们；只有旧的 sampleDays 时前后都取它（R4.3） */
export function readK8Criteria(stored: unknown, defaultSide: CutoffWindowSide): K8CutoffCriteria {
  const s = parseStored(stored) ?? {}
  const legacy = s.daysBefore == null && s.daysAfter == null ? s.sampleDays : undefined
  return {
    daysBefore: cutoffDaysOf(s.daysBefore ?? legacy),
    daysAfter: cutoffDaysOf(s.daysAfter ?? legacy),
    windowSide: windowSideOf(s.windowSide, defaultSide),
    excludeClosing: excludeClosingOf(s.excludeClosing),
    sampleCount: Math.max(0, Math.trunc(Number(s.sampleCount)) || 0),
    firstEngagement: Boolean(s.firstEngagement),
  }
}

/**
 * 合并写回 K8 截止标准：写前后两个天数与开关，其他字段（一键抽凭写入的 amountMin 等）原样保留；
 * 前后相同时同步旧的 sampleDays（与后端 merge_cutoff_criteria 一致），不同时 sampleDays 保留原值。
 */
export function mergeK8Criteria(stored: unknown, c: K8CutoffCriteria): Record<string, unknown> {
  const base = parseStored(stored) ?? {}
  const daysBefore = cutoffDaysOf(c.daysBefore)
  const daysAfter = cutoffDaysOf(c.daysAfter)
  return {
    ...base,
    daysBefore,
    daysAfter,
    windowSide: c.windowSide,
    excludeClosing: c.excludeClosing,
    sampleCount: Math.max(0, Math.trunc(Number(c.sampleCount)) || 0),
    firstEngagement: Boolean(c.firstEngagement),
    ...(daysBefore === daysAfter ? { sampleDays: daysBefore } : {}),
  }
}

// ─── 截止日默认：项目审计期末 ─────────────────────────────────────────────────

/** 项目审计期末（projects.audit_period_end）；读不到为 ''（不再拼「年度-12-31」，R4.1） */
export async function loadProjectPeriodEnd(projectId: string | null | undefined): Promise<string> {
  if (!projectId) return ''
  try {
    const state = await fetchProjectAuditPhase(projectId)
    return isoDateOf(state?.auditPeriodEnd)
  } catch {
    return ''
  }
}
