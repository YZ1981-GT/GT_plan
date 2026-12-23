/**
 * useNoteRefresh — 从底稿刷新 / 手动重试 / stale 重算 + 差异化提示文案
 *
 * 从 DisclosureEditor.vue 抽取，保持原有语义不变。
 * 包含组① 的「已刷新 / 需手动重填」差异化提示逻辑（Req 2.8, 2.9, 1.4）。
 */
import { ref, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import { refreshDisclosureFromWorkpapers, refreshDisclosureSection, type RefreshFromWorkpapersResult } from '@/services/commonApi'
import { api } from '@/services/apiProxy'
import { formulaHub } from '@/services/apiPaths/formula'
import { newUuid } from '@/utils/uuid'
import { handleApiError } from '@/utils/errorHandler'
import { describeWorkpaperPull, pullFromWorkpapers, type HeadlessSyncOutcome } from './noteWorkpaperPull'
import { runHeadlessDisclosure } from './noteHeadlessDisclosure'

/** 刷新回执里附注公式的差异计数（底稿投影表上预设公式与底稿值不一致、保留底稿值；spec note-chain-followup-optimizations）。 */
type RefreshResultWithFormulaDiffers = RefreshFromWorkpapersResult & { formula_differs?: number }

/** 统一刷新耐久任务的回执（`GET /formula-hub/refresh/{job_id}` 的 `job.result_ref`）。 */
interface HubRefreshResultRef {
  status?: string
  steps?: Record<string, { label?: string; status?: string; summary?: Record<string, unknown>; reason?: string | null }>
}
// 复用「跳转至披露表」的同一套章节判定函数，消除跳转/刷新两套硬编码映射漂移（单一真源）
import {
  isD1NotesReceivableNoteSection,
  isD2AccountsReceivableNoteSection,
  isD3PrepaymentNoteSection,
  isD4RevenueNoteSection,
  isD5ReceivablesFinancingNoteSection,
  isD6ContractAssetNoteSection,
  isD7ContractLiabilityNoteSection,
  isG14CreditImpairmentNoteSection,
  isH1FixedAssetNoteSection,
  isH5OilGasAssetNoteSection,
  isH8RouNoteSection,
  isH9LeaseLiabilityNoteSection,
  isH10AssetDisposalNoteSection,
  isI1IntangibleNoteSection,
  isI5OtherNoncurrentNoteSection,
  isK1OtherReceivableNoteSection,
  isN1DeferredTaxNoteSection,
  isN2TaxesPayableNoteSection,
  isN4TaxesAndSurchargesNoteSection,
  isN5IncomeTaxExpenseNoteSection,
  isH2CipNoteSection,
  isF3NotesPayableNoteSection,
  isG8OtherEquityInstrumentNoteSection,
  isG9OtherNoncurrentFinancialNoteSection,
  isG12HedgingGainsNoteSection,
} from './noteDisclosureJump'

export interface UseNoteRefreshOptions {
  projectId: ComputedRef<string> | Ref<string>
  year: ComputedRef<number> | Ref<number>
  currentNote: Ref<{ note_section: string } | null>
  fetchDetail: (noteSection: string) => Promise<void>
  fetchTree: () => Promise<void>
  /** 触发试算表重算；返回后端 stale 收敛结果（cleared/refilled/kept_stale）供提示 */
  staleRecalc: () => Promise<{ cleared?: number; refilled?: number; kept_stale?: number } | null | void>
  /** 清空全部章节详情缓存（「全部刷新」用，使所有章节都反映最新科目数据而非仅当前节） */
  invalidateAllCache?: () => void
  /**
   * 可写态（partner-manager-edit-permission）。
   * 缺省时按既有行为（不受限），提供时底稿保存事件仅可写时刷新，403 不置 syncError。
   */
  canWrite?: ComputedRef<boolean> | Ref<boolean>
}

export interface WorkpaperPullSummary {
  lines: string[]
  warn: boolean
  /** prepare、push 与离屏同步均未出现失败；合法跳过和人工保护不算失败。 */
  complete: boolean
}

export interface UseNoteRefreshReturn {
  refreshLoading: Ref<boolean>
  refreshAllLoading: Ref<boolean>
  syncError: Ref<boolean>
  onRefreshFromWP: () => Promise<void>
  onRefreshAll: () => Promise<void>
  onManualRefresh: () => Promise<void>
  onStaleRecalc: () => Promise<void>
  /** 只执行 prepare→headless→push；调用方随后执行 refill→note formulas。 */
  syncFromWorkpaperDisclosures: (section: string | null) => Promise<WorkpaperPullSummary>
  /** 与上项相同，但显式冻结项目/年度，供首次生成跨请求编排使用。 */
  syncFromWorkpaperDisclosuresFor: (projectId: string, year: number, section: string | null) => Promise<WorkpaperPullSummary>
  showRefreshResultMessage: (result: RefreshFromWorkpapersResult, extra?: { lines: string[]; warn: boolean }) => void
  onWorkpaperSaved: (payload: { projectId: string }) => void
  onDisclosureNoteTextUpdated: (payload: Record<string, unknown>) => void
}

export function useNoteRefresh(options: UseNoteRefreshOptions): UseNoteRefreshReturn {
  const { projectId, year, currentNote, fetchDetail, fetchTree, staleRecalc, invalidateAllCache, canWrite } = options

  const refreshLoading = ref(false)
  const refreshAllLoading = ref(false)
  const syncError = ref(false)
  let syncDebounceTimer: ReturnType<typeof setTimeout> | null = null

  /**
   * 刷新结果差异化提示（Req 2.8, 2.9, 1.4）
   * GT 紫令牌通过 customClass: 'gt-msg-purple' 实现
   */
  function showRefreshResultMessage(
    result: RefreshFromWorkpapersResult,
    extra: { lines: string[]; warn: boolean } = { lines: [], warn: false },
  ) {
    const cellsUpdated = result?.cells_updated ?? 0
    const textOnlySections = result?.text_only_sections ?? []
    const errors = result?.errors ?? []
    const recomputedSections = result?.recomputed_sections ?? result?.sections_recomputed ?? []
    const failedSections = result?.failed_sections ?? []
    const clearedSections = result?.cleared_sections ?? []
    const failureMessages = errors.length > 0 ? errors : failedSections.map((section) => `${section} 计算失败`)
    let type: 'success' | 'info' | 'warning' = 'info'
    let message: string
    let duration = 3000

    if (failureMessages.length > 0) {
      // 有错误时优先提示错误；failed_sections 即使旧 errors 为空也不能冒充成功
      type = 'warning'
      duration = 5000
      message = `刷新完成，${failedSections.length || failureMessages.length} 个章节取数失败：${failureMessages.slice(0, 3).join('；')}${failureMessages.length > 3 ? '…' : ''}`
    } else if (cellsUpdated > 0) {
      type = 'success'
      duration = 4000
      message = `已刷新 ${cellsUpdated} 个单元格`
      // 存在纯文本章节需手动重填
      if (textOnlySections.length > 0) {
        const sectionNames = textOnlySections.slice(0, 5).join('、')
        const suffix = textOnlySections.length > 5 ? '等' : ''
        message += `；以下章节需手动重填：${sectionNames}${suffix}`
      }
    } else if (recomputedSections.length > 0) {
      type = 'success'
      duration = 4000
      message = `已重新计算 ${recomputedSections.length} 个章节，数据未变化`
      if (clearedSections.length > 0) message += `；已清除 ${clearedSections.length} 个过期标记`
    } else if (textOnlySections.length > 0) {
      duration = 4000
      const sectionNames = textOnlySections.slice(0, 5).join('、')
      const suffix = textOnlySections.length > 5 ? '等' : ''
      message = `数据已是最新，无需刷新；以下章节需手动重填：${sectionNames}${suffix}`
    } else {
      message = '数据已是最新，无需刷新'
    }

    // 底稿披露表的数是这些表的权威：预设公式结果对不上时不改写，提示用户核对（右键单元格可看最终来源）
    const formulaDiffers = Number((result as RefreshResultWithFormulaDiffers)?.formula_differs ?? 0)
    if (formulaDiffers > 0) {
      type = 'warning'
      duration = Math.max(duration, 6000)
      message += `；${formulaDiffers} 个单元格的底稿披露表数值与预设公式结果不一致，已保留底稿值（右键单元格「溯源到底稿/试算表」可查看）`
    }

    // 从底稿取数（公式推送 + 离屏同步披露表）的结果并入同一条提示
    if (extra.lines.length) {
      message = cellsUpdated > 0 || failureMessages.length > 0 || recomputedSections.length > 0 || textOnlySections.length > 0 || formulaDiffers > 0
        ? `${message}；${extra.lines.join('；')}`
        : extra.lines.join('；')
      duration = Math.max(duration, 6000)
      if (extra.warn) type = 'warning'
      else if (type === 'info' && extra.lines.some((l) => l.startsWith('公式推送按审定数写入') || l.startsWith('已从底稿披露表同步') || l.startsWith('统一刷新完成'))) {
        type = 'success'
      }
    }
    ElMessage({ type, message, duration, customClass: 'gt-msg-purple', showClose: extra.lines.length > 1 })
  }

  /**
   * 从底稿取数（spec note-pull-header-formula-closure R2）：后端按公式推送规则把审定数推到附注主表，
   * 再对已接入离屏同步的底稿按披露 Tab 同一套代码现算披露表同步到附注。失败不阻断后续刷新，原因并入提示。
   */
  async function _pullFromWorkpapersFor(
    targetProjectId: string, targetYear: number, section: string | null,
  ): Promise<WorkpaperPullSummary> {
    // 两阶段保证顺序：先拿上下文跑披露 builder，再用审定数覆盖主表；表内公式由随后 refill 最后执行。
    const prepared = await pullFromWorkpapers(targetProjectId, targetYear, section, 'prepare')
    let outcomes: HeadlessSyncOutcome[] = []
    let pending: string[] = []
    if (prepared.result) {
      try {
        ({ outcomes, pending } = await runHeadlessDisclosure(prepared.result, {
          projectId: targetProjectId, year: targetYear, allSections: section === null,
        }))
      } catch (err: any) {
        outcomes = [{ wpCode: '—', section: section || '', status: 'failed', message: err?.message || '离屏同步失败' }]
      }
    }
    const pushed = prepared.result
      ? await pullFromWorkpapers(targetProjectId, targetYear, section, 'push')
      : { result: null, error: null }
    const result = pushed.result ?? prepared.result
    const errors = [prepared.error, pushed.error].filter((item): item is string => !!item)
    const summary = describeWorkpaperPull(
      result,
      errors.length ? errors.join('；') : null,
      outcomes,
      { pendingWpCodes: pending },
    )
    const complete = errors.length === 0
      && !result?.push?.error
      && pending.length === 0
      && outcomes.every(outcome => outcome.status !== 'failed')
    return { ...summary, complete }
  }

  function _pullFromWorkpapers(section: string | null) {
    return _pullFromWorkpapersFor(projectId.value, year.value, section)
  }

  // ── 统一刷新入口（欠账①：附注「全部刷新」接入 formula-hub/refresh 唯一入口）──
  // 「全部刷新」不再只跑附注自己的 refresh-from-workpapers（那只是五步里的最后一步），而是提交统一刷新
  // 耐久任务（recalc_tb → generate_reports → link_workpapers → push_formulas → refresh_notes），与公式管理
  // 「数据链路」页签、批量执行同一套。任务在后台执行、可离开页面；前端按 job_id 轮询到终态再重载附注树。
  const HUB_JOB_TERMINAL = new Set(['succeeded', 'failed', 'cancelled'])
  const HUB_POLL_MS = 2000
  /** 轮询上限：统一刷新五步实测 15~60s，留足余量（10 分钟）后按失败处理，不让按钮永远转圈。 */
  const HUB_POLL_MAX_MS = 600000

  /** 统一刷新的步骤结果 → 附注提示用的行集合 + warn（复用 showRefreshResultMessage 的文案口径）。 */
  function _hubStepsToExtra(ref: HubRefreshResultRef | null | undefined): { lines: string[]; warn: boolean } {
    const steps = ref?.steps || {}
    const lines: string[] = []
    let warn = false
    for (const [key, step] of Object.entries(steps)) {
      const label = step?.label || key
      const status = step?.status
      if (status === 'failed') { warn = true; lines.push(`${label} 失败`) }
      else if (status === 'skipped') {
        // 「依赖的步骤失败 / 底稿关联有冲突」这类跳过要让用户看见，不能静默
        if (step?.reason) lines.push(`${label} 已跳过：${step.reason}`)
        warn = true
      }
      const summary = step?.summary
      if (summary && typeof summary === 'object') {
        const written = Number(summary.written ?? 0)
        if (written > 0) lines.push(`${label} 写入 ${written} 项`)
        const providerCount = Number(summary.provider_count ?? 0)
        if (providerCount > 0) lines.push(`${label} 覆盖 ${providerCount} 个底稿`)
        // 步骤级提示（损益调整未结转、离屏产物已自动重建）：要让用户看见并按 warn 提示
        const notices = Array.isArray(summary.notices) ? summary.notices.map(String).filter(Boolean) : []
        if (notices.length) { warn = true; lines.push(...notices) }
      }
    }
    return { lines, warn }
  }

  /** 提交统一刷新耐久任务并轮询到终态；返回任务回执与步骤级提示。失败 / 超时抛错，由调用方提示。 */
  async function _submitHubRefresh(projectId: string, year: number): Promise<{ job: any; extra: { lines: string[]; warn: boolean } }> {
    const submitted: any = await api.post(formulaHub.refresh(projectId), {
      year, steps: null, runtime_scopes: [], confirm_overwrite: false, operation_id: newUuid(),
    }, { _silent: true } as any)
    const jobId = submitted?.job_id
    if (!jobId) throw new Error('统一刷新任务提交失败')
    const deadline = Date.now() + HUB_POLL_MAX_MS
    let job: any = { job_id: jobId, status: submitted.status || 'queued' }
    while (!HUB_JOB_TERMINAL.has(String(job.status))) {
      if (Date.now() > deadline) throw new Error('统一刷新超时未完成，请稍后在公式管理查看任务状态')
      await new Promise((resolve) => setTimeout(resolve, HUB_POLL_MS))
      const snap: any = await api.get(formulaHub.refreshJob(projectId, jobId), { _silent: true, _dedupe: false } as any)
      job = snap?.job ?? job
    }
    const ref: HubRefreshResultRef | null = job?.result_ref ?? null
    const extra = _hubStepsToExtra(ref)
    if (job?.status !== 'succeeded') extra.warn = true
    return { job, extra }
  }

  /**
   * 刷新（当前页面级）— 只重算并重载「当前正在查看的章节」。
   *
   * 后端只重算该节（refresh_section_from_workpaper），前端也只重载该节，
   * 前后端一致；不再全量写库导致其它章节 DB 新、前端缓存旧的不一致。
   * 需刷新全部章节请用「全部刷新」(onRefreshAll)。
   *
   * 对有底稿映射且已同步的章节：先触发 sync 确保标记最新，refill 跳过表格覆盖。
   */
  async function onRefreshFromWP() {
    const section = currentNote.value?.note_section
    if (!section) {
      ElMessage({ type: 'info', message: '请先选择要刷新的附注章节', duration: 3000, customClass: 'gt-msg-purple' })
      return
    }
    refreshLoading.value = true
    try {
      // 先从底稿取数（公式推送 + 离屏同步披露表），再按模板绑定重算
      const pulled = await _pullFromWorkpapers(section)
      const result = await refreshDisclosureSection(projectId.value, year.value, section)
      await fetchTree()
      await fetchDetail(section)
      showRefreshResultMessage(result, pulled)
    } catch (e) { handleApiError(e, '刷新附注') }
    finally { refreshLoading.value = false }
  }

  /**
   * 全部刷新 — 走统一刷新入口（formula-hub/refresh 耐久任务），刷新「全部」附注主要项目下的科目数据。
   *
   * 欠账①：原实现只跑附注自己的 refresh-from-workpapers（五步里的最后一步），试算表 / 报表 / 底稿关联 /
   * 公式推送都没跟着刷；批量执行与单项目一键刷新都已是统一五步，这里对齐为同一套，避免「附注全部刷新」
   * 与「一键刷新」两条路径行为不一致。任务在后台执行、可离开页面；完成后清空全部章节缓存 + 重拉章节树 +
   * 重载当前节，使每个附注章节（非仅当前节）都立即反映最新科目数据。
   */
  async function onRefreshAll() {
    refreshAllLoading.value = true
    try {
      const { job, extra } = await _submitHubRefresh(projectId.value, year.value)
      // 统一刷新五步已把底稿取数 / 公式推送 / 附注刷新都做完；这里只需让前端缓存与树反映最新结果
      invalidateAllCache?.()
      await fetchTree()
      if (currentNote.value) await fetchDetail(currentNote.value.note_section)
      if (job?.status === 'succeeded') {
        showRefreshResultMessage(
          { refreshed: 0, total_notes: 0, sections_recomputed: [], text_only_sections: [], errors: [], cells_updated: 0 } as RefreshFromWorkpapersResult,
          { lines: extra.lines.length ? extra.lines : ['统一刷新完成'], warn: extra.warn },
        )
      } else {
        const msg = job?.error_message || '统一刷新未全部成功'
        ElMessage({ type: 'warning', message: `${msg}${extra.lines.length ? `：${extra.lines.slice(0, 3).join('；')}` : ''}`, duration: 6000, customClass: 'gt-msg-purple' })
      }
    } catch (e) { handleApiError(e, '全部刷新附注') }
    finally { refreshAllLoading.value = false }
  }

  async function onManualRefresh() {
    syncError.value = false
    try {
      const section = currentNote.value?.note_section || null
      const pulled = await _pullFromWorkpapers(section)
      const result = section
        ? await refreshDisclosureSection(projectId.value, year.value, section)
        : await refreshDisclosureFromWorkpapers(projectId.value, year.value)
      await fetchTree()
      if (section) await fetchDetail(section)
      showRefreshResultMessage(result, pulled)
    } catch (e) {
      syncError.value = true
      handleApiError(e, '刷新附注')
    }
  }

  async function onStaleRecalc() {
    let resolution: { kept_stale?: number } | null | void = null
    try {
      resolution = await staleRecalc()
    } catch (e) {
      // 重算失败必须让用户看见（此前非 2xx 被 validateStatus 吞掉，表现为「点了没反应」）
      handleApiError(e, '试算表重算')
      return
    }
    // 重算试算表后，完整执行披露明细→审定主表→binding→表内公式。
    try {
      const pulled = await _pullFromWorkpapers(null)
      const result = await refreshDisclosureFromWorkpapers(projectId.value, year.value)
      showRefreshResultMessage(result, pulled)
    } catch { /* stale recalc 已完成，附注刷新失败静默 */ }
    await fetchTree()
    if (currentNote.value) await fetchDetail(currentNote.value.note_section)

    const kept = Number(resolution?.kept_stale ?? 0)
    if (kept > 0) {
      ElMessage({
        type: 'warning',
        message: `试算表已重算；仍有 ${kept} 张底稿正文已保存、重算不覆盖，需打开该底稿刷新后重新保存`,
        duration: 6000,
        customClass: 'gt-msg-purple',
      })
    }
  }

  /** 底稿保存事件监听（自动同步附注数据） */
  function onWorkpaperSaved(payload: { projectId: string }) {
    // partner-manager-edit-permission: 不可写时不刷新
    if (canWrite && !canWrite.value) return

    if (payload.projectId !== projectId.value) return
    if (syncDebounceTimer) clearTimeout(syncDebounceTimer)
    syncDebounceTimer = setTimeout(async () => {
      syncError.value = false
      try {
        const section = currentNote.value?.note_section
        if (!section) return
        await _pullFromWorkpapers(section)
        await refreshDisclosureSection(projectId.value, year.value, section)
        await fetchTree()
        await fetchDetail(section)
      } catch (err: any) {
        // partner-manager-edit-permission: 403 被拒时不置 syncError、不显示底稿同步失败提示
        if (canWrite && err?.response?.status === 403) return
        syncError.value = true
      }
    }, 1000)
  }

  /** 底稿披露 tab 同步/改叙述后：若当前正在看对应附注节，刷新详情（不整树重拉） */
  function onDisclosureNoteTextUpdated(payload: Record<string, unknown>) {
    if (!payload || !currentNote.value) return
    const pid = String(payload.projectId ?? payload.project_id ?? '')
    if (pid && pid !== projectId.value) return

    const current = String(currentNote.value.note_section || '')
    if (!current) return

    const sectionIds: string[] = []
    const single = payload.sectionId ?? payload.section_id
    if (typeof single === 'string' && single.trim()) sectionIds.push(single.trim())
    if (Array.isArray(payload.sectionIds)) {
      for (const id of payload.sectionIds) {
        if (typeof id === 'string' && id.trim()) sectionIds.push(id.trim())
      }
    }
    if (Array.isArray(payload.payloads)) {
      for (const item of payload.payloads as Array<Record<string, unknown>>) {
        const id = item?.noteSectionId ?? item?.section_id
        if (typeof id === 'string' && id.trim()) sectionIds.push(id.trim())
      }
    }

    const matched = sectionIds.some(id =>
      current === id || current.startsWith(id) || id.startsWith(current),
    )
    // 1511 长期股权投资：上市五、18 / 国企八、18 及合并范围「七」
    const isG7Lte = String(payload.accountCode || '') === '1511'
      && (current.includes('18') || current.startsWith('七'))
    // 2101 交易性金融负债：五、34/35 / 八、34/35
    const isG10Tfl = String(payload.accountCode || '') === '2101'
      && (current.includes('34') || current.includes('35'))
    // 6101 公允价值变动收益：上市 五、75（2026-10-16 按 Word 改挂；「三、公允…」为改挂前旧编号）/ 国企 八、72
    const isG13Fvc = String(payload.accountCode || '') === '6101'
      && (
        current === '五、75'
        || current.includes('公允价值变动')
        || current.startsWith('三、公允')
        || current.startsWith('八、72')
        || current === '八、72'
      )
    // I5 其他非流动资产：没有统一科目码（按报表取数口径，可能为空或不止一个）⇒ 按底稿族认；
    // 章节判定与「跳转至披露表」共用 isI5OtherNoncurrentNoteSection（五、31 / 八、32 / 名称）
    const isI5Ona = String(payload.wpCode || '') === 'I5' && isI5OtherNoncurrentNoteSection(current)
    // 6701 资产减值损失（K11）：上市 五、77（关键词兜底改挂前的「三」章旧编号）/ 国企 八、74
    const isK11Impair = String(payload.accountCode || '') === '6701'
      && (
        current === '五、77'
        || current.includes('资产减值损失')
        || current.startsWith('八、74')
      )
    // 6711 营业外支出（K13）：上市 五、80（关键词兜底旧编号）/ 国企 八、77（区别于营业外收入 6301）
    const isK13NonOpExp = String(payload.accountCode || '') === '6711'
      && (
        current === '五、80'
        || current.includes('营业外支出')
        || current.startsWith('八、77')
      )
    // K2-K10 精确编号匹配刷新
    const isK2Refresh = String(payload.accountCode || '') === '1231' && (current === '五、13' || current === '八、14')
    const isK3Refresh = String(payload.accountCode || '') === '2241' && (current === '五、42' || current === '八、42')
    const isK4Refresh = String(payload.accountCode || '') === '2245' && (current === '五、44' || current === '八、48')
    const isK5Refresh = String(payload.accountCode || '') === '2701' && (current === '五、50' || current === '八、55')
    const isK6Refresh = String(payload.accountCode || '') === '1481' && (current === '持有待售资产' || current === '八、12')
    const isK7Refresh = String(payload.accountCode || '') === '2401' && (current === '五、51' || current === '八、56')
    const isK8Refresh = String(payload.accountCode || '') === '6601' && (current === '五、64' || current === '八、65')
    const isK9Refresh = String(payload.accountCode || '') === '6602' && (current === '五、65' || current === '八、66')
    const isK10Refresh = String(payload.accountCode || '') === '6117' && (current === '五、68' || current === '八、69')
    // 1811 递延所得税资产（N1）：上市五、30 / 国企八、31（与 N3 共用章节）
    const isN1DeferredTax = String(payload.accountCode || '') === '1811'
      && isN1DeferredTaxNoteSection(current)
    // 2211 应付职工薪酬（J1）：上市五、40 / 国企八、40（J1 独占）
    const isJ1EmployeeBenefits = String(payload.accountCode || '') === '2211'
      && (current === '五、40' || current === '八、40')
    // 1604 在建工程（H2）：上市五、23 / 国企八、23
    const isH2Cip = String(payload.accountCode || '') === '1604'
      && isH2CipNoteSection(current)
    // 1503 投资性房地产（H3）：上市五、21 / 国企八、22
    const isH3InvestProp = String(payload.accountCode || '') === '1503'
      && (
        current === '五、21'
        || current === '八、22'
        || current.includes('投资性房地产')
      )
    // H5 油气资产（1631/1632）
    const isH5OilGas = (String(payload.accountCode || '') === '1631' || String(payload.accountCode || '') === '1632')
      && isH5OilGasAssetNoteSection(current)
    // F3 应付票据（2201）：上市五、36 / 国企八、36
    const isF3NotesPay = String(payload.accountCode || '') === '2201'
      && isF3NotesPayableNoteSection(current)
    // G8 其他权益工具投资（1503）：上市五、19 / 国企八、19
    const isG8OtherEquity = String(payload.accountCode || '') === '1503'
      && isG8OtherEquityInstrumentNoteSection(current)
    // G9 其他非流动金融资产（1519）：上市五、20 / 国企八、20
    const isG9OtherNoncurFin = String(payload.accountCode || '') === '1519'
      && isG9OtherNoncurrentFinancialNoteSection(current)
    // G12 套期净损益（6103）：上市五、70 / 国企八、71
    const isG12Hedge = String(payload.accountCode || '') === '6103'
      && isG12HedgingGainsNoteSection(current)
    // 兜底：补齐跳转侧支持但刷新侧此前缺失的 6 族（G14/H1/H8/H9/H10/I1）。
    // 复用 noteDisclosureJump 的章节判定（单一真源），当载荷携带 accountCode（=某底稿披露已变更）
    // 且当前正查看的附注节匹配上述任一披露族时兜底刷新；重取当前节详情幂等无害。
    const hasAccountCode = !!String(payload.accountCode || '').trim()
    const matchesDisclosureFamily = hasAccountCode && (
      isD1NotesReceivableNoteSection(current)
      || isD2AccountsReceivableNoteSection(current)
      || isD3PrepaymentNoteSection(current)
      || isD4RevenueNoteSection(current)
      || isD5ReceivablesFinancingNoteSection(current)
      || isD6ContractAssetNoteSection(current)
      || isD7ContractLiabilityNoteSection(current)
      || isG14CreditImpairmentNoteSection(current)
      || isH1FixedAssetNoteSection(current)
      || isH5OilGasAssetNoteSection(current)
      || isH8RouNoteSection(current)
      || isH9LeaseLiabilityNoteSection(current)
      || isH10AssetDisposalNoteSection(current)
      || isI1IntangibleNoteSection(current)
      || isK1OtherReceivableNoteSection(current)
      || isF3NotesPayableNoteSection(current)
      || isG8OtherEquityInstrumentNoteSection(current)
      || isG9OtherNoncurrentFinancialNoteSection(current)
      || isG12HedgingGainsNoteSection(current)
      || isN2TaxesPayableNoteSection(current)
      || isN4TaxesAndSurchargesNoteSection(current)
      || isN5IncomeTaxExpenseNoteSection(current)
    )
    if (
      !matched && !isG7Lte && !isG10Tfl && !isG13Fvc && !isI5Ona
      && !isK11Impair && !isK13NonOpExp && !isN1DeferredTax && !isJ1EmployeeBenefits && !isH2Cip && !isH3InvestProp && !isH5OilGas
      && !isK2Refresh && !isK3Refresh && !isK4Refresh && !isK5Refresh && !isK6Refresh && !isK7Refresh && !isK8Refresh && !isK9Refresh && !isK10Refresh
      && !isF3NotesPay && !isG8OtherEquity && !isG9OtherNoncurFin && !isG12Hedge
      && !matchesDisclosureFamily
    ) return

    if (syncDebounceTimer) clearTimeout(syncDebounceTimer)
    syncDebounceTimer = setTimeout(async () => {
      try {
        await fetchDetail(current)
      } catch {
        /* 静默：用户可手动刷新 */
      }
    }, 400)
  }

  return {
    refreshLoading,
    refreshAllLoading,
    syncError,
    onRefreshFromWP,
    onRefreshAll,
    onManualRefresh,
    onStaleRecalc,
    syncFromWorkpaperDisclosures: _pullFromWorkpapers,
    syncFromWorkpaperDisclosuresFor: _pullFromWorkpapersFor,
    showRefreshResultMessage,
    onWorkpaperSaved,
    onDisclosureNoteTextUpdated,
  }
}
