/**
 * C 类一键裁剪 API（spec c-class-one-click-trim R2 / R3）。
 *
 * - plan：弹窗数据（分类与资格、按循环 / 科目逐张的表与程序行、当前状态与锁定原因）；
 * - preview：目标集合、表级增删、整行条目与粗裁预览凭证（`preview_id` / `recycle_preview`）、`plan_digest`；
 * - apply：核对摘要后执行；`trim_keys` 为空 = 撤销本功能的全部裁剪；
 * - status：项目有没有生效的 C 类裁剪（只读，项目成员可用）。
 * 错误由弹窗自行提示（`_silent`），409 的 `detail.error` 见 {@link C_CLASS_ERRORS}。
 */
import type { AxiosRequestConfig } from 'axios'
import { api } from '@/services/apiProxy'
import { procedureRowTasks as P_prt } from '@/services/apiPaths'
import type { TrimRecyclePreview } from '@/components/workpaper/composables/trimRecycleConfirm'

export const C_CLASS_ERRORS = {
  planChanged: 'c_class_plan_changed',
  notEligible: 'c_class_not_eligible',
  profileUnavailable: 'c_class_profile_unavailable',
} as const

export interface CClassTrimSheet {
  key: string
  names: string[]
  category: string
  category_label: string
  note: string
  default_trim: boolean
  /** 按项目数据建议保留的理由（有则 default_trim 为 false） */
  keep_hint?: string | null
  /** 当前已裁：本功能的表级记录，或所属程序行已裁 */
  trimmed: boolean
  /** 有本功能的表级记录 */
  recorded: boolean
  locked: boolean
  lock_reason: string | null
  owner_row: string | null
  group: string[]
}

export interface CClassTrimProgramRow {
  key: string
  table: string
  seq: number
  content: string
  note: string
  default_trim: boolean
  trimmed: boolean
  recorded: boolean
  locked: boolean
  lock_reason: string | null
}

export interface CClassTrimAccount {
  code: string
  name: string
  /** 本项目生成了这个科目的底稿（未删除、未进回收站） */
  generated?: boolean
  /** 期初期末余额与本期发生额全为 0（null = 判定不了） */
  all_zero?: boolean | null
  sheets: CClassTrimSheet[]
  program_rows: CClassTrimProgramRow[]
}

export interface CClassTrimPlan {
  classification: {
    category: string; category_code: string | null; defaulted: boolean; eligible: boolean; message: string
    /** 上级合并项目为 A 类或资本市场场景时的提醒（不阻断） */
    parent_warning?: string | null
  }
  /** 按项目数据给的建议能否计算，以及无法判断时的说明 */
  hints?: { available: boolean; notes: string[] }
  profile_version: string
  default_reason: string
  categories: Record<string, { label?: string; locked?: boolean }>
  applied: {
    count: number
    sheet_count: number
    program_row_count: number
    last_applied_at: string | null
    c_class_rows: string[]
  }
  cycles: Array<{ code: string; accounts: CClassTrimAccount[] }>
}

export interface CClassTrimRowRef {
  code: string
  cycle: string
  name: string
}

export interface CClassTrimPreview {
  plan_digest: string
  sheets_to_trim: string[]
  sheets_to_restore: string[]
  program_rows_to_trim: string[]
  program_rows_to_restore: string[]
  rows_to_trim: CClassTrimRowRef[]
  rows_to_restore: CClassTrimRowRef[]
  unchanged: boolean
  preview_id: string | null
  recycle_preview: TrimRecyclePreview
  conflicts?: unknown[]
}

export interface CClassTrimApplyResult {
  sheets_trimmed: number
  sheets_restored: number
  program_rows_trimmed: number
  program_rows_restored: number
  rows_trimmed: string[]
  rows_restored: string[]
  recycled_codes: string[]
  restored_codes: string[]
  active_count: number
}

export interface CClassTrimRequest {
  trim_keys: string[]
  reason: string
}

export interface CClassTrimApplyRequest extends CClassTrimRequest {
  plan_digest: string
  preview_id: string | null
  request_id: string
  confirm_substantive_recycle?: boolean
}

const SILENT = { _silent: true } as AxiosRequestConfig

export function fetchCClassTrimPlan(projectId: string): Promise<CClassTrimPlan> {
  return api.get<CClassTrimPlan>(P_prt.cClassTrimPlan(projectId), { _silent: true, _dedupe: false } as any)
}

/** 项目有没有生效的 C 类一键裁剪（有 ⇒ 程序裁剪页已裁剪的行默认隐藏）；读不到按「没有」处理。 */
export function fetchCClassTrimActive(projectId: string): Promise<boolean> {
  return api.get<{ active: boolean }>(P_prt.cClassTrimStatus(projectId), { _silent: true, _dedupe: false } as any)
    .then((data) => data?.active === true, () => false)
}

export function previewCClassTrim(projectId: string, body: CClassTrimRequest): Promise<CClassTrimPreview> {
  return api.post<CClassTrimPreview>(P_prt.cClassTrimPreview(projectId), body, SILENT)
}

export function applyCClassTrim(projectId: string, body: CClassTrimApplyRequest): Promise<CClassTrimApplyResult> {
  return api.post<CClassTrimApplyResult>(P_prt.cClassTrimApply(projectId), body, SILENT)
}

/** 后端错误说明：dict detail 取 `{error, message}`，字符串 detail 原样；拿不到时 null。 */
export function cClassTrimError(e: any): { error: string | null; message: string } | null {
  const detail = e?.response?.data?.detail ?? e?.response?.data?.data?.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    return { error: detail.error ? String(detail.error) : null, message: String(detail.message || '') }
  }
  if (typeof detail === 'string' && detail) return { error: null, message: detail }
  return null
}
