/**
 * useNoteExport — Word 导出 / 离线导入导出触发
 *
 * 从 DisclosureEditor.vue 抽取，保持原有语义不变。
 */
import { ref, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import * as P from '@/services/apiPaths'
import { handleApiError } from '@/utils/errorHandler'
import { showDeliveryWarnings } from '@/utils/deliveryWarnings'
import { exportWarningLines, readExportWarnings, requestNoteWord } from '@/services/noteWordExport'

export interface UseNoteExportOptions {
  projectId: ComputedRef<string> | Ref<string>
  year: ComputedRef<number> | Ref<number>
  /** 合并项目按企业树节点导出（中间层合并户，spec consol-five-feature-closure R2.4）；不传 = 根节点 / 单体 */
  nodeKey?: ComputedRef<string | null> | Ref<string | null>
}

export interface UseNoteExportReturn {
  exportLoading: Ref<boolean>
  onExportWord: () => Promise<void>
}

export function useNoteExport(options: UseNoteExportOptions): UseNoteExportReturn {
  const { projectId, year, nodeKey } = options

  const exportLoading = ref(false)

  async function onExportWord() {
    exportLoading.value = true
    const requestedProject = projectId.value
    const requestedYear = year.value
    const requestedNode = nodeKey?.value || null
    try {
      const resp = await requestNoteWord(
        P.disclosureNotes.exportWord(requestedProject, requestedYear),
        requestedNode ? { node_key: requestedNode } : {},
        () => projectId.value === requestedProject && year.value === requestedYear
          && (nodeKey?.value || null) === requestedNode,
      )
      if (!resp) return
      // 下载 blob
      const blob = new Blob([resp.data], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `附注_${year.value}.docx`
      a.click()
      URL.revokeObjectURL(url)
      ElMessage.success('附注 Word 导出成功')
      // 与交付中心同一份导出提醒（未导出的章节、报表有余额附注无表等），不阻断已完成的下载
      showDeliveryWarnings(exportWarningLines(readExportWarnings(resp)), '附注导出提醒（不影响本次导出）')
    } catch (e: any) {
      handleApiError(e, '导出附注 Word')
    } finally { exportLoading.value = false }
  }

  return {
    exportLoading,
    onExportWord,
  }
}
