/**
 * useChainExecution — 全链路一键刷新编排 composable
 *
 * 职责：
 * - 调用 execute-full-chain API 触发全链路执行
 * - 通过 SSE 订阅实时进度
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
import { ElMessage } from 'element-plus'
import { handleApiError } from '@/utils/errorHandler'
import { createSSE, type SSEConnection } from '@/utils/sse'
import { summarizeWorkpaperGenerateResult } from '@/utils/workpaperGenerateResult'

export type StepKey = 'recalc_tb' | 'generate_workpapers' | 'generate_reports' | 'generate_notes' | 'push_formulas'
export type StepStatus = 'pending' | 'running' | 'completed' | 'failed' | 'skipped'

export interface StepState {
  key: StepKey
  label: string
  status: StepStatus
  durationMs?: number
  error?: string
  /** 后端步骤摘要（生成底稿步 = 统一生成回执，见 utils/workpaperGenerateResult） */
  summary?: unknown
}

export interface ChainExecutionResult {
  execution_id: string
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

/** SSE 断开后轮询执行记录的间隔与上限（链路可能跑几分钟；超过上限仍提示「后台仍在执行」，不假装结束） */
const POLL_INTERVAL_MS = 3000
const POLL_MAX_ATTEMPTS = 200

/** 公式推送步的摘要（后端 chain_orchestrator._step_push_formulas） */
export function summarizePushStep(summary: any): string {
  if (!summary || typeof summary !== 'object') return ''
  const parts = [`写入 ${summary.written ?? 0} 项`, `未变化 ${summary.unchanged ?? 0} 项`]
  if (summary.kept) parts.push(`保留 ${summary.kept} 项`)
  if (summary.skipped) parts.push(`跳过 ${summary.skipped} 项`)
  const top = Array.isArray(summary.top_skip_reasons) ? summary.top_skip_reasons[0] : null
  return parts.join('，') + (top?.reason ? `；跳过最多的原因：${top.reason}（${top.count} 项）` : '')
}

export function useChainExecution(projectId: Ref<string>) {
  const executing = ref(false)
  const executionId = ref<string | null>(null)
  const stepStates = ref<StepState[]>(buildInitialSteps())
  const totalDurationMs = ref<number | null>(null)
  const executionStatus = ref<string>('')
  const conflictMessage = ref('')

  // SSE 相关（createSSE = fetch 流，自带 Authorization；原生 EventSource 不能带头，见 subscribeProgress）
  let eventSource: SSEConnection | null = null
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

      // 订阅 SSE 进度
      subscribeProgress(result.execution_id)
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

  /** 订阅 SSE 进度流 */
  function subscribeProgress(execId: string) {
    if (eventSource) {
      eventSource.close()
      eventSource = null
    }

    // 🔴 旧实现：原生 EventSource + `?token=` 查询参数。该端点只认 Bearer 头（`get_current_user`，
    //    `?token=` 实测 401）⇒ 进度流从未连上；且后端按 `event: step_started` 等**具名事件**推送、载荷不带
    //    type，EventSource.onmessage 只收无名事件 ⇒ 即便连上也收不到。createSSE = fetch 流（带 Authorization），
    //    按事件名分派；用事件名补齐 type（终止事件 chain_completed 靠它识别）。
    const conn = createSSE(chainWorkflow.progress(projectId.value, execId), { maxRetries: 0 })
    eventSource = conn

    conn.onMessage((data, event) => {
      if (!data || typeof data !== 'object') return
      handleSSEEvent(event ? { ...(data as Record<string, unknown>), type: event } : data)
    })

    conn.onError(() => {
      // SSE 连接断开（可能已完成或网络问题）
      if (eventSource !== conn) return
      conn.close()
      eventSource = null
      // 如果还在执行中，延迟检查最终状态
      if (executing.value) {
        setTimeout(() => checkFinalStatus(execId), 2000)
      }
    })
  }

  /** 处理 SSE 事件 */
  function handleSSEEvent(data: any) {
    const { step, status, type, duration_ms, error_message, summary, total_duration_ms, results } = data

    // 终止事件：全链路完成
    if (type === 'chain_completed') {
      totalDurationMs.value = total_duration_ms || null
      executionStatus.value = 'completed'
      finishExecution(results)
      return
    }

    // 步骤状态更新
    if (step && status) {
      const stepState = stepStates.value.find(s => s.key === step)
      if (stepState) {
        stepState.status = status as StepStatus
        if (duration_ms) stepState.durationMs = duration_ms
        if (error_message) stepState.error = error_message
        if (summary) stepState.summary = summary
      }
    }
  }

  /** 执行完成后的处理 */
  function finishExecution(results?: any) {
    if (eventSource) {
      eventSource.close()
      eventSource = null
    }
    executing.value = false

    // 显示摘要通知
    showCompletionMessage()
    showWorkpaperReceipt(results)
    showPushReceipt(results)
  }

  /** 「公式推送」步的回执：写入 / 未变化 / 跳过与最主要的跳过原因（只报「写入 0 项」会让人以为推送坏了） */
  function showPushReceipt(results?: any) {
    const step = stepStates.value.find((s) => s.key === 'push_formulas')
    const summary = results?.push_formulas?.summary ?? (step?.status === 'completed' ? step.summary : null)
    const text = summarizePushStep(summary)
    if (!text) return
    ElMessage.info({ message: `公式推送：${text}`, duration: 10000, showClose: true })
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

  /**
   * SSE 断开后检查最终状态：链路还在跑就按间隔继续查，直到结束或达到上限。
   * 原实现查一次没结束就把 executing 置 false ⇒ 按钮恢复、进度消失，像是已经完成（实际仍在后台跑）。
   */
  async function checkFinalStatus(execId: string, attempt = 1) {
    if (!executing.value || disposed) return
    try {
      const executions = await api.get<any[]>(chainWorkflow.executions(projectId.value))
      const exec = Array.isArray(executions)
        ? executions.find((e: any) => e.id === execId || e.execution_id === execId)
        : null
      if (exec && (exec.status === 'completed' || exec.status === 'failed' || exec.status === 'partially_failed')) {
        // 从执行记录更新步骤状态
        if (exec.steps) {
          for (const [key, info] of Object.entries(exec.steps as Record<string, any>)) {
            const stepState = stepStates.value.find(s => s.key === key)
            if (stepState && info) {
              stepState.status = (info as any).status || stepState.status
              stepState.durationMs = (info as any).duration_ms
              stepState.error = (info as any).error
              stepState.summary = (info as any).summary
            }
          }
        }
        executionStatus.value = exec.status
        totalDurationMs.value = exec.total_duration_ms || null
        finishExecution()
      } else if (attempt < POLL_MAX_ATTEMPTS) {
        // 仍在执行中（执行记录在链路结束时才落库）：继续等待，进度保持显示
        setTimeout(() => checkFinalStatus(execId, attempt + 1), POLL_INTERVAL_MS)
      } else {
        executing.value = false
        ElMessage.warning('一键生成仍在后台执行，请稍后点「刷新」查看结果')
      }
    } catch {
      if (attempt < POLL_MAX_ATTEMPTS) {
        setTimeout(() => checkFinalStatus(execId, attempt + 1), POLL_INTERVAL_MS)
      } else {
        executing.value = false
      }
    }
  }

  /** 清理 SSE 连接，并停止 SSE 断开后的轮询 */
  function cleanup() {
    disposed = true
    if (eventSource) {
      eventSource.close()
      eventSource = null
    }
  }

  return {
    executing,
    executionId,
    stepStates,
    totalDurationMs,
    executionStatus,
    conflictMessage,
    completedCount,
    failedCount,
    isAllDone,
    executeFullChain,
    resetSteps,
    cleanup,
  }
}
