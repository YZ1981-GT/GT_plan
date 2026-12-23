/**
 * useChainExecution — 全链路一键刷新编排 composable
 *
 * 职责：
 * - 调用 execute-full-chain API 触发全链路执行
 * - 按 job_id 轮询公式管理数据中枢的刷新任务进度（spec formula-hub-data-chain-closure）
 * - 管理各步骤状态（pending → running → completed/failed）
 * - 暴露 loading / executing / stepStatuses 给 UI 层
 *
 * 对应需求：11.1-11.7
 *
 * @module composables/useChainExecution
 */
import { ref, computed, type Ref } from 'vue'
import { api } from '@/services/apiProxy'
import { chainWorkflow } from '@/services/apiPaths'
import { formulaHub } from '@/services/apiPaths/formula'
import { ElMessage } from 'element-plus'
import { handleApiError } from '@/utils/errorHandler'
import { summarizeWorkpaperGenerateResult } from '@/utils/workpaperGenerateResult'

export type StepKey = 'recalc_tb' | 'generate_workpapers' | 'generate_reports' | 'generate_notes' | 'push_formulas'
export type StepStatus = 'pending' | 'running' | 'completed' | 'failed' | 'skipped'

export interface StepState {
  key: StepKey
  label: string
  status: StepStatus
  durationMs?: number
  error?: string
  /** 跳过原因（依赖失败 / 合并项目不适用单体步骤等，后端步骤结果的 reason） */
  reason?: string
  /** 后端步骤摘要（生成底稿步 = 统一生成回执，见 utils/workpaperGenerateResult） */
  summary?: unknown
}

export interface ChainExecutionResult {
  execution_id: string
  /** 公式管理数据中枢刷新任务 id（execute-full-chain 现在只建任务，进度按它轮询） */
  job_id?: string
  status: string
  steps: Record<string, any>
  total_duration_ms?: number
}

const STEP_LABELS: Record<StepKey, string> = {
  recalc_tb: '重算试算表',
  generate_workpapers: '生成底稿',
  generate_reports: '生成报表',
  generate_notes: '生成附注',
  push_formulas: '公式推送（底稿 / 附注取数）',
}

const STEP_ORDER: StepKey[] = ['recalc_tb', 'generate_workpapers', 'generate_reports', 'generate_notes', 'push_formulas']

/** 轮询刷新任务的间隔与上限（链路可能跑几分钟；超过上限仍提示「后台仍在执行」，不假装结束） */
const POLL_INTERVAL_MS = 3000
const POLL_MAX_ATTEMPTS = 200
const TERMINAL_JOB_STATUSES = new Set(['succeeded', 'failed', 'cancelled'])

/** 公式推送步的摘要（后端 chain_orchestrator._step_push_formulas） */
export function summarizePushStep(summary: any): string {
  if (!summary || typeof summary !== 'object') return ''
  const parts = [`写入 ${summary.written ?? 0} 项`, `未变化 ${summary.unchanged ?? 0} 项`]
  if (summary.kept) parts.push(`保留 ${summary.kept} 项`)
  if (summary.skipped) parts.push(`跳过 ${summary.skipped} 项`)
  const top = Array.isArray(summary.top_skip_reasons) ? summary.top_skip_reasons[0] : null
  return parts.join('，') + (top?.reason ? `；跳过最多的原因：${top.reason}（${top.count} 项）` : '')
}

/** 跳过原因分层标签（后端 skip_classification.CATEGORY_LABELS 同口径） */
const SKIP_CATEGORY_LABELS: Record<string, string> = {
  design: '设计性跳过',
  data: '数据缺口',
  config: '配置缺口',
  other: '其他',
}

/**
 * 跳过原因分层摘要（2026-12-21 公式管理 D~N 体检 #5）：
 * 把 skip 分「设计性跳过 / 数据缺口 / 配置缺口」，避免用户把正常跳过当故障排查。
 * 无 skip_categories 时返回空串（向后兼容旧摘要体）。
 */
export function summarizeSkipCategories(summary: any): string {
  const cats = summary?.skip_categories
  if (!cats || typeof cats !== 'object') return ''
  const entries = Object.entries(cats as Record<string, number>)
    .filter(([, n]) => Number(n) > 0)
  if (!entries.length) return ''
  return entries
    .map(([k, n]) => `${SKIP_CATEGORY_LABELS[k] || k} ${n} 项`)
    .join('，')
}

export function useChainExecution(projectId: Ref<string>) {
  const executing = ref(false)
  const executionId = ref<string | null>(null)
  const stepStates = ref<StepState[]>(buildInitialSteps())
  const totalDurationMs = ref<number | null>(null)
  const executionStatus = ref<string>('')
  const conflictMessage = ref('')
  /** 合并项目：统一刷新跳过了单体步骤，提示改用合并模块全量刷新（后端 result_ref.consolidated_notice） */
  const consolidatedNotice = ref('')

  /** 组件已卸载（cleanup）：不再继续轮询执行记录 */
  let disposed = false

  function buildInitialSteps(): StepState[] {
    return STEP_ORDER.map(key => ({
      key,
      label: STEP_LABELS[key],
      status: 'pending' as StepStatus,
    }))
  }

  function resetSteps() {
    stepStates.value = buildInitialSteps()
    totalDurationMs.value = null
    executionStatus.value = ''
    conflictMessage.value = ''
    consolidatedNotice.value = ''
  }

  /** 获取步骤状态的 computed 快捷方式 */
  const completedCount = computed(() =>
    stepStates.value.filter(s => s.status === 'completed').length
  )
  const failedCount = computed(() =>
    stepStates.value.filter(s => s.status === 'failed').length
  )
  const isAllDone = computed(() =>
    stepStates.value.every(s => s.status === 'completed' || s.status === 'skipped' || s.status === 'failed')
  )

  /**
   * 执行全链路
   * @param year 审计年度
   * @param steps 可选指定步骤（默认全部）
   * @param force 是否强制执行
   */
  async function executeFullChain(year: number, steps?: StepKey[], force = false) {
    if (!projectId.value) return
    if (executing.value) return

    executing.value = true
    resetSteps()

    try {
      const body: Record<string, any> = { year, force }
      if (steps && steps.length > 0) {
        body.steps = steps
      }

      const result = await api.post<ChainExecutionResult>(
        chainWorkflow.executeFullChain(projectId.value),
        body,
      )

      executionId.value = result.execution_id
      executionStatus.value = result.status

      // spec formula-hub-data-chain-closure R1.5：全链路改为公式管理数据中枢的耐久刷新任务，按 job_id 轮询进度
      void pollHubJob(result.job_id || result.execution_id)
    } catch (err: any) {
      executing.value = false
      // 处理 409 冲突（项目正在执行中）
      const status = err?.response?.status
      if (status === 409) {
        const detail = err?.response?.data?.detail || err?.response?.data?.message
        const msg = typeof detail === 'object' ? detail.message || detail.error : detail
        conflictMessage.value = msg || '项目正在执行中，请稍后再试'
        ElMessage.warning(conflictMessage.value)
      } else {
        handleApiError(err, '全链路执行')
      }
    }
  }

  /** 中枢刷新任务的步骤结果 → 本组件的步骤状态（只认 STEP_ORDER 里的五步） */
  function applyHubSteps(job: any) {
    const steps = job?.result_ref?.steps as Record<string, any> | undefined
    for (const state of stepStates.value) {
      const info = steps?.[state.key]
      if (info) {
        state.status = (info.status as StepStatus) || state.status
        state.durationMs = info.duration_ms
        state.error = info.error
        state.reason = info.reason || undefined
        state.summary = info.summary
      } else if (job?.stage === state.key && state.status === 'pending') {
        state.status = 'running'
      }
    }
  }

  /** 轮询中枢刷新任务直到结束（后台耐久执行，页面离开不影响任务本身） */
  async function pollHubJob(jobId: string, attempt = 1): Promise<void> {
    if (!executing.value || disposed || !jobId) return
    try {
      const data: any = await api.get(formulaHub.refreshJob(projectId.value, jobId), { _dedupe: false } as any)
      const job = data?.job
      applyHubSteps(job)
      if (job && TERMINAL_JOB_STATUSES.has(job.status)) {
        const chainStatus = job.result_ref?.status
        executionStatus.value = job.status === 'failed' ? 'failed' : (chainStatus || job.status)
        totalDurationMs.value = job.result_ref?.total_duration_ms ?? null
        consolidatedNotice.value = job.result_ref?.consolidated_notice || ''
        if (job.status === 'failed' && job.error_message) {
          for (const state of stepStates.value) {
            if (state.status === 'pending' || state.status === 'running') {
              state.status = 'failed'
              state.error = job.error_message
            }
          }
        }
        finishExecution(job.result_ref?.steps)
        return
      }
    } catch {
      // 读进度失败：继续按间隔重试，直到上限
    }
    if (attempt < POLL_MAX_ATTEMPTS) {
      setTimeout(() => pollHubJob(jobId, attempt + 1), POLL_INTERVAL_MS)
    } else {
      executing.value = false
      ElMessage.warning('一键生成仍在后台执行，请稍后点「刷新」查看结果')
    }
  }

  /** 执行完成后的处理 */
  function finishExecution(results?: any) {
    executing.value = false

    // 显示摘要通知；合并项目的单体步骤按设计跳过，不报「执行完成」，只提示改用合并模块全量刷新
    if (consolidatedNotice.value) {
      ElMessage.warning({ message: consolidatedNotice.value, duration: 10000, showClose: true })
    } else {
      showCompletionMessage()
    }
    showWorkpaperReceipt(results)
    showPushReceipt(results)
  }

  /** 「公式推送」步的回执：写入 / 未变化 / 跳过与最主要的跳过原因（只报「写入 0 项」会让人以为推送坏了） */
  function showPushReceipt(results?: any) {
    const step = stepStates.value.find((s) => s.key === 'push_formulas')
    const info = results?.push_formulas
    // 只有跑完的推送才有写入 / 跳过格数；整步被跳过时摘要是 { skipped: true, reason }，不能当格数报
    const summary = info ? (info.status === 'completed' ? info.summary : null)
      : (step?.status === 'completed' ? step.summary : null)
    const text = summarizePushStep(summary)
    if (!text) return
    const cats = summarizeSkipCategories(summary)
    const message = cats ? `公式推送：${text}（${cats}）` : `公式推送：${text}`
    ElMessage.info({ message, duration: 10000, showClose: true })
  }

  /**
   * 「生成底稿」步的回执（新建 / 已有 / 已裁 / 在回收站 / 空白册 / 失败 / 表头未填）单独提示一条
   * （spec procedure-chain-hardening-and-java-contracts R11：原先只报「n/4 步骤成功」，建失败的底稿用户看不到）。
   */
  function showWorkpaperReceipt(results?: any) {
    const step = stepStates.value.find((s) => s.key === 'generate_workpapers')
    const summary = results?.generate_workpapers?.summary ?? (step?.status === 'completed' ? step.summary : null)
    if (!summary || typeof summary !== 'object') return
    const notice = summarizeWorkpaperGenerateResult(summary as Record<string, any>)
    ElMessage[notice.level]({ message: `生成底稿：${notice.message}`, duration: 8000, showClose: true })
  }

  /** 显示完成摘要 */
  function showCompletionMessage() {
    const completed = completedCount.value
    const failed = failedCount.value
    const total = stepStates.value.length

    if (failed === 0) {
      ElMessage.success(`全链路执行完成：${completed}/${total} 步骤成功`)
    } else if (completed > 0) {
      ElMessage.warning(`全链路部分完成：${completed} 成功，${failed} 失败`)
    } else {
      ElMessage.error(`全链路执行失败：${failed} 步骤失败`)
    }
  }

  /** 组件卸载：停止轮询（任务本身在后台继续） */
  function cleanup() {
    disposed = true
  }

  return {
    executing,
    executionId,
    stepStates,
    totalDurationMs,
    executionStatus,
    conflictMessage,
    consolidatedNotice,
    completedCount,
    failedCount,
    isAllDone,
    executeFullChain,
    resetSteps,
    cleanup,
  }
}
