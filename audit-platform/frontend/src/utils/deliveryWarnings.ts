/**
 * 交付件导出提醒弹窗：后端返回的中文提醒，转义后逐条列出；不阻断导出。
 *
 * 交付中心「生成附注 / 生成报表」与附注编辑页「导出 Word」共用一份
 * （spec note-word-export-entry-unification R3：编辑页导出与交付中心给出同一份提醒文字）。
 */
import { ElMessageBox } from 'element-plus'

const escapeHtml = (s: string) =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

export function showDeliveryWarnings(warnings: string[] | undefined, title: string): void {
  if (!warnings?.length) return
  ElMessageBox.alert(
    warnings.map(w => `• ${escapeHtml(w)}`).join('<br/>'),
    title,
    { confirmButtonText: '我知道了', type: 'warning', dangerouslyUseHTMLString: true },
  ).catch(() => {})
}
