/**
 * 接入公式管理关联的底稿共用持久化（D5 / D6 / D7；与 `useD3FormData` 同一写法，spec d5-d6-d7-formula-hub-linkage R5）。
 *
 * 走共享 `useChecklistPersistence`（CAS 版本、只重载点名条目、放弃本地修改）：公式管理在后台改了本底稿（明细跟随四表、
 * 已审批调整带入）时，页面拿旧版本保存会被拒（409 / 428）而不是静默覆盖；宿主据 `conflictItems` 与
 * `useLinkagePushNotice` 提示「载入最新数据」。🔴 原先各底稿自建直连 `put` 无版本号，后写覆盖先写。
 *
 * 返回形状与原 `useD5/6/7FormData` 相同（`allResponses / isLoading / loadAll / saveImmediate / saveBatch /
 * debouncedSave / flushPendingSave`），另加 `reloadItems / cancelPendingSave / conflictItems / stateOf / hydrate`。
 */
import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { useChecklistPersistence } from '@/composables/workpaper/useChecklistPersistence'

export interface LinkedChecklistResponse {
  item_id: string
  conclusion: string | null
  remark: string | null
}

export interface UseLinkedFormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
  /** 本底稿的条目前缀（加载时只留这些） */
  prefixes: readonly string[]
  /** 加载失败提示里的底稿名（D7） */
  label: string
  /** selfLoad 用的 render-config `force_component_type`（触发后端渲染预填，不回填数据） */
  componentType: string
}

export function useLinkedFormData<T extends LinkedChecklistResponse = LinkedChecklistResponse>(
  options: UseLinkedFormDataOptions,
) {
  const { wpId, projectId } = options
  const persistence = useChecklistPersistence({ wpId, projectId, debounceMs: 2000 })
  const allResponses = persistence.responses as unknown as Ref<Map<string, T>>
  const isLoading = ref(false)
  /** 保存被 CAS 拒（409 / 428）的条目；宿主提示载入最新数据后清空 */
  const conflictItems = ref<string[]>([])

  async function loadResponses(): Promise<void> {
    if (!wpId.value) return
    try {
      await persistence.load()
      const mine = new Map<string, unknown>()
      for (const [itemId, response] of persistence.responses.value) {
        if (options.prefixes.some((p) => itemId.startsWith(p))) mine.set(itemId, response)
      }
      persistence.hydrate(mine)
    } catch {
      ElMessage.warning(`${options.label}数据加载失败，可手动填写`)
    }
  }

  async function selfLoad(): Promise<void> {
    if (!wpId.value) return
    try {
      await api.get(`/api/workpapers/${wpId.value}/render-config`,
        { params: { force_component_type: options.componentType }, _silent: true } as any)
    } catch {
      // selfLoad 失败不阻塞：组件仍可从 checklist_responses 加载数据
    }
  }

  async function loadAll(): Promise<void> {
    isLoading.value = true
    try {
      await Promise.all([loadResponses(), selfLoad()])
    } finally {
      isLoading.value = false
    }
  }

  function patchOf(data: Partial<T>): Partial<LinkedChecklistResponse> {
    return {
      ...(data.conclusion !== undefined ? { conclusion: data.conclusion } : {}),
      ...(data.remark !== undefined ? { remark: data.remark } : {}),
    }
  }

  async function doSave(entries: Array<{ itemId: string; data: Partial<T> }>): Promise<void> {
    if (!wpId.value || entries.length === 0) return
    try {
      await Promise.all(entries.map(({ itemId, data }) => persistence.save(itemId, patchOf(data))))
    } catch (err: any) {
      const status = err?.response?.status
      if (status === 409 || status === 428) {
        // 版本冲突：后台（公式中枢关联 / 调整带入）或他人先改过 ⇒ 重试也是同样结果，必须载入最新后重做
        conflictItems.value = [...new Set([...conflictItems.value, ...entries.map((e) => e.itemId)])]
        ElMessage.warning('本底稿已被后台或他人更新，这次修改没保存；请点页面上方「载入最新数据」后重做')
      } else if ((err?.message || '') !== 'canceled' && err?.code !== 'ERR_CANCELED') {
        ElMessage.error('保存失败，请稍后重试')
      }
    }
  }

  /** 立即保存指定 item（结论 / 状态 / 选择类字段触发） */
  async function saveImmediate(itemId: string, data: Partial<T>): Promise<void> {
    await doSave([{ itemId, data }])
  }

  /** 批量保存；🔴 同一批次相同 item_id 后写覆盖先写（后端整批拒绝重复键） */
  async function saveBatch(items: Array<{ itemId: string; data: Partial<T> }>): Promise<void> {
    await doSave([...new Map(items.map((it) => [it.itemId, it])).values()])
  }

  /** debounce 2s 文本字段保存（per item_id 独立计时器） */
  function debouncedSave(itemId: string, data: Partial<T>): void {
    persistence.saveDebounced(itemId, patchOf(data))
  }

  /** flush 掉 2s debounce 未落库的条目（sync bridge flushHtml 前、组件卸载时） */
  async function flushPendingSave(): Promise<void> {
    await persistence.flush()
  }

  return {
    allResponses,
    isLoading,
    loadAll,
    hydrate: persistence.hydrate,
    saveImmediate,
    saveBatch,
    debouncedSave,
    flushPendingSave,
    stateOf: persistence.stateOf,
    cancelPendingSave: persistence.cancel,
    reloadItems: persistence.reloadItems,
    conflictItems,
  }
}
