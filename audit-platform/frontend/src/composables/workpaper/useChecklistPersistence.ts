/**
 * 统一 checklist response 持久化适配器。
 *
 * Feature: workpaper-maintainability-convergence / Task 2.1
 * Validates: Requirements 3.1, 3.2, 3.5, 3.8
 */
import { getCurrentScope, onScopeDispose, reactive, ref, type Ref } from 'vue'
import { api } from '@/services/apiProxy'
import {
  BACKGROUND_MERGE_WRITE_REFUSED_MESSAGE,
  isBackgroundMerging,
} from '@/components/workpaper/sync/backgroundMergeRegistry'
import { persistenceMetrics } from './usePersistenceMetrics'
import { createChecklistCasClient } from './checklistCas'
import { publishHtmlDraftSource } from './workpaperDraftOverlay'

export interface ChecklistResponse {
  item_id: string
  remark: string | null
  conclusion: string | null
  wp_ref?: string | null
  version?: string
  updated_at?: string
}

export type PersistenceStatus = 'idle' | 'dirty' | 'saving' | 'saved' | 'error' | 'conflict'

export interface PersistenceState {
  status: PersistenceStatus
  serverVersion?: string
  lastError?: string
}

export interface UseChecklistPersistenceOptions {
  wpId: Ref<string>
  projectId?: Ref<string | undefined>
  debounceMs?: number
  /** 保存提交成功后的横切回调（如 Runtime Boundary 自动版本快照）。 */
  onSaved?: (item: ChecklistResponse) => void | Promise<void>
}

export interface ChecklistPersistence {
  responses: Ref<Map<string, ChecklistResponse>>
  load(): Promise<void>
  /**
   * 只重载点名的那几个 item（其余格保持当前值，含用户尚未保存的编辑）。
   *
   * 🔴 为什么要有它：后端推送（公式推送 / 系统值）只改一小批后端独占键，宿主需要「只替换这几条」
   * 而不是整表 `load()`（整表会把用户正在编辑、还没保存的别处内容静默盖掉）。原先 K1 宿主自己
   * 发 `GET /api/workpapers/{id}/checklist-responses` 来做这件事 —— 那就是 K 轮收敛掉的「宿主层
   * 裸端点」：读写各自一份、CAS 版本与 committed 快照两处记账。读路径收口到这里之后，宿主只说
   * 「重载这几个 key」。
   */
  reloadItems(itemIds: readonly string[]): Promise<string[]>
  hydrate(source: unknown): void
  save(itemId: string, patch: Partial<ChecklistResponse>): Promise<void>
  saveDebounced(itemId: string, patch: Partial<ChecklistResponse>): void
  flush(itemId?: string): Promise<void>
  cancel(itemId?: string): void
  stateOf(itemId: string): PersistenceState
}

type StateRecord = PersistenceState & Record<string, unknown>

function normalizedItem(itemId: string, source?: Partial<ChecklistResponse>): ChecklistResponse {
  return {
    item_id: itemId,
    remark: source?.remark ?? null,
    conclusion: source?.conclusion ?? null,
    wp_ref: source?.wp_ref ?? null,
    ...(source?.version ? { version: source.version } : {}),
    ...(source?.updated_at ? { updated_at: source.updated_at } : {}),
  }
}

function sourceItems(source: unknown): unknown[] {
  if (source instanceof Map) return [...source.values()]
  if (Array.isArray(source)) return source
  if (!source || typeof source !== 'object') return []

  const value = source as Record<string, unknown>
  if (typeof value.item_id === 'string') return [value]
  for (const key of ['data', 'responses', 'items', 'responses_snapshot', 'checklist_responses']) {
    if (key in value) {
      const nested = sourceItems(value[key])
      if (nested.length > 0 || Array.isArray(value[key])) return nested
    }
  }

  // render-config 的 responses_snapshot/checklist_responses 可能是
  // { [item_id]: { remark, conclusion } }，hydrate 时补回稳定 item_id。
  const mapped = Object.entries(value).flatMap(([itemId, item]) => {
    if (!item || typeof item !== 'object') return []
    const record = item as Record<string, unknown>
    if (!('remark' in record) && !('conclusion' in record) && !('wp_ref' in record)) return []
    return [{ ...record, item_id: typeof record.item_id === 'string' ? record.item_id : itemId }]
  })
  return mapped
}

function versionOf(item: Partial<ChecklistResponse> | undefined): string | undefined {
  return item?.version ?? item?.updated_at
}

function messageOf(error: unknown): string {
  if (error instanceof Error && !(error as any)?.response) return error.message
  const detail = (error as any)?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.message === 'string') {
    return detail.message
  }
  if (error instanceof Error) return error.message
  return '保存失败，请重试'
}

function isCanceled(error: unknown): boolean {
  return (error as any)?.code === 'ERR_CANCELED' || (error as any)?.name === 'CanceledError'
}

export function useChecklistPersistence(
  options: UseChecklistPersistenceOptions,
): ChecklistPersistence {
  const { wpId, projectId, debounceMs = 800 } = options
  const responses = ref(new Map<string, ChecklistResponse>()) as Ref<Map<string, ChecklistResponse>>
  const committed = new Map<string, ChecklistResponse>()
  const states = new Map<string, StateRecord>()
  const timers = new Map<string, ReturnType<typeof setTimeout>>()
  const pending = new Set<string>()
  const revisions = new Map<string, number>()
  const generations = new Map<string, number>()
  const inFlight = new Map<string, Promise<void>>()
  const controllers = new Map<string, AbortController>()
  const cas = createChecklistCasClient()
  /**
   * `pending` 的响应式镜像（只读计数）。
   *
   * `pending` 本身是普通 `Set`：AI 面板的「有没有未保存修改」是 computed，普通 Set 的增删
   * 不触发任何重算 ⇒ 面板会一直显示打开时那一态。这里只镜像**数量**，不复制内容。
   */
  const pendingCount = ref(0)

  /** 唯一的 pending 增删入口（顺手推进响应式计数）。 */
  function setPending(itemId: string, on: boolean): void {
    if (on) pending.add(itemId)
    else pending.delete(itemId)
    pendingCount.value = pending.size
  }

  function stateOf(itemId: string): PersistenceState {
    let state = states.get(itemId)
    if (!state) {
      state = reactive<StateRecord>({ status: 'idle' })
      states.set(itemId, state)
    }
    return state
  }

  function setState(itemId: string, next: PersistenceState): void {
    const state = stateOf(itemId) as StateRecord
    state.status = next.status
    state.serverVersion = next.serverVersion
    state.lastError = next.lastError
  }

  function currentGeneration(itemId: string): number {
    return generations.get(itemId) ?? 0
  }

  function applyPatch(itemId: string, patch: Partial<ChecklistResponse>): number {
    const current = responses.value.get(itemId) ?? normalizedItem(itemId)
    const updated = normalizedItem(itemId, { ...current, ...patch, item_id: itemId })
    responses.value.set(itemId, updated)
    const revision = (revisions.get(itemId) ?? 0) + 1
    revisions.set(itemId, revision)
    setState(itemId, { status: 'dirty', serverVersion: stateOf(itemId).serverVersion })
    persistenceMetrics.trackDirty(itemId)
    return revision
  }

  async function persist(
    itemId: string,
    snapshot: ChecklistResponse,
    revision: number,
    generation: number,
  ): Promise<void> {
    if (generation !== currentGeneration(itemId)) return
    if (!wpId.value) {
      const error = new Error('缺少 wpId，无法保存 checklist response')
      setState(itemId, { status: 'error', lastError: error.message })
      throw error
    }
    if (isBackgroundMerging(wpId.value)) {
      // 在线编辑的改动正在后台合并（spec oo-return-to-form-dead-end-and-save-speed R4.4）：落地后表单按
      // 结果重载，此刻写进去要么被覆盖、要么盖掉合并结果 ⇒ 拒写并丢弃（表单已只读，正常走不到这里）。
      const error = new Error(BACKGROUND_MERGE_WRITE_REFUSED_MESSAGE)
      setState(itemId, { status: 'error', serverVersion: stateOf(itemId).serverVersion, lastError: error.message })
      setPending(itemId, false)
      throw error
    }

    setState(itemId, { status: 'saving', serverVersion: stateOf(itemId).serverVersion })
    const controller = new AbortController()
    controllers.set(itemId, controller)
    try {
      const result = await cas.save({
        wpId: wpId.value,
        projectId: projectId?.value,
        items: [snapshot],
        config: { signal: controller.signal, _silent: true } as any,
      })
      if (generation !== currentGeneration(itemId)) return

      const saved = sourceItems(result)[0] as Partial<ChecklistResponse> | undefined
      const persisted = normalizedItem(itemId, { ...snapshot, ...saved })
      committed.set(itemId, persisted)
      const currentRevision = revisions.get(itemId) ?? 0
      if (revision === currentRevision) {
        responses.value.set(itemId, persisted)
        setPending(itemId, false)
        setState(itemId, { status: 'saved', serverVersion: versionOf(persisted) })
        persistenceMetrics.untrackDirty(itemId)
      } else {
        // A newer local patch arrived while this request was in flight. Keep that
        // optimistic value dirty, but remember the actual server baseline so an
        // explicit cancel rolls back to the latest successful save.
        setState(itemId, { status: 'dirty', serverVersion: versionOf(persisted) })
      }
      persistenceMetrics.recordSaveSuccess()
      try {
        await options.onSaved?.(persisted)
      } catch (callbackError) {
        // 横切能力失败不得把已经成功提交的数据伪装成保存失败。
        console.warn('[ChecklistPersistence] onSaved callback failed:', callbackError)
      }
    } catch (error) {
      if (generation !== currentGeneration(itemId) || isCanceled(error)) return
      const responseStatus = (error as any)?.response?.status
      const status = responseStatus === 409 || responseStatus === 428 ? 'conflict' : 'error'
      setState(itemId, {
        status,
        serverVersion: versionOf(committed.get(itemId)),
        lastError: messageOf(error),
      })
      if (status === 'conflict') {
        persistenceMetrics.recordConflict()
      } else {
        persistenceMetrics.recordSaveError()
      }
      setPending(itemId, true)
      throw error
    } finally {
      if (controllers.get(itemId) === controller) controllers.delete(itemId)
    }
  }

  async function flushOne(itemId: string): Promise<void> {
    const active = inFlight.get(itemId)
    if (active) {
      try { await active } catch { /* retry latest pending value below */ }
    }
    if (!pending.has(itemId)) return
    const snapshot = normalizedItem(itemId, responses.value.get(itemId))
    const revision = revisions.get(itemId) ?? 0
    const generation = currentGeneration(itemId)
    const operation = persist(itemId, snapshot, revision, generation)
    inFlight.set(itemId, operation)
    try { await operation } finally {
      if (inFlight.get(itemId) === operation) inFlight.delete(itemId)
    }
  }

  function hydrate(source: unknown): void {
    const next = new Map<string, ChecklistResponse>()
    const items = sourceItems(source)
    cas.remember(items)
    for (const raw of items) {
      if (!raw || typeof raw !== 'object') continue
      const item = raw as Partial<ChecklistResponse>
      if (!item.item_id) continue
      const normalized = normalizedItem(item.item_id, item)
      next.set(item.item_id, normalized)
      committed.set(item.item_id, normalized)
      setState(item.item_id, { status: 'saved', serverVersion: versionOf(normalized) })
    }
    responses.value = next
  }

  async function load(): Promise<void> {
    if (!wpId.value) return
    hydrate(await api.get<unknown>(`/api/workpapers/${wpId.value}/checklist-responses`))
  }

  async function reloadItems(itemIds: readonly string[]): Promise<string[]> {
    const wanted = new Set(itemIds.filter((id) => typeof id === 'string' && id));
    if (!wpId.value || !wanted.size) return []
    const items = sourceItems(await api.get<unknown>(`/api/workpapers/${wpId.value}/checklist-responses`))
    const picked = items.filter((raw) => {
      const id = (raw as Partial<ChecklistResponse> | null)?.item_id
      return typeof id === 'string' && wanted.has(id)
    })
    cas.remember(picked)
    const next = new Map(responses.value)
    const reloaded: string[] = []
    for (const raw of picked) {
      const item = raw as Partial<ChecklistResponse>
      const normalized = normalizedItem(item.item_id as string, item)
      next.set(normalized.item_id, normalized)
      committed.set(normalized.item_id, normalized)
      setState(normalized.item_id, { status: 'saved', serverVersion: versionOf(normalized) })
      reloaded.push(normalized.item_id)
    }
    responses.value = next
    return reloaded
  }

  /**
   * 这次保存什么也不改：该条目没有未落库的改动、没有在途请求，打上补丁后与库里的值
   * （最近一次载入 / 保存成功）逐字段相同。
   *
   * 典型来源是「载入回填」：数据到达 / 重新载入后，页面把库里的值赋给本地字段，监听该字段的
   * 保存逻辑又把同一个值存回去 —— 打开底稿就产生写入。这类调用在这里统一跳过。
   * 有未落库改动时不跳过（用户改成 A 又改回原值，A 的定时保存还在排队，必须用原值覆盖）。
   */
  function isNoopPatch(itemId: string, patch: Partial<ChecklistResponse>): ChecklistResponse | null {
    if (pending.has(itemId) || inFlight.has(itemId)) return null
    const base = committed.get(itemId)
    if (!base) return null
    const next = normalizedItem(itemId, { ...base, ...patch, item_id: itemId })
    const same = next.remark === base.remark
      && next.conclusion === base.conclusion
      && next.wp_ref === base.wp_ref
    return same ? next : null
  }

  async function save(itemId: string, patch: Partial<ChecklistResponse>): Promise<void> {
    const timer = timers.get(itemId)
    if (timer) clearTimeout(timer)
    timers.delete(itemId)
    const noop = isNoopPatch(itemId, patch)
    if (noop) {
      responses.value.set(itemId, noop)
      return
    }
    applyPatch(itemId, patch)
    setPending(itemId, true)
    await flushOne(itemId)
  }

  function saveDebounced(itemId: string, patch: Partial<ChecklistResponse>): void {
    const noop = isNoopPatch(itemId, patch)
    if (noop) {
      responses.value.set(itemId, noop)
      return
    }
    applyPatch(itemId, patch)
    setPending(itemId, true)
    const timer = timers.get(itemId)
    if (timer) clearTimeout(timer)
    timers.set(itemId, setTimeout(() => {
      timers.delete(itemId)
      void flushOne(itemId).catch(() => undefined)
    }, debounceMs))
  }

  async function flush(itemId?: string): Promise<void> {
    const itemIds = itemId ? [itemId] : [...pending]
    for (const id of itemIds) {
      const timer = timers.get(id)
      if (timer) clearTimeout(timer)
      timers.delete(id)
    }
    await Promise.all(itemIds.map(flushOne))
  }

  function cancel(itemId?: string): void {
    const itemIds = itemId
      ? [itemId]
      : [...new Set([...pending, ...timers.keys(), ...controllers.keys()])]
    for (const id of itemIds) {
      const timer = timers.get(id)
      if (timer) clearTimeout(timer)
      timers.delete(id)
      controllers.get(id)?.abort()
      controllers.delete(id)
      generations.set(id, currentGeneration(id) + 1)
      setPending(id, false)
      const previous = committed.get(id)
      if (previous) {
        responses.value.set(id, normalizedItem(id, previous))
        setState(id, { status: 'saved', serverVersion: versionOf(previous) })
      } else {
        responses.value.delete(id)
        setState(id, { status: 'idle' })
      }
    }
  }

  if (getCurrentScope()) onScopeDispose(() => { void flush().catch(() => undefined) })

  /**
   * 把「本宿主有未保存修改」这件事登记给 AI 面板（spec chat-host-draft-overlay Task 4）。
   *
   * 未保存内容的**唯一**真源就是这里的 `pending`（`applyPatch` 一写就进、落库成功才出），
   * 所以不另建一套 dirty 标记。正文按 `item_id` 排序后逐条序列化成 JSON：
   *
   * * 用 JSON 而不是拼字符串 —— 审计底稿的备注里常有 `|` / 换行 / 全角标点，拼字符串
   *   会把两格的内容混成一句，模型据此作答就是错的；
   * * 排序保证同一次未保存状态每次取值**逐字相同**（服务端按 sha256 判重，顺序抖动会让
   *   同一份草稿算出不同 hash）。
   *
   * 只取 `pending` 里的条目：已经落库的内容服务端自己读得到，重复纳入既浪费 token 又让
   * 模型看到两份「同一格的两个值」。
   */
  const unregisterDraftSource = publishHtmlDraftSource(wpId.value, {
    label: 'useChecklistPersistence',
    hasUnsaved: () => pendingCount.value > 0,
    currentDraftContent: () => {
      if (pendingCount.value === 0) return null
      const items = [...pending]
        .sort((left, right) => left.localeCompare(right))
        .flatMap((itemId) => {
          const item = responses.value.get(itemId)
          return item ? [item] : []
        })
      return items.length > 0 ? JSON.stringify(items) : null
    },
  })
  if (getCurrentScope()) onScopeDispose(unregisterDraftSource)

  return { responses, load, reloadItems, hydrate, save, saveDebounced, flush, cancel, stateOf }
}

export default useChecklistPersistence
