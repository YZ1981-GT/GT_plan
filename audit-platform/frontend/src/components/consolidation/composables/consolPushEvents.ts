import type { ConsolPushRun, ConsolPushStatus } from '@/services/consolidationApi'

export const CONSOL_PUSH_EVENTS = {
  pushed: 'consol.pushed',
  stale: 'consol.push_stale',
  failed: 'consol.push_failed',
} as const

export const CONSOL_PUSH_RUN_STATUS = {
  running: 'running',
  succeeded: 'succeeded',
  partial: 'partial',
  failed: 'failed',
} as const

export interface ConsolPushEventPayload {
  project_id?: string
  year?: number
  run_id?: string
  operation_id?: string | null
  status?: string
  trigger?: string
  trigger_label?: string
  /** 规范化请求动作；精确 ['notes'] 才是仅附注刷新 */
  requested_actions?: string[]
  /** 后端判定的完整四步运行；false = 仅附注刷新 */
  is_full_run?: boolean
  pushed_projects?: string[]
  warnings?: string[]
  source_project_id?: string
}

export function isCurrentConsolPushEvent(
  payload: ConsolPushEventPayload | null | undefined,
  projectId: string,
  year: number,
): boolean {
  return !!payload && payload.project_id === projectId && Number(payload.year) === Number(year)
}

export function pushEventMessage(payload: ConsolPushEventPayload, fallback: string): string {
  return payload.warnings?.[0] || fallback
}

export function isFailedPushStatus(status: string | null | undefined): boolean {
  return status === CONSOL_PUSH_RUN_STATUS.failed
}

export function isPartialPushStatus(status: string | null | undefined): boolean {
  return status === CONSOL_PUSH_RUN_STATUS.partial
}

/** 仅附注刷新：后端明确给出 is_full_run=false 才算；旧回执缺字段一律按完整推送处理。 */
export function isNotesOnlyPush(scope: Pick<ConsolPushRun, 'is_full_run'> | ConsolPushEventPayload | null | undefined): boolean {
  return scope?.is_full_run === false
}

export const FULL_PUSH_FAILED_HINT = '最近一次合并推送失败，请在公式管理的“合并推送”页查看完整步骤与警告'

/**
 * “合并推送失败”横幅只看最近一次完整运行：仅附注刷新成功不能冲掉完整推送的失败。
 * 返回横幅应显示的文字（空串 = 不显示）；``current`` 是横幅已有文字（SSE 给出的具体原因优先保留）。
 */
export function nextPushFailureMessage(status: ConsolPushStatus | null | undefined, current: string): string {
  if (status?.last_full_run === undefined && isNotesOnlyPush(status?.last_run)) return current
  const fullRun = status?.last_full_run !== undefined ? status.last_full_run : status?.last_run
  if (!isFailedPushStatus(fullRun?.status)) return ''
  return current || FULL_PUSH_FAILED_HINT
}

export function pushFailedFeedback(payload: ConsolPushEventPayload): { title: string, message: string } {
  if (isNotesOnlyPush(payload)) {
    return {
      title: '合并附注刷新失败',
      message: pushEventMessage(payload, '合并附注刷新失败，请在公式管理的“合并推送”页查看步骤与警告'),
    }
  }
  return {
    title: '合并推送失败',
    message: pushEventMessage(payload, '合并推送失败，请在公式管理的“合并推送”页查看完整步骤与警告'),
  }
}

export function pushDoneFeedback(payload: ConsolPushEventPayload): { partial: boolean, message: string } {
  const notesOnly = isNotesOnlyPush(payload)
  if (isPartialPushStatus(payload.status)) {
    return {
      partial: true,
      message: pushEventMessage(
        payload,
        notesOnly ? '合并附注刷新部分成功，请在“合并推送”页查看警告' : '合并推送部分成功，请在“合并推送”页查看警告',
      ),
    }
  }
  return {
    partial: false,
    message: notesOnly ? '合并附注刷新完成，当前视图已刷新' : '合并推送完成，当前视图已刷新',
  }
}
