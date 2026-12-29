/**
 * 一致性检查五态的展示口径（spec dashboard-consistency-gate-source 任务 4）。
 *
 * `GET/POST /api/projects/{id}/consistency-check` 现在返回门禁结果：每项带
 * `status`（五态）与 `reason`，顶层带 `counts` / `total` / `all_consistent`。
 * 看板卡片（ProjectDashboard）与一致性页签（ConsistencyDashboard）共用本文件，
 * 状态标签、排序、严重程度文案只有这一份。
 *
 * 与 `consistencyCheckStatus.ts`（workflow 域面板用）的差别：那边缺 status 按异常兜底；
 * 本文件的消费方在读到 `counts` 的接口上，缺 status 的老形状仍按「未执行」处理（不冒充通过）。
 */
export type ConsistencyStatus = 'passed' | 'failed' | 'not_executed' | 'not_applicable' | 'error'

export interface ConsistencyCheckLike {
  check_name?: string
  branch_id?: string | null
  passed?: boolean
  status?: ConsistencyStatus | string | null
  reason?: string | null
  details?: unknown
  severity?: string | null
}

const KNOWN: readonly string[] = ['passed', 'failed', 'not_executed', 'not_applicable', 'error']

/** 状态五态；认不出（含缺省）按未执行处理，绝不按 passed 冒充通过。 */
export function consistencyStatusOf(check: ConsistencyCheckLike): ConsistencyStatus {
  return typeof check.status === 'string' && (KNOWN as readonly string[]).includes(check.status)
    ? (check.status as ConsistencyStatus)
    : 'not_executed'
}

const STATUS_LABELS: Record<ConsistencyStatus, string> = {
  passed: '通过',
  failed: '失败',
  not_executed: '未执行',
  not_applicable: '不适用',
  error: '未执行（检查出错）',
}

export function statusLabel(status: ConsistencyStatus | string | null | undefined): string {
  const key = (KNOWN as readonly string[]).includes(String(status)) ? (status as ConsistencyStatus) : 'not_executed'
  return STATUS_LABELS[key]
}

/** 状态 el-tag 类型（页面局部小标签用） */
export function statusTagType(status: ConsistencyStatus | string | null | undefined): 'success' | 'danger' | 'warning' | 'info' {
  switch (status) {
    case 'passed': return 'success'
    case 'failed': return 'danger'
    case 'not_executed': return 'warning'
    case 'not_applicable': return 'info'
    case 'error': return 'warning'
    default: return 'info'
  }
}

/** 展示排序：失败 → 出错 → 未执行 → 通过 → 不适用（失败与异常排最前）。 */
export const STATUS_ORDER: readonly ConsistencyStatus[] = ['failed', 'error', 'not_executed', 'passed', 'not_applicable']

export function statusRank(status: ConsistencyStatus | string | null | undefined): number {
  const idx = STATUS_ORDER.indexOf(consistencyStatusOf({ status }))
  return idx >= 0 ? idx : STATUS_ORDER.length
}
const SEVERITY_LABELS: Record<string, string> = {
  blocking: '阻断',
  warning: '提示',
  info: '信息',
}

export function severityLabel(severity: string | null | undefined): string {
  return SEVERITY_LABELS[String(severity || '')] || '提示'
}

/** 非通过项的原因：`reason` 优先，回退字符串 `details`；两项都没有给占位文案。 */
export function checkReasonOf(check: ConsistencyCheckLike): string {
  if (check.reason) return check.reason
  return typeof check.details === 'string' && check.details ? check.details : '原因未说明'
}

/** 顶层汇总：counts 里的未执行计数含 error（展示口径合并），页面要分开时再单看 error。 */
export function summaryText(counts: Record<string, number> | null | undefined): string {
  if (!counts) return ''
  const passed = counts.passed || 0
  const failed = counts.failed || 0
  const error = counts.error || 0
  const notExecuted = (counts.not_executed || 0) + error
  const na = counts.not_applicable || 0
  const parts = [`通过 ${passed}`, `失败 ${failed}`, `未执行 ${notExecuted}`]
  if (na) parts.push(`不适用 ${na}`)
  return parts.join(' / ')
}
