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
import { ref, computed, watch, type Ref } from 'vue'
import { api } from '@/services/apiProxy'
import { chainWorkflow } from '@/services/apiPaths'
import { formulaHub } from '@/services/apiPaths/formula'
import { ElMessage } from 'element-plus'
import { handleApiError } from '@/utils/errorHandler'
import { summarizeWorkpaperGenerateResult } from '@/utils/workpaperGenerateResult'

export type StepKey =
  | 'recalc_tb'
  | 'generate_workpapers'
  | 'generate_reports'
  | 'generate_notes'
  | 'link_workpapers'
  | 'push_formulas'
  | 'apply_runtime'
  | 'refresh_notes'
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
  link_workpapers: '底稿表间关联',
  push_formulas: '公式推送（底稿 / 附注取数）',
  apply_runtime: '应用公式运行时',
  refresh_notes: '附注从底稿刷新',
}

/** 与后端 formula_hub.refresh.DEFAULT_STEPS 一致。显式传入的其他步骤仍按任务回执显示。 */
export const DEFAULT_REFRESH_STEPS: StepKey[] = [
  'recalc_tb', 'generate_reports', 'link_workpapers', 'push_formulas', 'refresh_notes',
]

const STEP_ORDER: StepKey[] = [
  'recalc_tb', 'generate_workpapers', 'generate_reports', 'generate_notes',
  'link_workpapers', 'push_formulas', 'apply_runtime', 'refresh_notes',
]

/** 与后端 formula_hub.refresh.DEPENDENCIES 一致，缺省步骤不含生成底稿 / 生成附注。 */
const STEP_DEPENDENCIES: Record<StepKey, readonly StepKey[]> = {
  recalc_tb: [],
  generate_workpapers: ['recalc_tb'],
  generate_reports: ['recalc_tb'],
  generate_notes: ['generate_reports'],
  link_workpapers: ['recalc_tb'],
  push_formulas: ['recalc_tb'],
  apply_runtime: ['recalc_tb', 'push_formulas'],
  refresh_notes: ['recalc_tb', 'push_formulas'],
}

/** 调用方没指定步骤时用一键刷新缺省五步；指定了就补依赖并按固定顺序排。 */
export function resolveChainSteps(requested?: readonly StepKey[] | null): StepKey[] {
  if (!requested?.length) return [...DEFAULT_REFRESH_STEPS]
  const wanted = new Set<StepKey>(requested)
  let grew = true
  while (grew) {
    grew = false
    for (const step of [...wanted]) {
      for (const dep of STEP_DEPENDENCIES[step] || []) {
        if (!wanted.has(dep)) {
          wanted.add(dep)
          grew = true
        }
      }
    }
  }
  return STEP_ORDER.filter((step) => wanted.has(step))
}

/** 轮询刷新任务的间隔与上限（链路可能跑几分钟；超过上限仍提示「后台仍在执行」，不假装结束） */
const POLL_INTERVAL_MS = 3000
const POLL_MAX_ATTEMPTS = 200
const TERMINAL_JOB_STATUSES = new Set(['succeeded', 'failed', 'cancelled'])

/** 公式推送步的摘要（后端 chain_orchestrator._step_push_formulas） */
export function summarizePushStep(summary: any): string {
  if (!summary || typeof summary !== 'object') return ''
  if (summary.skipped === true) return ''
  const parts: string[] = []
  if (summary.written != null) parts.push(`写入 ${summary.written} 项`)
  if (summary.unchanged != null) parts.push(`未变化 ${summary.unchanged} 项`)
  if (summary.kept) parts.push(`保留 ${summary.kept} 项`)
  if (summary.skipped) parts.push(`跳过 ${summary.skipped} 项`)
  const top = Array.isArray(summary.top_skip_reasons) ? summary.top_skip_reasons[0] : null
  // 写进已裁剪页签的格：照常写入，只如实列出（spec trim-refresh-sampling-defect-closure R2.2）
  const trimmed = Number(summary.trimmed_write_count) || 0
  const trimmedSheets = Array.isArray(summary.trimmed_writes)
    ? [...new Set(summary.trimmed_writes.map((t: any) => t?.sheet_code).filter(Boolean))].join('、') : ''
  return parts.join('，') + (top?.reason ? `；跳过最多的原因：${top.reason}（${top.count} 项）` : '')
    + (trimmed ? `；${trimmed} 格写进了已裁剪的页签${trimmedSheets ? `（${trimmedSheets} 等）` : ''}` : '')
}

/** 跳过原因分层标签（后端 skip_classification.CATEGORY_LABELS 同口径） */
const SKIP_CATEGORY_LABELS: Record<string, string> = {
  design: '设计性跳过',
  data: '数据缺口',
  config: '配置缺口',
  conflict: '并发冲突',
  blocked: '归属拒写',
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

/** 底稿表间关联步的一行回执。整步跳过时摘要是 `{skipped: true}`，不当科目数报。 */
export function summarizeLinkageStep(summary: any): string {
  if (!summary || typeof summary !== 'object' || summary.skipped === true) return ''
  const counts = summary.counts && typeof summary.counts === 'object' ? summary.counts : {}
  const parts: string[] = []
  if (counts.linked != null) parts.push(`写入 ${counts.linked} 个科目`)
  if (counts.unchanged != null) parts.push(`未变化 ${counts.unchanged} 个科目`)
  if (counts.skipped != null) parts.push(`跳过 ${counts.skipped} 个科目`)
  if (summary.linkage_status === 'partially_failed') parts.push('有科目关联失败')
  const cats = summarizeSkipCategories({ skip_categories: summary.skip_categories || linkageSkipCategories(summary.results) })
  if (cats) parts.push(cats)
  return parts.join('，')
}

export function refreshReviewText(steps: Array<{ status?: string; summary?: unknown }>): string {
  const counts = { data: 0, config: 0, conflict: 0, blocked: 0, other: 0 }
  let warnings = 0
  let pending = 0
  for (const step of steps) {
    if (step.status !== 'completed' || !step.summary) continue
    const summary = step.summary as Record<string, unknown>
    const cats = (summary.skip_categories ?? linkageSkipCategories(summary.results)) as Record<string, number>
    for (const key of ['data', 'config', 'conflict', 'blocked', 'other'] as const) counts[key] += Number(cats[key]) || 0
    if (Array.isArray(summary.warnings)) warnings += summary.warnings.length
    pending += Number(summary.pending_count) || 0
  }
  return [summarizeSkipCategories({ skip_categories: counts }), warnings && `告警 ${warnings} 条`, pending && `未接入 ${pending} 张底稿`].filter(Boolean).join('，')
}

function linkageSkipCategories(results: unknown): Record<string, number> {
  const cats: Record<string, number> = {}
  if (!Array.isArray(results)) return cats
  for (const item of results) {
    if (!item || typeof item !== 'object') continue
    const status = String((item as { status?: unknown }).status || '')
    if (status !== 'skipped' && status !== 'failed' && status !== 'conflict') continue
    const reason = String((item as { reason?: unknown }).reason || '')
    const key = status === 'conflict' ? 'conflict'
      : reason.includes('未登记') ? 'design'
      : (reason.includes('没有该底稿') || reason.includes('还没有行')) ? 'data'
      : 'other'
    cats[key] = (cats[key] || 0) + 1
  }
  return cats
}

/** 附注从底稿刷新步的一行回执。 */
export function summarizeNotesStep(summary: any): string {
  if (!summary || typeof summary !== 'object' || summary.skipped === true) return ''
  const parts: string[] = []
  if (summary.synced_sections != null) parts.push(`写入 ${summary.synced_sections} 章`)
  else if (summary.section_count != null) parts.push(`涉及 ${summary.section_count} 章`)
  if (summary.provider_count != null) parts.push(`执行 ${summary.provider_count} 个取数`)
  if (summary.pending_count) parts.push(`未接入 ${summary.pending_count} 张底稿`)
  const cats = summarizeSkipCategories(summary)
  if (cats) parts.push(cats)
  const notice = Array.isArray(summary.notices) ? summary.notices.find((item: unknown) => item) : null
  if (notice) parts.push(String(notice))
  return parts.join('，')
}

/** 进度条上一步的短回执。没有可展示的摘要时返回空串。 */
export function summarizeRefreshStep(key: string, summary: any): string {
  if (key === 'push_formulas') {
    const text = summarizePushStep(summary)
    const cats = summarizeSkipCategories(summary)
    return text && cats ? `${text}（${cats}）` : text
  }
  if (key === 'link_workpapers') return summarizeLinkageStep(summary)
  if (key === 'refresh_notes') return summarizeNotesStep(summary)
  if (key === 'generate_reports' && summary && typeof summary === 'object' && summary.coverage != null) {
    return `报表覆盖率 ${summary.coverage}%`
  }
  if (key === 'recalc_tb' && summary && typeof summary === 'object' && summary.recalculated) return '试算表已重算'
  return ''
}

export interface FormulaReview {
  category: 'data' | 'config'
  reason: string
  count: number
  rules: string[]
  wp_codes?: string[]
  missing_year?: number | null
  targets?: { rule_id: string; wp_code: string; sections: string[]; tables: string[] }[]
}

interface DashboardReceipt {
  summary: string
  details: string[]
  warning: boolean
  review?: FormulaReview[]
  retryable?: boolean
}

function dashboardReceipt(steps: StepState[], status: string, duration: number | null, error?: string): DashboardReceipt {
  const rows = DEFAULT_REFRESH_STEPS.map(key => steps.find(s => s.key === key) ?? { key, label: STEP_LABELS[key], status: 'pending' } as StepState)
  const completed = rows.filter(s => s.status === 'completed')
  const failed = rows.filter(s => s.status === 'failed').length
  const skipped = rows.filter(s => s.status === 'skipped').length
  const success = ['completed', 'succeeded'].includes(status) && completed.length === rows.length
  const title = status === 'cancelled' ? '已取消' : success ? '完成'
    : completed.length && completed.length < rows.length ? '部分完成' : '失败'
  const parts = [`一键刷新${title}`, `${completed.length}/${rows.length} 步`]
  if (failed) parts.push(`失败 ${failed} 步`)
  if (skipped) parts.push(`跳过 ${skipped} 步`)
  const push = completed.find(s => s.key === 'push_formulas')?.summary as Record<string, unknown> | undefined
  const notes = completed.find(s => s.key === 'refresh_notes')?.summary as Record<string, unknown> | undefined
  const categories = push?.skipped !== true ? push?.skip_categories as Record<string, number> | undefined : undefined
  const data = Number(categories?.data) || 0
  const config = Number(categories?.config) || 0
  const pending = data + config
  if (pending) parts.push(`公式待核对 ${pending} 项（数据 ${data}、配置 ${config}）`)
  if (push && push.skipped !== true) {
    for (const [key, label] of Object.entries({ written: '公式写入', unchanged: '未变化', kept: '保护保留', skipped: '跳过' })) {
      if (typeof push[key] === 'number') parts.push(`${label} ${push[key]} 项`)
    }
  }
  if (typeof notes?.synced_sections === 'number') parts.push(`附注写入 ${notes.synced_sections} 章`)
  if (typeof duration === 'number') parts.push(`耗时 ${(duration / 1000).toFixed(1)} 秒`)
  const details = rows.map(step => {
    const state = { completed: '已完成', skipped: '已跳过', failed: '失败', pending: '未返回结果', running: '未完成' }[step.status]
    const summary = step.key === 'push_formulas' && pending ? { ...push, top_skip_reasons: [] } : step.summary
    const detail = step.status === 'completed' ? summarizeRefreshStep(step.key, summary) : step.error || step.reason
    return `${step.label}：${state}${detail ? `（${detail}）` : ''}`
  })
  if (error && !rows.some(s => s.error === error)) details.push(error)
  const review = pending ? (Array.isArray(push?.skip_review) ? push.skip_review : []) : undefined
  const retryable = failed > 0 || (status === 'failed' && completed.length < rows.length)
  return { summary: parts.join(' · '), details, warning: !success || pending > 0, review, retryable }
}

export function useChainExecution(projectId: Ref<string>, options: { inlineReceipt?: boolean; year?: Ref<number | null> } = {}) {
  const receipt = ref<ReturnType<typeof dashboardReceipt> | null>(null)
  let generation = 0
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
    return DEFAULT_REFRESH_STEPS.map(key => ({
      key,
      label: STEP_LABELS[key],
      status: 'pending' as StepStatus,
    }))
  }

  if (options.inlineReceipt) {
    watch([projectId, () => options.year?.value], () => {
      generation++
      executing.value = false
      executionId.value = null
      resetSteps()
    }, { flush: 'sync' })
  }

  function resetSteps() {
    receipt.value = null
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
    if (executing.value || disposed) return

    const token = ++generation
    executing.value = true
    resetSteps()
    if (steps?.length) {
      stepStates.value = resolveChainSteps(steps).map((key) => ({
        key,
        label: STEP_LABELS[key],
        status: 'pending' as StepStatus,
      }))
    }

    try {
      const body: Record<string, any> = { year, force }
      if (steps && steps.length > 0) {
        body.steps = steps
      }

      const result = await api.post<ChainExecutionResult>(
        chainWorkflow.executeFullChain(projectId.value),
        body,
      )

      if (token !== generation || disposed) return
      executionId.value = result.execution_id
      executionStatus.value = result.status

      // spec formula-hub-data-chain-closure R1.5：全链路改为公式管理数据中枢的耐久刷新任务，按 job_id 轮询进度
      void pollHubJob(result.job_id || result.execution_id, token)
    } catch (err: any) {
      if (token !== generation || disposed) return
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

  /** 重试失败/因依赖跳过的步骤：后端重建统一刷新任务后继续轮询 */
  async function retryFailed() {
    if (!projectId.value || !executionId.value || executing.value || disposed) return
    const token = ++generation
    executing.value = true
    receipt.value = null
    stepStates.value = buildInitialSteps()
    try {
      const res: any = await api.post(chainWorkflow.retry(projectId.value, executionId.value))
      if (token !== generation || disposed) return
      const jobId = res?.job_id || res?.execution_id
      executionId.value = jobId
      executionStatus.value = res?.status || 'queued'
      void pollHubJob(jobId, token)
    } catch (err: any) {
      if (token !== generation || disposed) return
      executing.value = false
      handleApiError(err, '重试失败步骤')
    }
  }

  /** 任务回执里有哪些步，进度条就显示哪些步。没跑的步骤不要留在「等待」。 */
  function applyHubSteps(job: any) {
    const steps = job?.result_ref?.steps as Record<string, any> | undefined
    const present = steps && typeof steps === 'object' ? Object.keys(steps) : []
    if (present.length) {
      const requested = Array.isArray(job.result_ref?.order) ? job.result_ref.order as string[] : []
      const ordered = [
        ...STEP_ORDER.filter((key) => present.includes(key)),
        ...requested.filter((key) => present.includes(key) && !STEP_ORDER.includes(key as StepKey)),
        ...present.filter((key) => !STEP_ORDER.includes(key as StepKey) && !requested.includes(key)),
      ]
      stepStates.value = ordered.map((key) => {
        const info = steps![key] || {}
        const known = key as StepKey
        return {
          key: known,
          label: STEP_LABELS[known] || (typeof info.label === 'string' ? info.label : key),
          status: info.status === 'partially_failed' ? 'failed' : (info.status as StepStatus) || 'pending',
          durationMs: info.duration_ms,
          error: info.error,
          reason: info.reason || undefined,
          summary: info.summary,
        }
      })
      return
    }
    for (const state of stepStates.value) {
      if (job?.stage === state.key && state.status === 'pending') state.status = 'running'
    }
  }

  /** 轮询中枢刷新任务直到结束（后台耐久执行，页面离开不影响任务本身） */
  async function pollHubJob(jobId: string, token: number, attempt = 1): Promise<void> {
    if (!executing.value || disposed || !jobId || token !== generation) return
    try {
      const data: any = await api.get(formulaHub.refreshJob(projectId.value, jobId), { _dedupe: false } as any)
      if (token !== generation || disposed) return
      const job = data?.job
      applyHubSteps(job)
      if (job && TERMINAL_JOB_STATUSES.has(job.status)) {
        const chainStatus = job.result_ref?.status
        executionStatus.value = job.status === 'cancelled' ? 'cancelled'
          : job.status === 'failed' && chainStatus !== 'partially_failed' ? 'failed' : (chainStatus || job.status)
        totalDurationMs.value = job.result_ref?.total_duration_ms ?? null
        consolidatedNotice.value = job.result_ref?.consolidated_notice || ''
        if (options.inlineReceipt && !consolidatedNotice.value) {
          executing.value = false
          receipt.value = dashboardReceipt(stepStates.value, job.status === 'succeeded' ? executionStatus.value : job.status, totalDurationMs.value, job.error_message)
          return
        }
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
    if (token !== generation || disposed) return
    if (attempt < POLL_MAX_ATTEMPTS) {
      setTimeout(() => pollHubJob(jobId, token, attempt + 1), POLL_INTERVAL_MS)
    } else {
      executing.value = false
      if (options.inlineReceipt) {
        receipt.value = { summary: '刷新状态查询超时，执行结果未知', details: ['后台任务可能仍在运行，请核对任务状态后再提交。'], warning: true }
      } else ElMessage.warning('一键生成仍在后台执行，请稍后点「刷新」查看结果')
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
    showStepReceipt(results, 'link_workpapers', '底稿表间关联', summarizeLinkageStep)
    showStepReceipt(results, 'refresh_notes', '附注刷新', summarizeNotesStep)
  }

  function showStepReceipt(
    results: any,
    key: StepKey,
    title: string,
    summarize: (summary: any) => string,
  ) {
    const info = results?.[key]
    const step = stepStates.value.find((item) => item.key === key)
    const summary = info ? (info.status === 'completed' ? info.summary : null)
      : (step?.status === 'completed' ? step.summary : null)
    const text = summarize(summary)
    if (!text) return
    ElMessage.info({ message: `${title}：${text}`, duration: 8000, showClose: true })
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
    const skipped = stepStates.value.filter(s => s.status === 'skipped').length
    const total = stepStates.value.length

    const review = refreshReviewText(stepStates.value)
    if (executionStatus.value === 'cancelled') {
      ElMessage.warning('一键刷新已取消')
    } else if (executionStatus.value === 'failed' && !failed) {
      ElMessage.error('一键刷新失败，请检查任务回执')
    } else if (!failed && review) {
      ElMessage.warning(`一键刷新完成：${completed}/${total} 步成功，待检查：${review}${skipped ? `，${skipped} 步跳过` : ''}`)
    } else if (failed === 0 && skipped === 0) {
      ElMessage.success(`一键刷新完成：${completed}/${total} 步成功`)
    } else if (failed === 0) {
      ElMessage.warning(`一键刷新完成：${completed} 步成功，${skipped} 步跳过`)
    } else if (completed > 0 || skipped > 0) {
      ElMessage.warning(`一键刷新部分完成：${completed} 成功，${skipped} 跳过，${failed} 失败`)
    } else {
      ElMessage.error(`一键刷新失败：${failed} 步失败`)
    }
  }

  /** 组件卸载：停止轮询（任务本身在后台继续） */
  function cleanup() {
    disposed = true
  }

  return {
    executing,
    receipt,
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
    retryFailed,
    resetSteps,
    cleanup,
  }
}
