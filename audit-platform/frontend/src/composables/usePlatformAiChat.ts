/**
 * usePlatformAiChat — 唯一 run/session/message/cancel/reconnect 状态
 *
 * 两阶段 API 默认路径：POST /runs → startRun → subscribe(events_url) → stream → finalize
 * 旧单 POST 路径由 `USE_LEGACY_STREAMING` feature flag 切换（默认 false）。
 *
 * Feature: dsh-agent-panel-integration / Task 9
 * Validates: Requirements 1.1, 1.4, 1.8, 1.9, 3.5
 * Properties: 5, 39
 */
import { ref, computed, type Ref, onBeforeUnmount } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useChatRunStateStore, type ChatEvent, type RunPhase } from '@/stores/chatRunState'
import { eventBus } from '@/utils/eventBus'
import {
  canAdoptInPlace,
  hostPathSegments,
  hostQueryString,
  type AiHostRequest,
  type AiHostRef,
} from '@/composables/useAiHostContext'
import { readAiChatError, readAiChatErrorResponse } from '@/composables/aiChatWireError'
import {
  readDraftOverlayNotice,
  type ChatDraftOverlayNotice,
  type DraftOverlayPayload,
} from '@/composables/aiDraftOverlay'

// ---------------------------------------------------------------------------
// Feature Flag — 旧路径保留开关（默认 false = 走新两阶段 API）
// ---------------------------------------------------------------------------

/**
 * 环境变量切换遗留路径。
 * `VITE_USE_LEGACY_STREAMING=true` 时回退到旧 POST /doc/{type}/{id} 单请求流。
 */
export const USE_LEGACY_STREAMING =
  (import.meta.env.VITE_USE_LEGACY_STREAMING ?? 'false') === 'true'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface Citation {
  source_type: string
  source_id: string
  source_name: string
  paragraph_index?: number
  jump_route?: string
  doc_version?: number
  is_stale?: boolean
  /** 注入编号。旧引用没有这个字段，不能显示成「资料undefined」。 */
  number?: number | null
  heading_path?: string
  authority_level?: string
  authority_label?: string
}

/** 有正整数编号才加「资料n」。0、空、缺省都保持原来的文档名。 */
export function knowledgeCitationLabel(cite: Pick<Citation, 'number' | 'source_name' | 'source_type'>): string {
  const name = (cite.source_name || cite.source_type || '').trim()
  const n = cite.number
  if (typeof n === 'number' && Number.isInteger(n) && n > 0) {
    return name ? `资料${n} ${name}` : `资料${n}`
  }
  return name
}

/** 有标题路径时悬停显示路径；否则沿用能否跳转的原提示。 */
export function knowledgeCitationTitle(cite: Pick<Citation, 'heading_path' | 'jump_route'>): string {
  const path = (cite.heading_path || '').trim()
  if (path) return path
  return cite.jump_route ? '打开引用来源' : '该来源暂无可跳转位置'
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  citations?: Citation[]
  runId?: string
  status?: 'completed' | 'streaming' | 'failed' | 'cancelled'
  /**
   * 本轮「未保存草稿」的纳入结果（需求 2.5：消息上要能区分「已保存内容」与
   * 「未保存草稿」两种来源）。
   *
   * 由 `context_ready` 的 manifest 解析而来；**本轮没提交 overlay 时为 `undefined`**
   * （连键都不写，避免每条消息都挂一个空标注）。
   */
  draftOverlay?: ChatDraftOverlayNotice
}

export interface UsePlatformAiChatOptions {
  /** 宿主上下文请求（由 useAiHostContext 的宿主 adapter 构造） */
  host: AiHostRequest | Ref<AiHostRequest>
}

/**
 * 用户在“采纳到…”对话框里选定的目标。
 *
 * `host` 是真正接收待确认内容的底稿或附注；当前宿主只作为 `source_host`
 * 证明消息的来源会话。后端会同时验证来源类型、同一主体和项目边界。
 */
export interface AdoptTarget {
  host: AiHostRef
  targetCell?: string | null
}

/** 映射后端 `AdoptHostRef` 的扁平断言字段。 */
function toAdoptHost(host: AiHostRef): Record<string, unknown> {
  return { type: host.type, id: host.id, project_id: host.projectId, year: host.year }
}

function sameHost(a: AiHostRef, b: AiHostRef): boolean {
  return a.type === b.type && a.id === b.id && a.projectId === b.projectId
}

/**
 * 本轮 run 的附加输入（Req 4.2：客户端只提交稳定 ID 与用户输入）。
 *
 * 🔴 这四项此前**全部在面板里被收集、但从未进入请求体** —— `sendMessageNewApi` 的
 * body 只有 `{host, query, idempotency_key}`。后端 `ChatRunRequest` 早就声明了
 * `mentions` / `attachment_ids` / `review_mode` / `sheet_name`，也就是说：
 * 服务端能收、前端能选，中间那一段没接上，选了等于没选。
 */
export interface ChatRunExtras {
  /** 用户显式引用的资源（只传 type + 稳定 ID；label/正文由服务端重新授权后加载） */
  mentions?: Array<{ type: string; id: string }>
  /** 会话附件 ID（正文与 OCR 由服务端按 owner/session 授权后读取） */
  attachmentIds?: string[]
  /** 显式临时加入本次 run 的项目附件 ID；确定 version/blob/hash 由服务端授权后钉住 */
  projectAttachmentIds?: string[]
  /** 是否启用底稿复核模式 */
  reviewMode?: boolean
  /** 复核模式的目标 sheet */
  sheetName?: string | null
  /**
   * 本轮要纳入的「当前未保存草稿」（spec chat-host-draft-overlay / Task 5）。
   *
   * 由面板在**提交那一刻**读取（不是开关切换时），用户点了开关之后又改一格也能带上。
   * 缺省 / `null` ⇒ 请求体里**连 `draft_overlay` 键都不出现**（需求 6.1：默认关闭时
   * 行为与现状完全一致）。
   */
  draftOverlay?: DraftOverlayPayload | null
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function unrefVal<T>(val: T | Ref<T>): T {
  return (val && typeof val === 'object' && 'value' in val)
    ? (val as Ref<T>).value
    : (val as T)
}

function newIdempotencyKey(): string {
  const c = globalThis.crypto as Crypto | undefined
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  const bytes = new Uint8Array(16)
  if (c && typeof c.getRandomValues === 'function') {
    c.getRandomValues(bytes)
  } else {
    for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256)
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

const SERVER_MESSAGE_ID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function isServerMessageId(id: string): boolean {
  return SERVER_MESSAGE_ID_RE.test(id)
}

// ---------------------------------------------------------------------------
// Composable
// ---------------------------------------------------------------------------

export function usePlatformAiChat(options: UsePlatformAiChatOptions) {
  const messages = ref<ChatMessage[]>([])
  const loading = ref(false)
  const draft = ref('')
  const runStore = useChatRunStateStore()

  /** 宿主请求（响应式解引用） */
  const hostRequest = computed<AiHostRequest>(() => unrefVal(options.host))
  const hostAvailable = computed(() => hostRequest.value.available && !!hostRequest.value.host)
  const hostUnavailableReason = computed(() => hostRequest.value.unavailableReason)

  // ---------------------------------------------------------------------------
  // Auth
  // ---------------------------------------------------------------------------

  function getToken(): string {
    try {
      const authStore = useAuthStore()
      return authStore.token || ''
    } catch {
      return ''
    }
  }

  // ---------------------------------------------------------------------------
  // History
  // ---------------------------------------------------------------------------

  async function fetchHistory(): Promise<void> {
    const host = hostRequest.value.host
    if (!hostAvailable.value || !host) return
    const { docType, docId } = hostPathSegments(host)

    try {
      const res = await fetch(
        `/api/ai-chat/doc/${docType}/${docId}/history${hostQueryString(host)}`,
        { headers: { Authorization: `Bearer ${getToken()}` } },
      )
      if (res.ok) {
        const body = await res.json()
        const payload = body?.data ?? body
        const list = payload?.messages
        if (list && list.length > 0) {
          messages.value = list.map((m: any, idx: number) => ({
            id: m.message_id || m.id || `hist_${idx}`,
            role: m.role,
            text: m.content || m.text,
            citations: m.citations || [],
            status: 'completed' as const,
          }))
        }
      }
    } catch {
      // 离线时使用已有内存消息
    }
  }

  async function clearHistory(): Promise<void> {
    const host = hostRequest.value.host
    messages.value = []
    if (hostAvailable.value && host) {
      const { docType, docId } = hostPathSegments(host)
      try {
        await fetch(
          `/api/ai-chat/doc/${docType}/${docId}/history${hostQueryString(host)}`,
          { method: 'DELETE', headers: { Authorization: `Bearer ${getToken()}` } },
        )
      } catch { /* silent */ }
    }
  }

  // ---------------------------------------------------------------------------
  // 两阶段 API：POST /runs → SSE subscribe（默认路径）
  // ---------------------------------------------------------------------------

  /**
   * 把 `ChatRunExtras` 投影成后端 `ChatRunRequest` 的字段名。
   *
   * 只输出**非空**字段：后端 `model_config = ConfigDict(extra="forbid")` 不会因为多传
   * 空数组而拒绝，但空数组会让服务端日志/审计里出现"本轮有 0 个引用"的噪音，
   * 而"没提交这个字段"与"提交了空列表"在 manifest 里是两种语义。
   *
   * mention 只投 `{type, id}` —— 客户端**不得**提交 label（Req 5.5 / `MentionRef`
   * 是 `extra="forbid"`，多一个 label 键整个请求会被拒）。
   */
  function buildExtrasPayload(extras: ChatRunExtras): Record<string, unknown> {
    const payload: Record<string, unknown> = {}
    const mentions = (extras.mentions ?? []).filter((m) => m && m.type && m.id)
    if (mentions.length > 0) {
      payload.mentions = mentions.map((m) => ({ type: m.type, id: m.id }))
    }
    const attachmentIds = (extras.attachmentIds ?? []).filter(Boolean)
    if (attachmentIds.length > 0) {
      payload.attachment_ids = attachmentIds
    }
    const projectAttachmentIds = (extras.projectAttachmentIds ?? []).filter(Boolean)
    if (projectAttachmentIds.length > 0) {
      payload.project_attachment_ids = projectAttachmentIds
    }
    if (extras.reviewMode) {
      payload.review_mode = true
      if (extras.sheetName) payload.sheet_name = extras.sheetName
    }
    // 需求 6.1：开关关闭 / 读不到草稿时**连键都不出现**（"没提交"与"提交空对象"
    // 在服务端 manifest 里是两种语义，且后端 `extra="forbid"` 对空对象会按字段缺失报 422）。
    if (extras.draftOverlay) {
      payload.draft_overlay = extras.draftOverlay
    }
    return payload
  }

  async function sendMessageNewApi(query: string, extras: ChatRunExtras): Promise<void> {
    const host = hostRequest.value.host!
    const idempotencyKey = newIdempotencyKey()

    // Phase 1: POST /runs
    const res = await fetch('/api/ai-chat/runs', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${getToken()}`,
      },
      body: JSON.stringify({
        host: {
          type: host.type,
          id: host.id,
          project_id_assertion: host.projectId,
          year_assertion: host.year,
        },
        query,
        idempotency_key: idempotencyKey,
        ...buildExtrasPayload(extras),
      }),
    })

    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      const { code: bizCode, message: bizMessage } = readAiChatError(body)
      const code = bizCode || 'unknown'
      // 🔴 Req 13.6：429 限流时解析 remaining/reset/retry_after 并更新 store
      if (res.status === 429 && body?.data) {
        runStore.setQuota({
          remaining: body.data.remaining ?? 0,
          reset: body.data.reset ?? null,
          retryAfter: body.data.retry_after ?? 5,
        })
      }
      const err = new Error(code) as any
      err.status = res.status
      // 服务端中文原因随错误带出，供失败气泡展示。
      err.reason = bizMessage
      throw err
    }

    const runData = await res.json()
    const data = runData?.data ?? runData
    const { run_id, session_id, events_url } = data

    // Phase 2: start run state + subscribe to SSE
    runStore.startRun({ runId: run_id, sessionId: session_id, eventsUrl: events_url })

    // Listen for events to build assistant message
    let assistantText = ''
    let assistantCitations: Citation[] = []
    let assistantMessageId: string | null = null
    /**
     * 本轮 overlay 的裁决结果（需求 2.5 / design §5.5）。
     *
     * 来源是 `context_ready` 的 manifest —— 服务端把 overlay 条目按裁决分组下发
     * （`included` / `denied` / …），顶层另有 `draft_overlay_included`。这里**不另建
     * 通知通道**：面板本来就把 manifest 存进 store 并渲染检视器，本条只是把与
     * 「未保存草稿」有关的那一条挂到消息上。
     */
    let assistantDraftOverlay: ChatDraftOverlayNotice | undefined

    const unsubDelta = runStore.on('delta', (event: ChatEvent) => {
      assistantText += (event.payload?.text ?? event.payload?.content ?? '')
      if (event.message_id) assistantMessageId = event.message_id
    })

    const unsubContextReady = runStore.on('context_ready', (event: ChatEvent) => {
      const notice = readDraftOverlayNotice(event.payload?.manifest)
      if (notice) assistantDraftOverlay = notice
    })

    const unsubCitation = runStore.on('citation', (event: ChatEvent) => {
      if (event.payload?.citations) {
        assistantCitations = event.payload.citations
      }
    })

    const unsubDone = runStore.on('done', () => {
      finalizeMessage('completed')
    })

    const unsubError = runStore.on('error', () => {
      finalizeMessage('failed')
    })

    const unsubCancelled = runStore.on('cancelled', () => {
      finalizeMessage('cancelled')
    })

    function finalizeMessage(status: 'completed' | 'failed' | 'cancelled') {
      unsubDelta()
      unsubContextReady()
      unsubCitation()
      unsubDone()
      unsubError()
      unsubCancelled()

      if (status === 'completed' && assistantText) {
        messages.value.push({
          id: assistantMessageId || `ai_${Date.now()}`,
          role: 'assistant',
          text: assistantText,
          citations: assistantCitations.length > 0 ? assistantCitations : undefined,
          runId: run_id,
          status: 'completed',
          ...(assistantDraftOverlay ? { draftOverlay: assistantDraftOverlay } : {}),
        })
        // 防御性兜底：dispatch('done') 已清流式缓冲，这里再兜一次 ——
        // 终态 guard 下 done 事件不会二次 dispatch，双保险保证
        // 模板底部 v-if="streamingDelta" 的占位块不残留同一全文。
        runStore.streamingDelta = ''
      } else if (status === 'failed') {
        messages.value.push({
          id: `err_${Date.now()}`,
          role: 'assistant',
          text: runStore.displayError || 'AI 服务暂不可用，请稍后重试。',
          status: 'failed',
        })
      } else if (status === 'cancelled') {
        if (assistantText) {
          messages.value.push({
            id: assistantMessageId || `ai_${Date.now()}`,
            role: 'assistant',
            text: assistantText + '\n\n⏹️ 已取消',
            citations: assistantCitations.length > 0 ? assistantCitations : undefined,
            runId: run_id,
            status: 'cancelled',
            ...(assistantDraftOverlay ? { draftOverlay: assistantDraftOverlay } : {}),
          })
        }
      }
    }

    // Start subscribing (non-blocking — runs in background)
    await runStore.subscribe()
  }

  // ---------------------------------------------------------------------------
  // 旧路径：单 POST streaming（USE_LEGACY_STREAMING = true 时使用）
  // ---------------------------------------------------------------------------

  async function sendMessageLegacy(query: string): Promise<void> {
    const host = hostRequest.value.host!
    const { docType, docId } = hostPathSegments(host)

    const res = await fetch(`/api/ai-chat/doc/${docType}/${docId}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${getToken()}`,
      },
      body: JSON.stringify({
        query,
        year: host.year,
        project_id: host.projectId,
      }),
    })

    if (!res.ok) throw new Error(`HTTP ${res.status}`)

    const reader = res.body?.getReader()
    if (!reader) throw new Error('No stream')
    const decoder = new TextDecoder()
    let fullText = ''
    let citations: Citation[] = []

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      const chunk = decoder.decode(value, { stream: true })
      const lines = chunk.split('\n')
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const raw = line.slice(6).trim()
        if (!raw || raw === '[DONE]') continue
        try {
          const event = JSON.parse(raw)
          if (event.type === 'citations') citations = event.data || []
          else if (event.type === 'content') fullText += event.data
        } catch {
          fullText += raw
        }
      }
    }

    messages.value.push({
      id: `ai_${Date.now()}`,
      role: 'assistant',
      text: fullText || '（无回复）',
      citations: citations.length > 0 ? citations : undefined,
      status: 'completed',
    })
  }

  // ---------------------------------------------------------------------------
  // 公共 sendMessage 入口
  // ---------------------------------------------------------------------------

  async function sendMessage(query?: string, extras: ChatRunExtras = {}): Promise<void> {
    const text = (query ?? draft.value).trim()
    if (!text || loading.value) return

    const host = hostRequest.value.host
    if (!hostAvailable.value || !host) {
      messages.value.push({
        id: `err_${Date.now()}`,
        role: 'assistant',
        text: hostUnavailableReason.value ?? '当前页面无法解析文档上下文，AI 对话不可用。',
        status: 'failed',
      })
      return
    }

    // 🔴 2026-10-28 顺序修复：先 reset 再 push 用户消息（用户消息只 push 一次）。
    // reset 会 abort 上一轮 SSE、清 eventHandlers 与 streamingDelta；
    // 若放在 push 之后，残留的事件 handler 仍可能向 messages 追加旧轮内容。
    runStore.reset()

    // 添加用户消息
    messages.value.push({
      id: `user_${Date.now()}`,
      role: 'user',
      text,
    })
    draft.value = ''
    loading.value = true

    try {
      if (USE_LEGACY_STREAMING) {
        await sendMessageLegacy(text)
      } else {
        await sendMessageNewApi(text, extras)
      }
    } catch (e: any) {
      const errorCode = e?.message ?? ''
      // 🔴 Req 13.6：限流触发时恢复 draft 并保留用户消息（不弹通用错误）
      if (errorCode === 'rate_limited' || e?.status === 429) {
        // 恢复草稿 — 用户无需重新输入
        draft.value = text
        // 移除刚添加的用户消息（避免重复）
        const lastUserIdx = messages.value.findLastIndex(m => m.role === 'user' && m.text === text)
        if (lastUserIdx >= 0) messages.value.splice(lastUserIdx, 1)
        // quota 信息已由 runStore.retryAfter / quotaRemaining 持有；
        // 旧的 ChatQuotaCountdown 组件已于 2026-11-15 随零挂载 Chat 壳一并删除，
        // 倒计时由 PlatformAiChatPanel 自身按 runStore.quotaRemaining 渲染。
      } else if (!messages.value.find((m) => m.status === 'failed' && m.id.startsWith('err_'))) {
        messages.value.push({
          id: `err_${Date.now()}`,
          role: 'assistant',
          text: (e?.reason as string) || 'AI 服务暂不可用，请稍后重试。',
          status: 'failed',
        })
      }
    } finally {
      loading.value = false
    }
  }

  // ---------------------------------------------------------------------------
  // Cancel
  // ---------------------------------------------------------------------------

  async function cancelRun(): Promise<void> {
    // Abort SSE subscription
    runStore.cancel()
    // Call cancel endpoint
    if (runStore.runId) {
      try {
        await fetch(`/api/ai-chat/runs/${runStore.runId}/cancel`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${getToken()}` },
        })
      } catch { /* best effort */ }
    }
    loading.value = false
  }

  // ---------------------------------------------------------------------------
  // Adopt
  // ---------------------------------------------------------------------------

  /**
   * 把 assistant 回复送进待确认流。
   *
   * 无显式目标时只允许当前底稿或附注就地采纳。全局、报表和知识库宿主
   * 必须先选择目标，避免把不可写的来源宿主当作接收目标而发送必然失败的请求。
   */
  async function adoptContent(
    messageId: string,
    target?: AdoptTarget,
  ): Promise<{ success: boolean; code?: string; message?: string }> {
    if (!isServerMessageId(messageId)) {
      return {
        success: false,
        code: 'message_id_not_server_issued',
        message: '该回复尚未取得服务端消息编号，请刷新会话后再采纳',
      }
    }
    const host = hostRequest.value.host
    if (!hostAvailable.value || !host) {
      return {
        success: false,
        code: 'host_unavailable',
        message: hostUnavailableReason.value ?? '当前页面无法解析文档上下文',
      }
    }
    const dest = target?.host ?? host
    if (!canAdoptInPlace(dest)) {
      return {
        success: false,
        code: 'adopt_target_required',
        message: '请先选择要采纳到的底稿或附注章节',
      }
    }
    const body: Record<string, unknown> = {
      message_id: messageId,
      host: toAdoptHost(dest),
      idempotency_key: newIdempotencyKey(),
    }
    if (!sameHost(dest, host)) body.source_host = toAdoptHost(host)
    const targetCell = (target?.targetCell ?? '').trim()
    if (targetCell) body.target_cell = targetCell.slice(0, 120)

    try {
      const res = await fetch('/api/ai-chat/adopt', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify(body),
      })
      if (res.ok) {
        // 目标项目才会新增待确认记录。只在这里派发一次，面板不再重复派发。
        if (dest.projectId) eventBus.emit('ai-content:adopted', { projectId: dest.projectId })
        return { success: true }
      }
      const { code, message } = await readAiChatErrorResponse(res)
      return { success: false, code, message }
    } catch {
      return { success: false, code: 'network_error', message: '网络异常，采纳未生效' }
    }
  }

  // ---------------------------------------------------------------------------
  // Cleanup
  // ---------------------------------------------------------------------------

  onBeforeUnmount(() => {
    runStore.reset()
  })

  return {
    // State
    messages,
    loading,
    draft,
    hostRequest,
    hostAvailable,
    hostUnavailableReason,
    // Run state (delegated to store)
    phase: computed<RunPhase>(() => runStore.phase),
    streamingDelta: computed(() => runStore.streamingDelta),
    displayError: computed(() => runStore.displayError),
    isActive: computed(() => runStore.isActive),
    // Methods
    sendMessage,
    cancelRun,
    fetchHistory,
    clearHistory,
    adoptContent,
  }
}
