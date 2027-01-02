/**
 * useAiHostContext — AI 面板宿主上下文 adapter（唯一真源）
 *
 * Feature: dsh-agent-panel-integration / Task 2
 * Requirements:
 *   - 3.1：宿主类型受后端枚举约束（取值与 `backend/app/services/ai_chat/contracts.py`
 *     的 `HostType` 逐字对齐，由 `useAiHostContext.spec.ts` 对账）。
 *   - 3.2：每个宿主提交自己的**稳定标识** —— 底稿是 working paper instance ID，
 *     附注是 instance ID 或稳定 section key，报表是 report type，知识库是 folder/doc ID。
 *   - 3.3：不存在的字段用 `null`，**绝不用空字符串伪装有效 ID**。
 *   - 3.4：页面解析不出项目上下文时 `projectToolsEnabled=false` 并给出中文原因，
 *     不发空 `project_id`、不猜测最近项目。
 *   - 3.5：`ReportView` / `DisclosureEditor` / `KnowledgeBase` / `WorkpaperEditor` /
 *     全局 `DshPanel` / 独立聊天窗口都通过本模块构造**同一形状**的 HostContext 请求，
 *     **不得把 project ID 当作 document ID**。
 *
 * 修正前的真实缺陷（本模块就是为消除它们而存在）：
 *   - `ReportView` 传 `:doc-id="projectId"` —— 项目 ID 当文档 ID；
 *   - `KnowledgeBase` 传 `:project-id="''"` —— 空串伪装项目 ID，并用 `new Date()` 猜年度；
 *   - `DisclosureEditor` 在 instance ID 与 section key 之间随机二选一，服务端无法判形态；
 *   - `WorkpaperEditor` 用 `new Date().getFullYear() - 1` 兜底年度 —— 会构造出与服务端
 *     反查值冲突的 year 断言，Task 2 起服务端按 `host_context_mismatch` 拒绝。
 *
 * 服务端只把 `projectId` / `year` 当**一致性断言**：本模块宁可传 `null`，也不猜。
 */

import {
  hasWorkpaperDraftOverlay,
  normalizeBusinessVersion,
  readWorkpaperDraftOverlay,
  workpaperDraftAccessorOf,
  type WorkpaperDraftOverlay,
} from '@/composables/workpaper/workpaperDraftOverlay'

// ---------------------------------------------------------------------------
// 后端枚举镜像（单一真源在后端；此处只做取值镜像并由测试对账）
// ---------------------------------------------------------------------------
// 后端枚举镜像（单一真源在后端；此处只做取值镜像并由测试对账）
// ---------------------------------------------------------------------------

/** 宿主类型取值域（镜像后端 `HostType`）。 */
export const AI_HOST_TYPES = [
  'workpaper',
  'note',
  'report',
  'knowledge_doc',
  'knowledge_folder',
  'global_knowledge',
  'voucher',
] as const

export type AiHostType = (typeof AI_HOST_TYPES)[number]

/** 受限全局知识模式的显式 sentinel（镜像后端 `GLOBAL_KNOWLEDGE_HOST_ID`）。 */
export const GLOBAL_KNOWLEDGE_HOST_ID = 'global-knowledge'

/** 报表宿主的稳定 ID 取值域（镜像后端 `REPORT_HOST_IDS` / `FinancialReportType`）。 */
export const AI_REPORT_HOST_IDS = [
  'balance_sheet',
  'income_statement',
  'cash_flow_statement',
  'equity_statement',
  'cash_flow_supplement',
  'impairment_provision',
] as const

export type AiReportHostId = (typeof AI_REPORT_HOST_IDS)[number]

/** 宿主类型 → 中文标签（全中文 UI，NFR-5）。 */
export const AI_HOST_LABELS: Record<AiHostType, string> = {
  workpaper: '底稿',
  note: '附注',
  report: '报表',
  knowledge_doc: '知识文档',
  knowledge_folder: '知识库文件夹',
  global_knowledge: '全局知识库',
  voucher: '凭证',
}

// ---------------------------------------------------------------------------
// 契约类型
// ---------------------------------------------------------------------------

/** 提交给服务端的最小宿主标识（服务端据此反查权威上下文）。 */
export interface AiHostRef {
  type: AiHostType
  /** 稳定资源标识；`null` = 当前页面尚未选定资源（不发空串）。 */
  id: string | null
  /** 项目断言；`null` = 本宿主无项目绑定（全局知识模式）或页面未解析出项目。 */
  projectId: string | null
  /** 年度断言；`null` = 不猜测（服务端自行反查）。 */
  year: number | null
}

/** 宿主 adapter 的统一产物：六个宿主形状完全一致。 */
export interface AiHostRequest {
  /** 可用时为完整 HostRef；不可用时为 `null`（面板据此禁用发送）。 */
  host: AiHostRef | null
  /** 宿主是否可用于 AI 对话。 */
  available: boolean
  /** 不可用原因（中文，直接展示给用户）；可用时为 `null`。 */
  unavailableReason: string | null
  /** 项目工具是否可用（Req 3.4：无项目绑定时必须关闭）。 */
  projectToolsEnabled: boolean
  /** 宿主中文标签（面板上下文条展示）。 */
  label: string
  /**
   * 每一轮都带上的知识范围，走 mentions，不进 host。
   * 无项目时 host 必须是 global_knowledge，文件夹 / 文档 id 放这里。
   */
  pinnedMentions?: Array<{ type: 'knowledge_folder' | 'knowledge_doc'; id: string }>
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** 是否是形态合法的 UUID（空串 / undefined / 'null' 一律 false）。 */
export function isUuid(value: unknown): boolean {
  return typeof value === 'string' && UUID_RE.test(value.trim())
}

function normalizeId(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

function normalizeYear(value: unknown): number | null {
  const n = typeof value === 'string' ? Number(value) : value
  if (typeof n !== 'number' || !Number.isInteger(n) || n < 1900 || n > 2999) return null
  return n
}

function unavailable(type: AiHostType, reason: string): AiHostRequest {
  return {
    host: null,
    available: false,
    unavailableReason: reason,
    projectToolsEnabled: false,
    label: AI_HOST_LABELS[type],
  }
}

function available(host: AiHostRef): AiHostRequest {
  return {
    host,
    available: true,
    unavailableReason: null,
    projectToolsEnabled: host.projectId !== null,
    label: AI_HOST_LABELS[host.type],
  }
}

// ---------------------------------------------------------------------------
// 六个宿主 adapter
// ---------------------------------------------------------------------------

/**
 * 底稿宿主：稳定标识 = working paper instance ID。
 *
 * `year` 传项目 `audit_year`；取不到就传 `null` —— **不用 `当前年份-1` 兜底**，
 * 否则会构造出与服务端反查值冲突的断言并被判 `host_context_mismatch`。
 */
export function buildWorkpaperHost(input: {
  wpId: unknown
  projectId: unknown
  auditYear?: unknown
}): AiHostRequest {
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    return unavailable('workpaper', '当前页面未解析到项目，项目工具不可用')
  }
  const wpId = normalizeId(input.wpId)
  if (!isUuid(wpId)) {
    return unavailable('workpaper', '尚未选定底稿，请先打开一份底稿')
  }
  return available({
    type: 'workpaper',
    id: wpId,
    projectId,
    year: normalizeYear(input.auditYear),
  })
}

/** 凭证宿主：稳定标识 = 凭证键。项目必须是当前台账的项目，不猜测。 */
export function buildVoucherHost(input: {
  voucherKey: unknown
  projectId: unknown
  auditYear?: unknown
}): AiHostRequest {
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    return unavailable('voucher', '当前页面未解析到项目，项目工具不可用')
  }
  const voucherKey = normalizeId(input.voucherKey)
  if (!voucherKey) {
    return unavailable('voucher', '尚未选定凭证')
  }
  return available({
    type: 'voucher',
    id: voucherKey,
    projectId,
    year: normalizeYear(input.auditYear),
  })
}

/**
 * 附注宿主：稳定标识优先取 instance ID，其次取稳定 section key（`section_id`/`note_section`）。
 *
 * 服务端按"是否 UUID"区分两种形态；section key 形态必须带 project 断言才能唯一定位，
 * 因此无项目上下文时直接不可用。
 */
export function buildNoteHost(input: {
  noteId?: unknown
  sectionId?: unknown
  noteSection?: unknown
  projectId: unknown
  year?: unknown
}): AiHostRequest {
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    return unavailable('note', '当前页面未解析到项目，项目工具不可用')
  }
  const instanceId = normalizeId(input.noteId)
  const stableKey = normalizeId(input.sectionId) ?? normalizeId(input.noteSection)
  const id = isUuid(instanceId) ? instanceId : stableKey
  if (!id) {
    return unavailable('note', '尚未选定附注章节，请先在左侧目录选择章节')
  }
  return available({
    type: 'note',
    id,
    projectId,
    year: normalizeYear(input.year),
  })
}

/**
 * 报表宿主：稳定标识 = report type（`balance_sheet` 等）。
 *
 * **绝不用 projectId 当 doc ID**（旧 `ReportView` 的真实缺陷）。跨表核对 / 多年度对比 /
 * 报表分析这些 tab 不是单张报表，无法解析成报表宿主 → 显式不可用 + 中文原因。
 */
export function buildReportHost(input: {
  reportType: unknown
  projectId: unknown
  year?: unknown
}): AiHostRequest {
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    return unavailable('report', '当前页面未解析到项目，项目工具不可用')
  }
  const reportType = normalizeId(input.reportType)
  if (!reportType || !(AI_REPORT_HOST_IDS as readonly string[]).includes(reportType)) {
    return unavailable(
      'report',
      '当前标签页不是单张报表（跨表核对 / 多年度对比 / 报表分析），请切换到具体报表后再使用 AI 对话',
    )
  }
  return available({
    type: 'report',
    id: reportType,
    projectId,
    year: normalizeYear(input.year),
  })
}

/** 知识文档宿主：有项目时稳定标识 = document ID。 */
export function buildKnowledgeDocHost(input: {
  docId: unknown
  projectId?: unknown
}): AiHostRequest {
  const docId = normalizeId(input.docId)
  if (!isUuid(docId)) {
    return unavailable('knowledge_doc', '尚未选定知识文档，请先选择一个文档')
  }
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    const base = buildGlobalKnowledgeHost()
    return {
      ...base,
      label: AI_HOST_LABELS.knowledge_doc,
      pinnedMentions: [{ type: 'knowledge_doc', id: docId }],
    }
  }
  return available({
    type: 'knowledge_doc',
    id: docId,
    projectId,
    year: null,
  })
}

/**
 * 知识文件夹宿主：有项目时稳定标识 = folder ID。
 *
 * 无项目的公共知识库不能再发 `knowledge_folder` + 空 `project_id`：
 * 会话约束只允许 `host_type=global_knowledge` 的项目为空。文件夹 id 放进
 * `pinnedMentions`，由对话请求的 mentions 交给检索，不新开范围字段。
 */
export function buildKnowledgeFolderHost(input: {
  folderId: unknown
  projectId?: unknown
}): AiHostRequest {
  const folderId = normalizeId(input.folderId)
  if (!isUuid(folderId)) {
    return unavailable('knowledge_folder', '尚未选定知识库文件夹，请先在左侧选择文件夹')
  }
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) {
    const base = buildGlobalKnowledgeHost()
    return {
      ...base,
      label: AI_HOST_LABELS.knowledge_folder,
      pinnedMentions: [{ type: 'knowledge_folder', id: folderId }],
    }
  }
  return available({
    type: 'knowledge_folder',
    id: folderId,
    projectId,
    year: null,
  })
}

/**
 * 受限全局知识模式：显式 sentinel + 无项目绑定 → 项目工具关闭。
 *
 * 全局面板与独立聊天窗口在没有项目上下文时用它，而不是发空 `project_id`。
 */
export function buildGlobalKnowledgeHost(): AiHostRequest {
  return {
    host: {
      type: 'global_knowledge',
      id: GLOBAL_KNOWLEDGE_HOST_ID,
      projectId: null,
      year: null,
    },
    available: true,
    unavailableReason: null,
    // 全局模式没有项目绑定：项目工具必须关闭（Req 3.4）
    projectToolsEnabled: false,
    label: AI_HOST_LABELS.global_knowledge,
  }
}

/**
 * 全局面板 / 独立窗口的宿主选择：有项目上下文时按当前页面宿主，否则退回显式全局模式。
 *
 * 注意"退回全局模式"不是伪装成功：`projectToolsEnabled` 为 false，
 * `hostScopeHint()` 会给出中文说明，面板据此禁用项目类入口。
 */
export function buildAmbientHost(input: {
  projectId?: unknown
  wpId?: unknown
  auditYear?: unknown
}): AiHostRequest {
  const projectId = normalizeId(input.projectId)
  if (!isUuid(projectId)) return buildGlobalKnowledgeHost()
  const wpId = normalizeId(input.wpId)
  if (isUuid(wpId)) {
    return buildWorkpaperHost({
      wpId,
      projectId,
      auditYear: input.auditYear,
    })
  }
  // 已处于项目内却没有具体资源时不能静默退回无项目全局模式，否则用户会以为
  // AI 看到了当前项目。页面内嵌的底稿/附注/报表面板会提供精确宿主。
  return unavailable('global_knowledge', '当前项目尚未选定具体底稿、附注或报表，请先打开一项业务资料')
}

/**
 * 可接收「采纳」的宿主类型（镜像后端 `adopt.ADOPT_TARGET_TYPES`）。
 *
 * 报表没有实例 UUID、知识库没有项目业务实例、全局知识模式没有项目 —— 这些宿主里点「采纳」
 * 必须先让用户选定底稿或附注章节（spec ai-chat-adopt-and-note-target-picker R1）。
 */
export const AI_ADOPT_TARGET_TYPES = ['workpaper', 'note'] as const

/** 当前宿主能否直接作为采纳目标（底稿 / 附注且已绑定项目）。 */
export function canAdoptInPlace(host: AiHostRef | null | undefined): boolean {
  if (!host || !host.id || !host.projectId) return false
  return (AI_ADOPT_TARGET_TYPES as readonly string[]).includes(host.type)
}

/** 面板上下文条的中文范围说明（可用/不可用共用一条渲染路径）。 */
export function hostScopeHint(request: AiHostRequest): string {
  if (!request.available) return request.unavailableReason ?? '当前页面无法使用 AI 对话'
  if (!request.projectToolsEnabled) {
    const pinned = request.pinnedMentions ?? []
    if (pinned.some((item) => item.type === 'knowledge_doc')) {
      return '当前文档：只检索这篇资料里你有权阅读的内容，不读取项目数据，项目工具不可用'
    }
    if (pinned.some((item) => item.type === 'knowledge_folder')) {
      return '当前文件夹：只检索该文件夹及子文件夹里你有权阅读的资料，不读取项目数据，项目工具不可用'
    }
    return '全局知识模式：仅检索你有权访问的非项目知识，不读取项目数据，项目工具不可用'
  }
  return `当前范围：${request.label}；AI 只读取已保存内容，当前未保存修改不会纳入本轮`
}

/** 宿主钉住的知识范围在前，用户本轮另选的引用在后，同一 type+id 只留一条。 */
export function chatMentions(
  request: AiHostRequest,
  selected: Array<{ type: string; id: string }>,
): Array<{ type: string; id: string }> {
  const out: Array<{ type: string; id: string }> = []
  const seen = new Set<string>()
  for (const item of [...(request.pinnedMentions ?? []), ...selected]) {
    if (!item?.type || !item?.id) continue
    const key = `${item.type}:${item.id}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ type: item.type, id: item.id })
  }
  return out
}

// ---------------------------------------------------------------------------
// 请求载荷（服务端只把这些字段当断言）
// ---------------------------------------------------------------------------

/** 宿主的 REST 路径片段：`/api/ai-chat/doc/{docType}/{docId}`。 */
export function hostPathSegments(host: AiHostRef): { docType: string; docId: string } {
  return { docType: host.type, docId: encodeURIComponent(host.id ?? '') }
}

/** 历史 / 清除请求的 project 查询串（无项目绑定时**不发**该参数）。 */
export function hostQueryString(host: AiHostRef): string {
  return host.projectId ? `?project_id=${encodeURIComponent(host.projectId)}` : ''
}

// ---------------------------------------------------------------------------
// 未保存草稿（draft overlay）—— spec chat-host-draft-overlay / Task 4
// ---------------------------------------------------------------------------

/**
 * 面板侧统一读取「当前宿主有没有未保存草稿」。
 *
 * 任务正文要求由 `useAiHostContext` 统一读取、**无未保存修改时返回 `null`**。
 * 这里只做宿主维度的一次分派：目前只有 `workpaper` 宿主有未保存草稿语义
 * （附注宿主已有自己的 `note_ai.py` overlay，报表 / TB / 合并多为只读派生视图）。
 *
 * 三处 fail-closed 由 `readWorkpaperDraftOverlay` 承担（无登记 / 空正文 / 空基线 / 超限）。
 * 宿主不可用（`available=false`）时也返回 `null` —— 没有已授权宿主就没有可绑定的草稿。
 */
export function readHostDraftOverlay(
  request: AiHostRequest | null | undefined,
): WorkpaperDraftOverlay | null {
  const host = request?.host
  if (!request?.available || !host || host.type !== 'workpaper' || !host.id) return null
  return readWorkpaperDraftOverlay(host.id)
}

/** 该宿主此刻是否有未保存修改（面板据此决定是否显示「纳入当前未保存草稿」开关）。 */
export function hostHasUnsavedDraft(request: AiHostRequest | null | undefined): boolean {
  const host = request?.host
  if (!request?.available || !host || host.type !== 'workpaper' || !host.id) return false
  return hasWorkpaperDraftOverlay(host.id)
}

/**
 * 该宿主草稿的**基线版本**（`openedBaselineVersion()`，归一后）。
 *
 * 与 :func:`readHostDraftOverlay` 的区别只有一个但很关键：**不序列化正文**。
 * 面板的范围文案要在渲染期显示「基于版本 v…」，而正文可能有 20 万字符 ——
 * 拿 `readHostDraftOverlay(...).baselineVersion` 会让每次重算都整篇序列化一遍。
 * 版本在编辑器打开时就冻结了（见 `useWorkpaperDraftAccessor`），读它不产生正文开销。
 *
 * 没有未保存修改 / 没有登记 / 基线读不出来 ⇒ `null`（与 `readHostDraftOverlay` 的
 * fail-closed 口径一致：那时本来就没有可纳入的草稿）。
 */
export function hostDraftBaselineVersion(
  request: AiHostRequest | null | undefined,
): string | null {
  const host = request?.host
  if (!request?.available || !host || host.type !== 'workpaper' || !host.id) return null
  if (!hasWorkpaperDraftOverlay(host.id)) return null
  const accessor = workpaperDraftAccessorOf(host.id)
  const normalized = normalizeBusinessVersion(accessor?.openedBaselineVersion())
  return normalized || null
}
