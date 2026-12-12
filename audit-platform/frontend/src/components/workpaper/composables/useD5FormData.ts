/**
 * useD5FormData — D5 应收款项融资数据加载 / debounce 保存 / 即时保存 / 批量保存
 *
 * Spec: .kiro/specs/d5-receivables-financing/ Task 3.1；d5-d6-d7-formula-hub-linkage R5
 *
 * 持久化走共享 `useLinkedFormData`（`useChecklistPersistence`：CAS 版本、只重载点名条目、放弃本地修改）：公式管理在
 * 后台改了本底稿（D5-2 跟随四表、已审批调整带入）时，页面拿旧版本保存会被拒而不是静默覆盖。
 * 🔴 原先自建直连 `api.put` 无版本号，后写覆盖先写。
 */
import type { Ref } from 'vue'
import { useLinkedFormData, type LinkedChecklistResponse } from './shared/useLinkedFormData'

export type ChecklistResponse = LinkedChecklistResponse

export interface UseD5FormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
}

export function useD5FormData(options: UseD5FormDataOptions) {
  return useLinkedFormData<ChecklistResponse>({
    wpId: options.wpId, projectId: options.projectId, prefixes: ['D5-'], label: 'D5',
    componentType: 'd5-receivables-financing',
  })
}

export default useD5FormData
