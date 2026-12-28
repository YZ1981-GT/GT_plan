/**
 * useConsolRefreshTracking — 一键刷新进度追踪与附注重读编排。
 *
 * 从 ConsolidationIndex.vue 抽取的 composable，职责：
 * - SSE 订阅 + 轮询兜底（EH6）
 * - 幂等异步 finish（树/报表刷新 + 附注持久化重读）
 * - tree / note 独立状态管理
 * - 严格身份过滤（job_id + project_id + year）
 * - steps_skipped 精确区分跳过与成功
 *
 * 设计：consol-note-node-refresh-and-formula-orchestration §六
 */
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { consolidation as P_consol } from '@/services/apiPaths'
import { subscribeProjectEvent, type ProjectEventSubscription } from '@/services/sse/projectEventStream'
import { eventBus } from '@/utils/eventBus'

export type RefreshPartStatus = 'pending' | 'done' | 'failed' | 'skipped'

export interface RefreshContext {
  projectId: string
  year: number
  nodeKey: string
  sectionId: string
  navigationEpoch?: number
}

export interface RefreshTrackingState {
  tree: RefreshPartStatus
  note: RefreshPartStatus
  noteReason: string
  treeReason: string
}

export interface RefreshProgress {
  visible: boolean
  step: string
  current: number
  total: number
  node: string
}

/** 创建刷新追踪 composable 需要的外部回调。 */
export interface RefreshTrackingDeps {
  /** 刷新报表视图。 */
  reloadReportView: () => void | Promise<void>
  /** 加载企业树，返回是否成功。 */
  loadGroupTree: () => Promise<boolean>
  onSettled?: () => void
  /** 当前页面是否仍属于本次冻结的项目和年度。 */
  isContextCurrent: (context: RefreshContext) => boolean
  /** 重新读取附注章节（向子组件代理）。 */
  reloadNoteForRefresh: (context: RefreshContext) => Promise<any>
  /** 捕获当前刷新上下文快照；年度未就绪为 null。 */
  captureRefreshContext: () => RefreshContext | null
  /** 当前活跃 tab 名。 */
  getActiveTab: () => string
}

export function useConsolRefreshTracking(deps: RefreshTrackingDeps) {
  const state = reactive<RefreshTrackingState>({
    tree: 'pending',
    note: 'pending',
    noteReason: '',
    treeReason: '',
  })

  const progress = reactive<RefreshProgress>({
    visible: false, step: '', current: 0, total: 0, node: '',
  })

  let subs: ProjectEventSubscription[] = []
  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let settled = false
  let generation = 0

  function clearTransport() {
    for (const s of subs) s.close()
    subs = []
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
  }

  function stop() {
    receipt.value = null
    generation += 1
    settled = true
    clearTransport()
  }

  const stepLabels: Record<string, string> = {
    tree: '构建合并树', worksheet: '刷新合并工作表', trial: '重算合并试算',
    reconcile: '核对合并结果', report: '生成合并报表', notes: '刷新合并附注',
  }
  type RefreshMetrics = {
    nodes_refreshed?: number
    duration_ms?: number
    reconciliation?: { is_reconciled: boolean; diff_count: number } | null
  }
  type Terminal = RefreshMetrics & {
    result?: RefreshMetrics | null
    operation_status?: string
    errors?: { step?: string; error?: string; message?: string }[]
  }
  const receipt = ref<{ summary: string; details: string[]; warning: boolean } | null>(null)

  function buildReceipt(data: Terminal, ok: boolean, steps: string[], skipped: string[], message?: string) {
    const { nodes_refreshed: nodes, duration_ms: ms, reconciliation: check } = data.result ?? data
    const errors = Array.isArray(data.errors) ? data.errors : []
    const names = Object.keys(stepLabels)
    const done = names.filter(name => steps.includes(name) && !skipped.includes(name) && !errors.some(e => e.step === name))
    const partial = data.operation_status === 'partial' || errors.length > 0 || done.length !== names.length
    const title = !ok ? '全量刷新失败' : partial ? '全量刷新部分完成' : '全量刷新完成'
    const parts = [title, `${done.length}/${names.length} 步`]
    if (typeof nodes === 'number') parts.push(`${nodes} 个节点`)
    const balanced = done.includes('reconcile') && check?.is_reconciled === true && check.diff_count === 0
    if (balanced) parts.push('对账无差异')
    else if (done.includes('reconcile') && check && check.diff_count > 0) parts.push(`对账差异 ${check.diff_count} 项`)
    else parts.push(check?.is_reconciled === false ? '对账未通过' : '无对账结果')
    if (typeof ms === 'number' && ms >= 0) {
      const seconds = Math.round(ms / 1000)
      const minutes = Math.floor(seconds / 60)
      parts.push(`耗时 ${minutes ? `${minutes} 分 ` : ''}${seconds % 60} 秒`)
    }
    const details = names.map(name => {
      const failure = errors.find(e => e.step === name)
      const status = failure ? `失败（${failure.error || failure.message || '未知错误'}）`
        : skipped.includes(name) ? '已跳过' : done.includes(name) ? '已完成' : '未完成'
      return `${stepLabels[name]}：${status}`
    })
    for (const e of errors) {
      if (!e.step || !names.includes(e.step)) details.push(e.error || e.message || '未知错误')
    }
    if (!ok && !errors.length && message) details.push(message)
    return { summary: parts.join(' · '), details, warning: !ok || partial || !balanced }
  }

  let latestStep = -1
  const completedSteps = new Set<string>()

  function updateProgress(data: any) {
    const queued = data.status === 'queued'
    const step = data.current_step || data.step || ''
    const order = queued ? -1 : Object.keys(stepLabels).indexOf(step) + 1
    if (order < latestStep) return
    latestStep = order
    if (Array.isArray(data.steps_completed)) {
      for (const name of data.steps_completed) completedSteps.add(name)
    } else if (data.status === 'completed' && step) {
      completedSteps.add(step)
    }
    progress.step = queued ? '等待执行' : stepLabels[step] || '准备执行'
    progress.current = completedSteps.size
    progress.total = Number(data.total ?? data.total_steps) || progress.total
    progress.node = data.current_node || progress.node
  }

  /**
   * 幂等终态处理器（SSE 和轮询共用）：先刷新树/报表，再重读当前附注章节。
   * 附注持久化 GET 是完成证据；只有 done 才标 note.done（ADR-CNFO-002）。
   */
  async function finish(
    ok: boolean, msg: string | undefined,
    stepsCompleted: string[] | undefined, stepsSkipped: string[] | undefined,
    context: RefreshContext,
    token: number,
    terminal?: Terminal,
  ) {
    if (token !== generation || settled) return
    const settleOuter = () => {
      if (token === generation) deps.onSettled?.()
    }
    if (!deps.isContextCurrent(context)) {
      settled = true
      clearTransport()
      settleOuter()
      return
    }
    const canContinue = () => {
      if (token !== generation) return false
      if (!deps.isContextCurrent(context)) {
        settleOuter()
        return false
      }
      return true
    }
    settled = true
    clearTransport()
    progress.visible = false
    receipt.value = terminal
      ? buildReceipt(terminal, ok, stepsCompleted ?? [], stepsSkipped ?? [], msg)
      : { summary: '刷新状态查询超时，执行结果未知', details: ['后台任务可能仍在运行，请核对任务状态后再提交。'], warning: true }

    if (!ok) {
      state.tree = 'failed'
      state.treeReason = msg || '未知错误'
      state.note = 'failed'
      state.noteReason = msg || '未知错误'
      if (msg) ElMessage.error(msg)
      deps.onSettled?.()
      return
    }

    // 树完成判定
    const steps = Array.isArray(stepsCompleted) ? stepsCompleted : []
    state.tree = steps.includes('tree') ? 'done' : 'failed'
    state.treeReason = steps.includes('tree') ? '' : '建树步骤未完成'

    // 先提交 fresh 企业树，再按 fresh nodeKey 重读当前报表；反向顺序会被树提交取消。
    let treeOk = true
    try {
      treeOk = await deps.loadGroupTree()
      if (!canContinue()) return
      if (treeOk && deps.getActiveTab() === 'consol_report') {
        await deps.reloadReportView()
      }
    } catch { treeOk = false }
    if (!canContinue()) return
    if (!treeOk) {
      if (state.tree === 'done') state.tree = 'failed'
      state.treeReason = '企业树加载或切换未完成'
      state.note = 'skipped'
      state.noteReason = '企业树未提交，已保留当前附注和未保存修改'
      ElMessage.warning('一键刷新完成，但企业树未提交；当前附注未重读，以保护未保存修改')
      settleOuter()
      return
    }

    // 附注持久化重读
    if (!canContinue()) return
    const skipped = Array.isArray(stepsSkipped) ? stepsSkipped : []
    if (skipped.includes('notes')) {
      state.note = 'skipped'
      state.noteReason = '附注步骤被后端跳过（V2 未启用）'
    } else if (!steps.includes('notes')) {
      state.note = 'failed'
      state.noteReason = '附注步骤未完成'
    } else {
      try {
        const currentCtx = deps.captureRefreshContext()
        const sameNavigation = context.navigationEpoch == null
          || currentCtx?.navigationEpoch === context.navigationEpoch
        const noteContext = currentCtx && sameNavigation
          && currentCtx.projectId === context.projectId
          && currentCtx.year === context.year
          ? {
              ...currentCtx,
              sectionId: context.sectionId || currentCtx.sectionId,
              navigationEpoch: context.navigationEpoch,
            }
          : context
        const noteResult = await deps.reloadNoteForRefresh(noteContext)
        if (!canContinue()) return
        if (noteResult?.status === 'done') {
          state.note = 'done'
          state.noteReason = ''
        } else if (noteResult?.status === 'stale') {
          state.note = 'skipped'
          state.noteReason = noteResult?.reason || '刷新期间合并节点已切换'
        } else if (noteResult?.status === 'skipped') {
          state.note = 'skipped'
          state.noteReason = noteResult?.reason || '刷新开始时未选择附注章节'
        } else {
          state.note = 'failed'
          state.noteReason = noteResult?.reason || '附注章节重读失败'
        }
      } catch {
        state.note = 'failed'
        state.noteReason = '附注章节重读异常'
      }
    }

    // 综合提示
    if (!canContinue()) return
    const noteOk = state.note === 'done' || state.note === 'skipped'
    if (noteOk && receipt.value?.warning) {
      ElMessage.warning(receipt.value.summary)
    } else if (noteOk) {
      ElMessage.success(msg || '一键刷新完成')
    } else {
      ElMessage.warning(`一键刷新完成，但附注重读${state.note === 'failed' ? '失败' : '跳过'}：${state.noteReason}`)
    }
    eventBus.emit('consol-refresh-done', { projectId: context.projectId, year: context.year })
    deps.onSettled?.()
  }

  /** 启动追踪：订阅 SSE 进度 + 轮询兜底。 */
  function start(jobId: string, context: RefreshContext, status = 'queued') {
    clearTransport()
    const token = ++generation
    settled = false
    receipt.value = null
    latestStep = -1
    completedSteps.clear()
    Object.assign(progress, { visible: true, step: status === 'running' ? '准备执行' : '等待执行', current: 0, total: 0, node: '' })
    state.tree = 'pending'
    state.treeReason = ''
    state.note = 'pending'
    state.noteReason = ''

    function settle(data: any, ok: boolean) {
      const steps = Array.isArray(data.steps_completed) ? data.steps_completed : []
      const skipped = Array.isArray(data.steps_skipped) ? data.steps_skipped : []
      const error = data.errors?.[0]
      const message = ok ? '一键刷新完成' : `一键刷新失败：${data.error || error?.error || error?.message || '未知错误'}`
      return finish(ok, message, steps, skipped, context, token, data)
    }

    // SSE
    try {
      const onEvent = (data: any, eventName?: string) => {
        if (token !== generation || settled) return
        if (!data) return
        if (!data.job_id || data.job_id !== jobId) return
        if (data.project_id && String(data.project_id) !== context.projectId) return
        if (data.year && Number(data.year) !== context.year) return
        if (eventName === 'consol.refresh.progress') {
          if (deps.isContextCurrent(context)) updateProgress(data)
        } else if (eventName === 'consol.refresh.completed' || eventName === 'consol.refresh.error') {
          settle(data, eventName === 'consol.refresh.completed').catch(() => {})
        }
      }
      for (const ev of ['consol.refresh.progress', 'consol.refresh.completed', 'consol.refresh.error']) {
        subs.push(subscribeProjectEvent(context.projectId, ev, onEvent))
      }
    } catch { /* 订阅失败不致命，靠轮询兜底 */ }

    // 轮询兜底
    if (!jobId) return
    let polls = 0
    const poll = async () => {
      if (token !== generation || settled) return
      polls += 1
      try {
        const st: any = await api.get(P_consol.refreshStatus(context.projectId, context.year, jobId))
        if (token !== generation || settled) return
        if ((st?.status === 'queued' || st?.status === 'running') && deps.isContextCurrent(context)) {
          updateProgress(st)
        }
        if (st?.status === 'completed' || st?.status === 'failed') {
          await settle(st, st.status === 'completed')
          return
        }
      } catch { /* 单次轮询失败忽略 */ }
      if (polls < 120 && token === generation && !settled) {
        pollTimer = setTimeout(poll, 3000)
      } else if (token === generation && !settled) {
        await finish(
          false,
          '一键刷新状态查询超时，请稍后重试',
          undefined,
          undefined,
          context,
          token,
        )
      }
    }
    pollTimer = setTimeout(poll, 3000)
  }

  return { state, progress, receipt, start, stop }
}
