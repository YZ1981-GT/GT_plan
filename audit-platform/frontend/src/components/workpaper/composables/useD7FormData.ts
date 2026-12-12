/**
 * useD7FormData — D7 合同负债数据加载 / debounce 保存 / 即时保存 / 批量保存
 *
 * Spec: .kiro/specs/d7-contract-liabilities/ Task 3.1；d5-d6-d7-formula-hub-linkage R5
 *
 * 持久化走共享 `useLinkedFormData`（`useChecklistPersistence`：CAS 版本、只重载点名条目、放弃本地修改）：公式管理在
 * 后台改了本底稿（D7-2 跟随四表、已审批调整带入、D7-4 试算表借贷合计）时，页面拿旧版本保存会被拒而不是静默覆盖。
 * 🔴 原先自建直连 `http.put` 无版本号；按 item 拼路径的保存路由不存在（spec voucher-identity-writeback-and-audit-phase
 * 任务 14），现统一走批量端点。原 writebackTrialBalance（科目 2205）为零消费死代码，已移除；D7-1 审定数回写走显式发布门。
 */
import type { Ref } from 'vue'
import { useLinkedFormData, type LinkedChecklistResponse } from './shared/useLinkedFormData'

export type ChecklistResponse = LinkedChecklistResponse

export interface UseD7FormDataOptions {
  wpId: Ref<string>
  projectId: Ref<string>
  /** 兼容旧调用：数据一律经持久化层从 checklist-responses 加载（带版本号），不再用 htmlData 内嵌的快照 */
  htmlData?: Ref<any>
}

export function useD7FormData(options: UseD7FormDataOptions) {
  return useLinkedFormData<ChecklistResponse>({
    wpId: options.wpId, projectId: options.projectId, prefixes: ['D7-', 'D7A-'], label: 'D7',
    componentType: 'd7-contract-liabilities',
  })
}

export default useD7FormData
