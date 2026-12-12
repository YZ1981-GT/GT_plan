/**
 * useD6FormData — D6 合同资产数据加载 / debounce 保存 / 即时保存 / 批量保存
 *
 * Spec: .kiro/specs/d6-contract-assets/；d5-d6-d7-formula-hub-linkage R5
 *
 * 持久化走共享 `useLinkedFormData`（`useChecklistPersistence`：CAS 版本、只重载点名条目、放弃本地修改）：公式管理在
 * 后台改了本底稿（D6-2 跟随四表、已审批调整带入 D6-2 / D6-3）时，页面拿旧版本保存会被拒而不是静默覆盖。
 * 🔴 原先自建直连 `api.put` 无版本号，后写覆盖先写。
 */
import type { Ref } from 'vue'
import { useLinkedFormData, type LinkedChecklistResponse } from './shared/useLinkedFormData'

export type ChecklistResponse = LinkedChecklistResponse

export interface UseD6FormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
  /** 兼容旧调用：数据一律经持久化层从 checklist-responses 加载（带版本号），不再用 htmlData 内嵌的快照 */
  htmlData?: Ref<any>
}

export function useD6FormData(options: UseD6FormDataOptions) {
  return useLinkedFormData<ChecklistResponse>({
    wpId: options.wpId, projectId: options.projectId, prefixes: ['D6-', 'D6A-'], label: 'D6',
    componentType: 'd6-contract-assets',
  })
}

export default useD6FormData
