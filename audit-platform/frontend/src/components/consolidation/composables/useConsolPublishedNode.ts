/**
 * 合并报表「正式结果」的节点与过期状态（spec consol-five-feature-closure R1 / R2）。
 *
 * - 根节点与中间层汇总节点（有下级的合并户 / 汇总户）都能看正式结果；差额户、数据节点只有预览。
 * - 正式结果过期时仍可查看，但导出、签字都要先「更新合并结果」。
 * - 附注 Word 可按当前汇总节点导出（中间层合并户读该节点附注）；合并工作底稿只针对根节点。
 */
import { computed, ref, type ComputedRef, type Ref } from 'vue'
import type { ConsolTreeNode } from '@/services/consolidationApi'
import type { ConsolReportStale } from '@/components/consolidation/composables/useConsolContentLoaders'
import { useNoteExport } from '@/views/composables/useNoteExport'

export const STALE_EXPORT_BLOCKED = '正式结果已过期，更新合并结果后才能导出'

export function isPublishableReportNode(node: ConsolTreeNode | null | undefined, rootKey: string | undefined): boolean {
  if (!node) return false
  if (rootKey && node.node_key === rootKey) return true
  return node.kind === 'aggregate' && Array.isArray(node.children) && node.children.length > 0
}

export function useConsolPublishedNode(options: {
  projectId: Ref<string> | ComputedRef<string>
  year: ComputedRef<number> | Ref<number>
  currentNode: ComputedRef<ConsolTreeNode | null | undefined>
  rootKey: () => string | undefined
  isPublished: ComputedRef<boolean>
}) {
  const stale = ref<ConsolReportStale | null>(null)
  const isRootRun = ref(true)
  const publishable = computed(() => isPublishableReportNode(options.currentNode.value, options.rootKey()))
  const nodeKeyForNote = computed(() => {
    const key = options.currentNode.value?.node_key
    return key && key !== options.rootKey() ? key : null
  })
  const { exportLoading: noteExporting, onExportWord } = useNoteExport({
    projectId: options.projectId, year: options.year, nodeKey: nodeKeyForNote,
  })
  /** 不能导出的原因；空串 = 可以导出 */
  const exportBlockedReason = computed(() => {
    if (!options.isPublished.value) return '实时预览不能正式导出，请切换到“正式结果”并完成更新合并结果'
    if (stale.value) return STALE_EXPORT_BLOCKED
    return ''
  })
  return { stale, isRootRun, publishable, exportBlockedReason, noteExporting, exportNoteWord: onExportWord }
}
