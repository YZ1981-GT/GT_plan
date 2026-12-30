/**
 * useD1FormData — D1 应收票据唯一的读写层（宿主持有，各页经 `useD1Persistence()` 注入使用）
 *
 * Spec: .kiro/specs/d1-notes-receivable/ Task 2.1；
 *       .kiro/specs/d1-formula-management-and-save-integrity-closure/ R3（2026-12-09 收口）
 *
 * 🔴 R3 之前每个页面各自 `PUT /checklist-responses`、不带版本（后写覆盖先写），多处保存失败被静默吞掉：
 * 后台关联把已审批调整带入审定表后，开着的旧页面再保存一次就把它整串覆盖掉（台账已记「已带入」，
 * 不会再带 ⇒ 调整永久丢失；回滚事务实测复现）。现在：
 * - 全部保存经同一个写入队列（串行、按条目代际补存）+ 严格版本校验（`require_if_match`）；
 * - 后台或他人改过的条目再保存 ⇒ 409 / 428，队列冻结，宿主横幅提示「本次修改未保存」，
 *   「载入最新数据」后在新数据上重做（不做本地草稿，见 design §4.4）；
 * - 推送独占键（试算平衡表数）不随页面保存回写；
 * - 切在线编辑 / 离开页面前，屏障等待宿主与各页私有防抖里的写入全部落库。
 */
import { ref, nextTick, inject, onScopeDispose, type InjectionKey, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { getWpIndex } from '@/services/workpaperApi'
import {
  createChecklistCasClient,
  isNonRetryableChecklistSaveError,
} from '@/composables/workpaper/checklistCas'
import { isOwnedKey } from '@/generated/formulaPushOwnedKeys'
import { createChecklistWriteQueue } from '../sync/checklistWriteQueue'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface ChecklistItem {
  item_id: string
  conclusion: string | null
  remark: string | null
}

export type ChecklistResponse = ChecklistItem

/** 宿主提供给各页的写入口（`provide(D1_PERSISTENCE_KEY, …)`）。 */
export interface D1Persistence {
  /** 立即保存（写入本地 + 进队列并等待落库）；成功 true，失败已由宿主提示、返回 false。 */
  save: (items: ChecklistItem[]) => Promise<boolean>
  /** 文本类防抖保存（2s，宿主统一计时）。 */
  saveDebounced: (item: ChecklistItem) => void
}

export const D1_PERSISTENCE_KEY: InjectionKey<D1Persistence> = Symbol('d1Persistence')

/** 各页取宿主写入口。不在 D1 宿主内挂载（单测 / 独立预览）时写入只告警、不落库。 */
export function useD1Persistence(): D1Persistence {
  const injected = inject(D1_PERSISTENCE_KEY, null)
  if (injected) return injected
  return {
    save: async () => {
      console.warn('[D1] 页面未挂在 D1 宿主内，保存被忽略')
      return false
    },
    saveDebounced: () => {
      console.warn('[D1] 页面未挂在 D1 宿主内，保存被忽略')
    },
  }
}

/** 保存被拒（版本冲突 / 权限 / 校验）后宿主横幅显示的内容。 */
export interface D1SaveBlocked {
  message: string
}

function blockedMessage(err: any): string {
  const status = err?.response?.status ?? err?.status
  if (status === 409 || status === 428) {
    return '页面数据已被后台或他人更新，最近一次修改未保存。请点「载入最新数据」后在最新数据上重新修改。'
  }
  const detail = err?.response?.data?.detail ?? err?.response?.data
  const reason = (typeof detail === 'string' ? detail : detail?.message) || err?.message || ''
  return `保存被拒绝${reason ? `：${reason}` : ''}。请点「载入最新数据」后重新修改。`
}

function isCanceled(err: any): boolean {
  return err?.message === 'canceled' || err?.code === 'ERR_CANCELED'
}

function toItem(r: any): ChecklistResponse {
  return { item_id: r.item_id, conclusion: r.conclusion ?? null, remark: r.remark ?? null }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD1FormData(wpId: Ref<string>, projectId?: Ref<string>) {
  const allResponses = ref<Map<string, ChecklistResponse>>(new Map())
  const loading = ref(false)
  const saving = ref(false)
  /** 非 null ⇒ 队列已冻结（确定性拒绝），宿主显示横幅。 */
  const blocked = ref<D1SaveBlocked | null>(null)
  /** 每次整体换数据加一：宿主用它做页面 key，让只在挂载时读数据的页面重新读一次。 */
  const dataEpoch = ref(0)
  let reloading = false

  const cas = createChecklistCasClient()
  const queue = createChecklistWriteQueue<ChecklistResponse>({
    readLatest: (itemId) => allResponses.value.get(itemId),
    persist: async (items) => {
      if (!wpId.value) throw new Error('缺少底稿标识，无法保存')
      const kept = items.filter((it) => !isOwnedKey('D1', it.item_id))
      if (kept.length === 0) return
      saving.value = true
      try {
        // _silent：提示由本层统一给（网络类 ElMessage、确定性拒绝进横幅），避免全局拦截器再弹一次
        await cas.save({
          wpId: wpId.value, projectId: projectId?.value || undefined, items: kept,
          config: { _silent: true } as any,
        })
      } catch (err) {
        if (isCanceled(err)) throw err
        if (isNonRetryableChecklistSaveError(err)) blocked.value = { message: blockedMessage(err) }
        else ElMessage.error('保存失败，请检查网络后重试')
        throw err
      } finally {
        saving.value = false
      }
    },
    blockOnError: isNonRetryableChecklistSaveError,
    retry: { attempts: 3, initialDelayMs: 500 },
  })

  let saveTimer: ReturnType<typeof setTimeout> | null = null

  // ─── Load ────────────────────────────────────────────────────────────────

  function applyServerRows(rows: any[]): void {
    cas.remember(rows)
    const map = new Map<string, ChecklistResponse>()
    for (const r of rows) {
      if (typeof r?.item_id === 'string' && r.item_id.startsWith('D1-')) map.set(r.item_id, toItem(r))
    }
    allResponses.value = map
  }

  async function fetchRows(): Promise<any[]> {
    const res = await api.get(`/api/workpapers/${wpId.value}/checklist-responses`, { _dedupe: false } as any)
    return Array.isArray(res) ? res : (res?.data ?? [])
  }

  async function loadAll(): Promise<void> {
    if (!wpId.value) return
    loading.value = true
    try {
      applyServerRows(await fetchRows())
    } catch {
      ElMessage.warning('数据加载失败，可手动填写')
    } finally {
      loading.value = false
    }
  }

  /** render 快照（含库里行的 `version`，及后端临时种子）作初始数据。 */
  function hydrate(snapshot: Record<string, any>): void {
    const map = new Map<string, ChecklistResponse>()
    const withVersion: any[] = []
    for (const [k, v] of Object.entries(snapshot || {})) {
      const row = (v && typeof v === 'object') ? { item_id: k, ...v } : { item_id: k, remark: v }
      map.set(k, toItem(row))
      if (row.version) withVersion.push(row)
    }
    cas.remember(withVersion)
    allResponses.value = map
  }

  /**
   * 放弃本地未保存的修改，换成服务端最新数据并重挂页面。
   * `onlyIfChanged`：切换 sheet 时用 —— 有未落库写入或数据没变就什么也不做。
   */
  async function reload(opts: { onlyIfChanged?: boolean } = {}): Promise<boolean> {
    if (!wpId.value || reloading) return false
    let rows: any[]
    try {
      rows = await fetchRows()
    } catch {
      if (!opts.onlyIfChanged) ElMessage.warning('载入最新数据失败，请稍后重试')
      return false
    }
    if (opts.onlyIfChanged) {
      if (blocked.value || saveTimer || queue.pendingIds().length) return false
      const changed = rows.some((r) => typeof r?.item_id === 'string' && r.item_id.startsWith('D1-')
        && (r.version ?? r.updated_at) && cas.version(r.item_id) !== (r.version ?? r.updated_at))
      if (!changed) return false
    }
    reloading = true
    try {
      if (saveTimer) { clearTimeout(saveTimer); saveTimer = null }
      queue.discard(queue.pendingIds())
      queue.resetBlockedError()
      applyServerRows(rows)
      blocked.value = null
      dataEpoch.value += 1
      // 旧页面卸载时会把它手里的旧数据 flush 一遍 —— 那正是要放弃的内容
      await nextTick()
      await nextTick()
    } finally {
      reloading = false
    }
    return true
  }

  // ─── Save ────────────────────────────────────────────────────────────────

  /** 立即保存指定 items（结论 / 状态 / 选择 / 整表类字段）。 */
  async function saveImmediate(items: ChecklistItem[]): Promise<boolean> {
    if (reloading || items.length === 0) return false
    for (const item of items) allResponses.value.set(item.item_id, { ...item })
    queue.markMany(items.map((it) => it.item_id))
    if (saveTimer) { clearTimeout(saveTimer); saveTimer = null }
    try {
      await queue.flush()
      return true
    } catch {
      return false // 已由 persist / 横幅提示；屏障另经队列与 trackPendingWrite 拿到失败
    }
  }

  /** debounce 2000ms 文本字段保存。 */
  function saveDebouncedText(item: ChecklistItem): void {
    if (reloading) return
    allResponses.value.set(item.item_id, { ...item })
    queue.mark(item.item_id)
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      void queue.flush().catch(() => undefined)
    }, 2000)
  }

  /** 清防抖并等待全部落库；失败抛出（切在线编辑前必须知道）。 */
  async function flushPendingSave(): Promise<void> {
    if (saveTimer) { clearTimeout(saveTimer); saveTimer = null }
    await queue.flush()
  }

  // ─── Helper 方法 ─────────────────────────────────────────────────────────

  function getField(itemId: string): ChecklistResponse | undefined {
    return allResponses.value.get(itemId)
  }

  function setFieldImmediate(itemId: string, data: Partial<Omit<ChecklistResponse, 'item_id'>>): void {
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
    const updated: ChecklistResponse = {
      ...existing,
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
    }
    void saveImmediate([updated])
  }

  // 注：原 writebackTrialBalance（PUT /trial-balance/writeback）为零消费死代码，已移除。
  // D1-1 审定数回写走显式发布门（useD1Adjudication → publish-to-tb）。

  /** 读取 D1-2/D1-3 audit-sheet 子底稿数据供跨 sheet 引用 */
  async function loadSubWorkpaperData(subWpCode: string): Promise<Record<string, string | number>> {
    if (!projectId?.value) return {}
    try {
      const wpIndex = await getWpIndex(projectId.value)
      const subWp = wpIndex.find((w: any) => w.wp_code === subWpCode)
      if (!subWp?.wp_id) return {} // 条目 id 是索引 id，底稿 id 在 wp_id

      const res = await api.get(`/api/workpapers/${subWp.wp_id}/checklist-responses`)
      const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      const result: Record<string, string | number> = {}
      for (const r of responses) {
        if (r.remark != null) result[r.item_id] = r.remark
        if (r.conclusion != null) result[r.item_id] = r.conclusion
      }
      return result
    } catch {
      ElMessage.warning(`子底稿 ${subWpCode} 数据加载失败`)
      return {}
    }
  }

  onScopeDispose(() => {
    void flushPendingSave().catch(() => undefined)
  })

  const persistence: D1Persistence = { save: saveImmediate, saveDebounced: saveDebouncedText }

  return {
    allResponses,
    loading,
    saving,
    blocked,
    dataEpoch,
    loadAll,
    hydrate,
    reload,
    saveImmediate,
    saveDebouncedText,
    flushPendingSave,
    getField,
    setFieldImmediate,
    loadSubWorkpaperData,
    persistence,
  }
}

export default useD1FormData
