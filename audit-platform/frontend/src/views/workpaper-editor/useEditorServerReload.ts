/**
 * useEditorServerReload — 服务端底稿文件被整份替换后（增强导入 / 版本回滚）刷新 Univer 编辑器。
 *
 * 原先两处只发 `workpaper-refresh` 事件，全仓没有订阅方：导入后页面仍是旧内容，
 * 回滚后还提示「底稿数据已刷新」，之后一保存就把服务端的新内容盖回旧的。
 * 刷新方式 = 递增 UniverEditorCore 的 `:key`：卸载即 dispose，重新挂载即按服务端新文件建工作簿。
 */
import { ref, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { eventBus, type WorkpaperSavedPayload } from '@/utils/eventBus'
import { getWorkpaper, type WorkpaperDetail } from '@/services/workpaperApi'

export interface UseEditorServerReloadOptions {
  projectId: Ref<string>
  wpId: Ref<string>
  wpDetail: Ref<WorkpaperDetail | null>
  dirty: Ref<boolean>
  importDialogVisible: Ref<boolean>
  /** 重载前所在的 sheet 名（重挂后回到这里，而不是链接里的初始页签） */
  currentSheet?: () => string | null | undefined
}

export function useEditorServerReload(opts: UseEditorServerReloadOptions) {
  const univerReloadEpoch = ref(0)
  /** 给重挂的 UniverEditorCore 的 initial-sheet；未重载过为 undefined（用链接里的） */
  const reloadSheet = ref<string | undefined>()

  async function reloadFromServer(): Promise<void> {
    opts.dirty.value = false
    reloadSheet.value = opts.currentSheet?.() || reloadSheet.value
    try {
      const d = await getWorkpaper(opts.projectId.value, opts.wpId.value)
      if (d) opts.wpDetail.value = d
    } catch { /* 详情取不到不挡工作簿重载 */ }
    univerReloadEpoch.value += 1
    eventBus.emit('workpaper:saved', {
      projectId: opts.projectId.value,
      wpId: opts.wpId.value,
    } as WorkpaperSavedPayload)
  }

  /** WpImportDialog @imported：文件按其中的底稿身份落库，可能不是当前打开的这张 */
  async function onServerImported(result?: { wp_id?: string }): Promise<void> {
    opts.importDialogVisible.value = false
    if (result?.wp_id && result.wp_id !== opts.wpId.value) {
      ElMessage.success('导入完成：文件对应另一张底稿，当前页面内容未变')
      return
    }
    if (opts.dirty.value) {
      try {
        await ElMessageBox.confirm(
          '导入已写入服务端。重新加载会放弃本页未保存的修改；不重新加载的话，之后保存会覆盖刚导入的内容。',
          '重新加载底稿',
          { confirmButtonText: '重新加载', cancelButtonText: '暂不', type: 'warning' },
        )
      } catch {
        return
      }
    }
    await reloadFromServer()
    ElMessage.success('导入完成，已按新文件重新加载')
  }

  /** GtWpVersionTrail @rollback-completed：回滚前已确认「覆盖当前底稿数据」，直接重载 */
  async function onServerRolledBack(): Promise<void> {
    await reloadFromServer()
    ElMessage.success('底稿数据已刷新')
  }

  return { univerReloadEpoch, reloadSheet, onServerImported, onServerRolledBack }
}
