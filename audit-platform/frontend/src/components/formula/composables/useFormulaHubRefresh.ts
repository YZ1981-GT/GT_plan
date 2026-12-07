/**
 * 统一刷新（spec formula-hub-data-chain-closure R1）：唯一一套刷新入口的前端状态。
 *
 * 提交 → 后端耐久任务（platform_jobs）→ 按 job_id 轮询进度；页面重进时用 `/refresh/active` 恢复。
 * 「全局一键刷新」弹窗、项目看板「全链路刷新」、公式管理「数据链路」页签都用这一份。
 */
import { computed, onBeforeUnmount, ref, type Ref } from 'vue'
import { api } from '@/services/apiProxy'
import { formulaHub } from '@/services/apiPaths/formula'
import { newUuid } from '@/utils/uuid'

/** 统一来源面板的查询目标（后端 `/formula-hub/source` 的 domain + key） */
export interface ValueSourceTarget {
  domain: string
  key: string
  label?: string
}

export interface HubStepMeta {
  key: string
  label: string
  depends_on: string[]
  default: boolean
}

export interface HubStepResult {
  status: 'pending' | 'running' | 'completed' | 'failed' | 'skipped' | 'cancelled'
  label: string
  duration_ms?: number
  error?: string
  reason?: string | null
  summary?: Record<string, unknown>
}

export interface HubJob {
  job_id: string
  status: string
  stage?: string | null
  progress_current: number
  progress_total: number
  progress_message?: string | null
  error_message?: string | null
  result_ref?: { status?: string; order?: string[]; steps?: Record<string, HubStepResult>; total_duration_ms?: number } | null
  finished_at?: string | null
}

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled'])
const POLL_MS = 2000

export interface SubmitOptions {
  steps: string[]
  runtimeScopes?: string[]
  confirmOverwrite?: boolean
}

export function useFormulaHubRefresh(projectId: Ref<string | undefined>, year: Ref<number | null | undefined>) {
  const steps = ref<HubStepMeta[]>([])
  const job = ref<HubJob | null>(null)
  const submitting = ref(false)
  const error = ref('')
  let timer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  const running = computed(() => !!job.value && !TERMINAL.has(job.value.status))
  const stepResults = computed(() => job.value?.result_ref?.steps || {})

  async function loadSteps(): Promise<void> {
    if (!projectId.value) return
    const data: any = await api.get(formulaHub.refreshSteps(projectId.value), { _silent: true } as any)
    steps.value = Array.isArray(data?.steps) ? data.steps : []
  }

  function stop(): void {
    if (timer) clearTimeout(timer)
    timer = null
  }

  async function poll(jobId: string): Promise<void> {
    stop()
    if (disposed || !projectId.value) return
    try {
      const data: any = await api.get(formulaHub.refreshJob(projectId.value, jobId), { _silent: true, _dedupe: false } as any)
      job.value = data?.job ?? null
    } catch (e: any) {
      error.value = e?.message || '刷新进度读取失败'
    }
    if (job.value && !TERMINAL.has(job.value.status)) timer = setTimeout(() => poll(jobId), POLL_MS)
  }

  async function resume(): Promise<void> {
    if (!projectId.value) return
    const data: any = await api.get(formulaHub.refreshActive(projectId.value), { _silent: true } as any)
    if (data?.job?.job_id) {
      job.value = data.job
      void poll(data.job.job_id)
    }
  }

  async function submit(options: SubmitOptions): Promise<HubJob | null> {
    if (!projectId.value) return null
    if (year.value == null) {
      error.value = '项目未设置审计年度，不能刷新'
      return null
    }
    submitting.value = true
    error.value = ''
    try {
      const data: any = await api.post(formulaHub.refresh(projectId.value), {
        year: year.value,
        steps: options.steps,
        runtime_scopes: options.runtimeScopes || [],
        confirm_overwrite: !!options.confirmOverwrite,
        operation_id: newUuid(),
      }, { _silent: true } as any)
      job.value = { job_id: data.job_id, status: data.status, progress_current: 0, progress_total: data.steps?.length || 0 }
      void poll(data.job_id)
      return job.value
    } catch (e: any) {
      const detail = e?.response?.data?.detail ?? e?.response?.data?.message
      error.value = typeof detail === 'string' ? detail : (e?.message || '刷新提交失败')
      return null
    } finally {
      submitting.value = false
    }
  }

  onBeforeUnmount(() => {
    disposed = true
    stop()
  })

  return { steps, job, submitting, error, running, stepResults, loadSteps, submit, resume, poll, stop }
}

export const HUB_STEP_STATUS: Record<string, { text: string; type: 'success' | 'warning' | 'danger' | 'info' | 'primary' }> = {
  pending: { text: '等待', type: 'info' },
  running: { text: '执行中', type: 'primary' },
  completed: { text: '完成', type: 'success' },
  failed: { text: '失败', type: 'danger' },
  skipped: { text: '跳过', type: 'warning' },
  cancelled: { text: '已取消', type: 'info' },
}
