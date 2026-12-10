/**
 * useD3FormData — D3 预收账款数据加载 / debounce 保存 / 即时保存 / 批量保存
 *
 * Spec: .kiro/specs/d3-prepaid-accounts/ Task 3.1；d3-d4-formula-hub-linkage §3.4
 *
 * 持久化走共享 `useChecklistPersistence`（CAS 版本、只重载点名条目、放弃本地修改）：公式管理在后台改了本底稿
 * （D3-2 跟随四表、已审批调整带入）时，页面拿旧版本保存会被拒（409 / 428）而不是静默覆盖；宿主据 `conflictItems`
 * 与 `useLinkagePushNotice` 提示「载入最新数据」。🔴 原先自建直连 `api.put` 无版本号，后写覆盖先写。
 *
 * - 从 GET /api/workpapers/:wpId/checklist-responses 加载 D3-* 数据
 * - debounce 2s 文本字段保存（per item_id 独立计时器）；结论 / 状态 / 选择类字段立即保存
 * - 组件卸载时 flush 未保存数据（持久化层 onScopeDispose）
 * - selfLoad 逻辑（render-config?force_component_type=d3-prepaid-accounts）、关联方清单加载
 */
import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { useChecklistPersistence } from '@/composables/workpaper/useChecklistPersistence'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface ChecklistResponse {
  item_id: string
  conclusion: string | null
  remark: string | null
}

export interface UseD3FormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD3FormData(options: UseD3FormDataOptions) {
  const { wpId, projectId } = options

  const persistence = useChecklistPersistence({ wpId, projectId, debounceMs: 2000 })
  const allResponses = persistence.responses as unknown as Ref<Map<string, ChecklistResponse>>
  const isLoading = ref(false)
  /** 保存被 CAS 拒（409 / 428）的条目；宿主提示载入最新数据后清空 */
  const conflictItems = ref<string[]>([])

  // ─── Load ────────────────────────────────────────────────────────────────

  async function loadResponses(): Promise<void> {
    if (!wpId.value) return
    try {
      await persistence.load()
      const d3 = new Map<string, unknown>()
      for (const [itemId, response] of persistence.responses.value) {
        if (itemId.startsWith('D3-')) d3.set(itemId, response)
      }
      persistence.hydrate(d3)
    } catch {
      ElMessage.warning('D3数据加载失败，可手动填写')
    }
  }

  /** selfLoad: 当组件在bundle内嵌时无htmlData，自行加载render-config */
  async function selfLoad(): Promise<void> {
    if (!wpId.value) return
    try {
      await api.get(
        `/api/workpapers/${wpId.value}/render-config?force_component_type=d3-prepaid-accounts`,
        { _silent: true } as any,
      )
    } catch {
      // selfLoad 失败不阻塞：组件仍可从 checklist_responses 加载数据
    }
  }

  /** 统一加载入口 */
  async function loadAll(): Promise<void> {
    isLoading.value = true
    try {
      await Promise.all([loadResponses(), selfLoad()])
    } finally {
      isLoading.value = false
    }
  }

  /** 用 render-config snapshot 初始化（保留历史响应格式兼容） */
  function hydrate(source: unknown): void {
    persistence.hydrate(source)
  }

  /** 从项目关联方清单加载关联方名单 */
  async function loadRelatedParties(): Promise<string[]> {
    if (!projectId.value) return []
    try {
      const res = await api.get(
        `/api/projects/${projectId.value}/related-parties`,
        { _silent: true } as any,
      )
      const parties: any[] = Array.isArray(res) ? res : (res?.data ?? [])
      return parties.map((p: any) => (typeof p === 'string' ? p : p.name || p.party_name || '')).filter(Boolean)
    } catch {
      return []
    }
  }

  // ─── Save ────────────────────────────────────────────────────────────────

  function patchOf(data: Partial<ChecklistResponse>): Partial<ChecklistResponse> {
    return {
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
    }
  }

  async function doSave(entries: Array<{ itemId: string; data: Partial<ChecklistResponse> }>): Promise<void> {
    if (!wpId.value || entries.length === 0) return
    try {
      await Promise.all(entries.map(({ itemId, data }) => persistence.save(itemId, patchOf(data))))
    } catch (err: any) {
      const msg = err?.message || ''
      const status = err?.response?.status
      if (status === 409 || status === 428) {
        // 版本冲突：后台（公式中枢关联 / 调整带入）或他人先改过 ⇒ 重试也是同样结果，必须载入最新后重做
        conflictItems.value = [...new Set([...conflictItems.value, ...entries.map((e) => e.itemId)])]
        ElMessage.warning('本底稿已被后台或他人更新，这次修改没保存；请点页面上方「载入最新数据」后重做')
      } else if (msg !== 'canceled' && err?.code !== 'ERR_CANCELED') {
        ElMessage.error('保存失败，请稍后重试')
      }
    }
  }

  /** 立即保存指定 item（结论/状态/选择类字段触发） */
  async function saveImmediate(itemId: string, data: Partial<ChecklistResponse>): Promise<void> {
    await doSave([{ itemId, data }])
  }

  /**
   * 批量保存多个 items。
   * 🔴 同一批次不得重复提交相同 item_id（联动回写常见：先写整表 JSON、再写其中某个汇总字段）⇒ 后写覆盖先写。
   */
  async function saveBatch(items: Array<{ itemId: string; data: Partial<ChecklistResponse> }>): Promise<void> {
    await doSave([...new Map(items.map((it) => [it.itemId, it])).values()])
  }

  /** debounce 2s 文本字段保存（per item_id 独立计时器） */
  function debouncedSave(itemId: string, data: Partial<ChecklistResponse>): void {
    persistence.saveDebounced(itemId, patchOf(data))
  }

  /** flush 掉 2s debounce 未落库的条目（sync bridge flushHtml 前、组件卸载时） */
  async function flushPendingSave(): Promise<void> {
    await persistence.flush()
  }

  // 注：原 writebackTrialBalance（PUT /trial-balance/writeback，科目 2203）为零消费死代码，已移除。
  // D3-1 审定数回写走显式发布门（随批次改造），普通保存/数据变化不写 TB。
  // spec: tb-writeback-explicit-publish-gate Task 2 / Req 1,9。

  return {
    allResponses,
    isLoading,
    loadAll,
    hydrate,
    loadRelatedParties,
    saveImmediate,
    saveBatch,
    debouncedSave,
    // G5-1 D3-2 canary：sync bridge flushHtml 前需 flush 掉 2s debounce 未落库的行
    flushPendingSave,
    stateOf: persistence.stateOf,
    cancelPendingSave: persistence.cancel,
    reloadItems: persistence.reloadItems,
    conflictItems,
  }
}

export default useD3FormData
