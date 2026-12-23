/**
 * 「应收集证据」要求行的显示判定（spec attachment-evidence-policy-closure design §2.3 / §5）
 *
 * 要求行来自 `GET /api/working-papers/{wpId}/attachments` 的 `evidence_requirements`：级别分必传 / 建议；
 * 同一声明键下的底稿共用证据（`provided_by` = 组内提供了这类证据的底稿编码）；合伙人可以把某类标为
 * 「线下留存」或「不适用」（`waiver`）。是否阻断以后端 `blocking` 为准，旧响应没有该字段时按
 * 「必传、未满足、未放行」现算；不写级别按必传（与后端缺省一致）。
 * 谁能放行不在前端推断：入口只认同一响应顶层的 `can_waive_evidence`（与放行写路径同一判定）。
 */
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { attachments as P_att } from '@/services/apiPaths'
import { confirmDangerous } from '@/utils/confirm'
import { handleApiError } from '@/utils/errorHandler'
import { fmtDateTime, parseServerTime } from '@/utils/formatters'

export type EvidenceLevel = 'required' | 'recommended'
export type EvidenceWaiverKind = 'offline' | 'not_applicable'

/** 生效的放行（后端 `workpaper_evidence_waivers.waiver_projection`） */
export interface EvidenceWaiver {
  kind: EvidenceWaiverKind | string
  kind_label?: string
  reason: string
  /** 放行时判权限用的角色：partner / signing_partner / admin */
  waived_role?: string
  waived_by?: string | null
  waived_at?: string | null
}

/** 要求行的公共字段（抽屉的行类型在此基础上加函证逐笔 `breakdown` / 抽凭样本 `samples`） */
export interface EvidenceRequirementBase {
  type: string
  label: string
  satisfied: boolean
  level?: EvidenceLevel
  /** 命中的声明键，如 `F2`、`=A10`；同键底稿算一组，放行按组记 */
  requirement_key?: string
  provided_by?: string[]
  waiver?: EvidenceWaiver | null
  /** 函证按逐笔回函 / 替代程序判定时为 false（不能放行） */
  waivable?: boolean
  blocking?: boolean
}

/** 放行端点回执（POST `/api/projects/{projectId}/evidence-waivers`） */
export interface EvidenceWaiverResult {
  waiver: EvidenceWaiver | null
  requirement_key: string
  evidence_type: string
}

export const WAIVER_KIND_OPTIONS = [
  { value: 'offline', label: '线下留存' },
  { value: 'not_applicable', label: '不适用' },
] as const

/** 放行理由下限：去空白后的字数，与后端 `MIN_REASON_CHARS` 一致 */
export const WAIVER_REASON_MIN_CHARS = 10

const WAIVER_KIND_LABEL: Record<string, string> = Object.fromEntries(
  WAIVER_KIND_OPTIONS.map((opt) => [opt.value, opt.label]),
)
const WAIVER_ROLE_LABEL: Record<string, string> = { partner: '合伙人', signing_partner: '签字合伙人', admin: '管理员' }

/** 去空白后的字数（按字符计，与后端 `len(reason.strip())` 同口径） */
export function waiverReasonLength(reason: string | null | undefined): number {
  return Array.from((reason ?? '').trim()).length
}

export function isRequiredLevel(req: Pick<EvidenceRequirementBase, 'level'>): boolean {
  return req.level !== 'recommended'
}

export function isBlockingRequirement(req: EvidenceRequirementBase): boolean {
  if (typeof req.blocking === 'boolean') return req.blocking
  return isRequiredLevel(req) && !req.satisfied && !req.waiver
}

/** 建议项未满足、也没放行：只提示，不阻断 */
export function isRecommendedPending(req: EvidenceRequirementBase): boolean {
  return !isRequiredLevel(req) && !req.satisfied && !req.waiver
}

/** 「已在 X 提供」：已满足且提供方不含本底稿时才写；多张用顿号连接，超过 3 张写「X、Y、Z 等 N 张」 */
export function providedElsewhereText(req: EvidenceRequirementBase, wpCode?: string | null): string {
  const list = Array.isArray(req.provided_by) ? req.provided_by.filter(Boolean) : []
  if (!req.satisfied || !list.length || (wpCode && list.includes(wpCode))) return ''
  const shown = list.slice(0, 3).join('、')
  return list.length > 3 ? `已在 ${shown} 等 ${list.length} 张提供` : `已在 ${shown} 提供`
}

/** 「线下留存 · 理由 · 角色 · 时间」；取不到的段省略 */
export function waiverText(waiver: EvidenceWaiver | null | undefined): string {
  if (!waiver) return ''
  const time = waiver.waived_at ? fmtDateTime(parseServerTime(waiver.waived_at)) : ''
  return [
    waiver.kind_label || WAIVER_KIND_LABEL[waiver.kind] || waiver.kind,
    (waiver.reason || '').trim(),
    WAIVER_ROLE_LABEL[waiver.waived_role || ''] || waiver.waived_role || '',
    time === '-' ? '' : time,
  ].filter(Boolean).join(' · ')
}

/** 顶部说明：必传缺几类（签字、导出、归档前阻断）、建议补充几类（只提示）；都没有时 text 为空串 */
export function requirementSummary(reqs: EvidenceRequirementBase[]): { blocking: number; suggested: number; text: string } {
  const blocking = reqs.filter(isBlockingRequirement).length
  const suggested = reqs.filter(isRecommendedPending).length
  const parts: string[] = []
  if (blocking) parts.push(`必传证据缺 ${blocking} 类：签字、导出和归档前必须补齐或由合伙人标记`)
  if (suggested) parts.push(`建议补充 ${suggested} 类，只提示`)
  return { blocking, suggested, text: parts.join('；') }
}

/** 后端错误的中文说明：`detail` 是字符串或 `{error_code, message}`；取不到返回空串 */
export function backendErrorMessage(error: unknown): string {
  const data = (error as { response?: { data?: { detail?: unknown; message?: unknown } } } | null)?.response?.data
  const detail = data?.detail ?? data?.message
  if (typeof detail === 'string') return detail.trim()
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const message = (detail as { message?: unknown }).message
    return typeof message === 'string' ? message.trim() : ''
  }
  return ''
}

/** 放行 / 撤销失败：有后端原因就原样显示（403 / 422 / 423 的中文说明），否则走统一错误提示 */
export function notifyWaiverError(error: unknown, action: string): void {
  const message = backendErrorMessage(error)
  if (message) ElMessage.error(`${action}失败：${message}`)
  else handleApiError(error, action)
}

/**
 * 撤销放行：二次确认后 `DELETE /api/projects/{projectId}/evidence-waivers?wp_id=&evidence_type=`。
 * 撤销成功（或放行已不存在）返回 true，调用方据此重新加载；取消或失败返回 false（失败已提示）。
 */
export async function revokeEvidenceWaiver(
  projectId: string, wpId: string, req: Pick<EvidenceRequirementBase, 'type' | 'label' | 'level'>,
): Promise<boolean> {
  if (!projectId || !wpId) return false
  try {
    await confirmDangerous({
      title: '撤销放行',
      message: `撤销后「${req.label}」恢复原判定：${isRequiredLevel(req)
        ? '证据仍未补齐时，签字、导出和归档会被阻断' : '重新提示建议补充'}。确定撤销？`,
      confirmText: '撤销放行',
    })
  } catch {
    return false
  }
  try {
    const res = await api.delete<{ revoked?: boolean }>(P_att.evidenceWaivers(projectId), {
      params: { wp_id: wpId, evidence_type: req.type }, _silent: true,
    } as any)
    ElMessage.success(res?.revoked === false ? '这条放行已不存在，已刷新' : '已撤销放行')
    return true
  } catch (error) {
    notifyWaiverError(error, '撤销放行')
    return false
  }
}
