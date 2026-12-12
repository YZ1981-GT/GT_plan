/**
 * useD4FormData — D4 营业收入数据加载/debounce保存/即时保存/批量保存
 *
 * Spec: .kiro/specs/d4-operating-revenue/
 * Task: 3.1
 *
 * 职责：
 * - 从 GET /api/workpapers/:wpId/checklist-responses 加载 D4-* 数据
 * - debounce 2s 文本字段保存（per item_id 独立计时器）
 * - 结论/状态/选择类字段立即保存（saveImmediate）
 * - 批量保存（saveBatch）
 * - 组件卸载时 flush 未保存数据（onScopeDispose）
 * - trial_balance 回写：writebackTrialBalance（科目6001+6051）
 * - selfLoad逻辑（render-config?force_component_type=d4-operating-revenue）
 * - projectContext加载（含business_category/applicable_standards/has_export_business）
 */
import { ref, onScopeDispose, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { createChecklistCasClient } from '@/composables/workpaper/checklistCas'
import { createChecklistWriteQueue } from '../sync/checklistWriteQueue'
import type { ProjectClassificationTags } from '@/utils/ipoProjectUtils'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface ChecklistResponse {
  item_id: string
  conclusion: string | null
  remark: string | null
  version?: string
  updated_at?: string
}

export interface ProjectContext {
  business_category?: string
  /** R4：项目详情下发的后端分类 / 场景单一解释（IPO 组可见性优先读它） */
  project_classification?: ProjectClassificationTags | null
  applicable_standards?: string[]
  has_export_business?: boolean
  entity_name?: string
  audit_period_end?: string
  [key: string]: any
}

export interface UseD4FormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD4FormData(options: UseD4FormDataOptions) {
  const { wpId, projectId } = options

  const allResponses = ref<Map<string, ChecklistResponse>>(new Map())
  const isLoading = ref(false)
  const projectContext = ref<ProjectContext>({})

  // Per-item debounce timers
  const _debounceTimers = new Map<string, ReturnType<typeof setTimeout>>()
  const cas = createChecklistCasClient()
  /** 保存被 CAS 拒（409 / 428）的条目；宿主提示载入最新数据后清空（spec d3-d4-formula-hub-linkage R6） */
  const conflictItems = ref<string[]>([])
  const isCasConflict = (err: any) => {
    const status = err?.response?.status ?? err?.status
    return status === 409 || status === 428
  }
  const queue = createChecklistWriteQueue<ChecklistResponse>({
    readLatest: (itemId) => allResponses.value.get(itemId),
    // 版本冲突：后台（公式中枢关联 / 调整带入 / 明细跟随序时账）或他人先改过 ⇒ 重发同一份旧版本只会再被拒，冻结到载入最新
    blockOnError: isCasConflict,
    persist: async (items) => {
      if (!wpId.value) throw new Error('缺少底稿标识，无法保存')
      try {
        await cas.save({ wpId: wpId.value, projectId: projectId.value, items })
      } catch (err: any) {
        const msg = err?.message || ''
        if (isCasConflict(err)) {
          conflictItems.value = [...new Set([...conflictItems.value, ...items.map((i) => i.item_id)])]
          ElMessage.warning('本底稿已被后台或他人更新，这次修改没保存；请点页面上方「载入最新数据」后重做')
        } else if (msg !== 'canceled' && err?.code !== 'ERR_CANCELED') {
          ElMessage.error('保存失败，请稍后重试')
        }
        throw err
      }
    },
  })

  /** 只重载点名的条目（其余格保持当前值，含未保存的编辑）；后台更新提示「载入最新数据」用 */
  async function reloadItems(itemIds: readonly string[]): Promise<string[]> {
    const wanted = new Set(itemIds.filter((id) => typeof id === 'string' && id))
    if (!wpId.value || !wanted.size) return []
    const res = await api.get(`/api/workpapers/${wpId.value}/checklist-responses`)
    const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
    const picked = responses.filter((r) => wanted.has(r?.item_id))
    cas.remember(picked)
    const next = new Map(allResponses.value)
    for (const r of picked) {
      next.set(r.item_id, { item_id: r.item_id, conclusion: r.conclusion ?? null, remark: r.remark ?? null })
    }
    allResponses.value = next
    queue.resetBlockedError()
    return picked.map((r) => r.item_id)
  }

  /** 放弃某条目的本地未保存修改（不碰服务器） */
  function cancelPendingSave(itemId: string): void {
    const timer = _debounceTimers.get(itemId)
    if (timer) clearTimeout(timer)
    _debounceTimers.delete(itemId)
    queue.discard([itemId])
  }

  // ─── Load ────────────────────────────────────────────────────────────────

  async function loadResponses(): Promise<void> {
    if (!wpId.value) return
    try {
      const res = await api.get(`/api/workpapers/${wpId.value}/checklist-responses`)
      const responses: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      cas.remember(responses)
      const map = new Map<string, ChecklistResponse>()
      for (const r of responses) {
        if (r.item_id?.startsWith('D4-')) {
          map.set(r.item_id, {
            item_id: r.item_id,
            conclusion: r.conclusion ?? null,
            remark: r.remark ?? null,
          })
        }
      }
      allResponses.value = map
    } catch {
      ElMessage.warning('D4数据加载失败，可手动填写')
    }
  }

  async function loadProjectContext(): Promise<void> {
    if (!projectId.value) return
    try {
      const data = await api.get(`/api/projects/${projectId.value}`)
      const ctx = data || {}
      projectContext.value = {
        business_category: ctx.business_category ?? undefined,
        applicable_standards: ctx.applicable_standards ?? [],
        has_export_business: ctx.has_export_business ?? false,
        entity_name: ctx.entity_name ?? undefined,
        audit_period_end: ctx.audit_period_end ?? undefined,
        ...ctx,
      }
    } catch {
      // 项目加载失败：跳过，不阻塞
    }
  }

  /** selfLoad: 当组件在bundle内嵌时无htmlData，自行加载render-config */
  async function selfLoad(): Promise<void> {
    if (!wpId.value) return
    try {
      await api.get(
        `/api/workpapers/${wpId.value}/render-config?force_component_type=d4-operating-revenue`,
      )
    } catch {
      // selfLoad 失败不阻塞：组件仍可从 checklist_responses 加载数据
    }
  }

  /** 统一加载入口 */
  async function loadAll(): Promise<void> {
    isLoading.value = true
    try {
      await Promise.all([loadResponses(), loadProjectContext(), selfLoad()])
    } finally {
      isLoading.value = false
    }
  }

  // ─── Save ────────────────────────────────────────────────────────────────

  async function _doSave(items: ChecklistResponse[]): Promise<void> {
    if (items.length === 0) return
    queue.markMany(items.map((item) => item.item_id))
    await queue.flush()
  }

  /** 立即保存指定 item（结论/状态/选择类字段触发） */
  async function saveImmediate(itemId: string, data: Partial<ChecklistResponse>): Promise<void> {
    // 取消该 item 的 debounce 定时器
    const timer = _debounceTimers.get(itemId)
    if (timer) {
      clearTimeout(timer)
      _debounceTimers.delete(itemId)
    }

    // 合并到 allResponses
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
    const updated: ChecklistResponse = {
      ...existing,
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
    }
    allResponses.value.set(itemId, updated)

    await _doSave([updated])
  }

  /** 批量保存多个 items */
  async function saveBatch(items: Array<{ itemId: string; data: Partial<ChecklistResponse> }>): Promise<void> {
    // 🔴 同一批次不得重复提交相同 item_id：后端会**整批拒绝** → 该批全部数据丢失
    //    （联动回写常见：先写整表 JSON、再写其中某个汇总字段）。
    //    同 itemId 多次传入时后写覆盖先写，与「用户最后一次输入」语义一致。
    const deduped = [...new Map(items.map((it) => [it.itemId, it])).values()]
    const toSave: ChecklistResponse[] = []
    for (const { itemId, data } of deduped) {
      // 取消 debounce
      const timer = _debounceTimers.get(itemId)
      if (timer) {
        clearTimeout(timer)
        _debounceTimers.delete(itemId)
      }

      const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
      const updated: ChecklistResponse = {
        ...existing,
        ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
        ...(data.remark !== undefined ? { remark: data.remark } : {}),
      }
      allResponses.value.set(itemId, updated)
      toSave.push(updated)
    }

    await _doSave(toSave)
  }

  /** debounce 2s 文本字段保存（per item_id 独立计时器） */
  function debouncedSave(itemId: string, data: Partial<ChecklistResponse>): void {
    // 合并到 allResponses
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
    const updated: ChecklistResponse = {
      ...existing,
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
    }
    allResponses.value.set(itemId, updated)
    queue.mark(itemId)

    // 重置该 item 的定时器
    const prevTimer = _debounceTimers.get(itemId)
    if (prevTimer) clearTimeout(prevTimer)

    const timer = setTimeout(() => {
      _debounceTimers.delete(itemId)
      void queue.flush().catch(() => undefined)
    }, 2000)
    _debounceTimers.set(itemId, timer)
  }

  // ─── trial_balance 回写（已移除） ─────────────────────────────────────────
  // 原 writebackTrialBalance(accountCode, auditedAmount) 直调
  // PUT /api/projects/{pid}/trial-balance/writeback（科目 6001/6051）。其唯一消费者是
  // GtD4OperatingRevenue 的 handleD4Writeback 监听器，而 D4-1 改造（M1）已移除对应 dispatcher，
  // 使监听器 + 本方法双双成为孤儿死代码（grep 实证 0 dispatcher / 0 其他消费）。
  // 已移除 —— TB 回写走显式发布门 publish-to-tb（D4-1 已改造）。
  // spec: tb-writeback-explicit-publish-gate Task 17 批C（Property 9）

  // ─── Flush（组件卸载） ───────────────────────────────────────────────────

  async function _flushPending(): Promise<void> {
    for (const timer of _debounceTimers.values()) clearTimeout(timer)
    _debounceTimers.clear()
    // 子 composable 事件同步进入同一 queue；先 dispatch，再等待 queue 的唯一 drain。
    try {
      window.dispatchEvent(new CustomEvent('d4:flush-pending'))
    } catch {
      /* silent */
    }
    await queue.flush()
  }

  // ─── Lifecycle ───────────────────────────────────────────────────────────

  onScopeDispose(() => {
    void _flushPending().catch(() => {})
  })

  return {
    allResponses,
    isLoading,
    projectContext,
    loadAll,
    saveImmediate,
    saveBatch,
    debouncedSave,
    /** G5-1 D4 canary：flushHtml 前先冲掉 debounce，避免投影读到旧 store */
    flushPendingSave: _flushPending,
    reloadItems,
    cancelPendingSave,
    conflictItems,
  }
}

export default useD4FormData
