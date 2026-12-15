import { ElMessageBox } from 'element-plus'
import http from '@/utils/http'
import { buildNoteConsistencyMessage, escapeHtml } from '@/components/deliverable/noteConsistencyMessage'
import type { NoteConsistency } from '@/services/deliverableApi'

interface ExportConfirmation extends NoteConsistency {
  error_code: string
  message: string
  confirmation_token: string
}

async function readConfirmation(error: any): Promise<ExportConfirmation | null> {
  if (error?.response?.status !== 409) return null
  let data = error.response.data
  if (data instanceof Blob) {
    try {
      const text = typeof data.text === 'function' ? await data.text() : await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = () => reject(reader.error)
        reader.readAsText(data)
      })
      data = JSON.parse(text)
    } catch {
      return null
    }
  }
  const detail = data?.detail ?? data?.message
  if (!['D1_NOTE_EXPORT_CONFIRMATION_REQUIRED', 'D1_NOTE_EXPORT_CONFIRMATION_STALE'].includes(detail?.error_code)) return null
  return typeof detail.confirmation_token === 'string' && detail.confirmation_token ? detail : null
}

/** 409 只确认服务端捕获的已存版本，取消或切换上下文立即结束下载流程。 */
export async function requestNoteWord(
  url: string,
  body: Record<string, unknown>,
  isCurrent: () => boolean,
) {
  let confirmationToken: string | undefined
  while (isCurrent()) {
    try {
      const response = await http.post(url, {
        ...body,
        ...(confirmationToken ? { confirmation_token: confirmationToken } : {}),
      }, { responseType: 'blob', _silent: true } as any)
      return isCurrent() ? response : null
    } catch (error: any) {
      const confirmation = await readConfirmation(error)
      if (!confirmation) throw error
      if (!isCurrent()) return null
      const changed = confirmation.error_code === 'D1_NOTE_EXPORT_CONFIRMATION_STALE'
      const message = `<p>${escapeHtml(confirmation.message)}</p>` + buildNoteConsistencyMessage(confirmation)
      try {
        await ElMessageBox.confirm(message, changed ? '附注数据已变化，请重新确认' : 'D1 应收票据导出核对', {
          confirmButtonText: '仍要导出', cancelButtonText: '取消', type: 'warning',
          dangerouslyUseHTMLString: true,
        })
      } catch {
        return null
      }
      confirmationToken = confirmation.confirmation_token
    }
  }
  return null
}
