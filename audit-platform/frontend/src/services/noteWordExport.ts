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

/** 后端 `note_export_mode.WARNINGS_HEADER`（axios 把响应头名转成小写） */
export const NOTE_EXPORT_WARNINGS_HEADER = 'x-note-export-warnings'

export interface NoteExportWarnings {
  items: string[]
  /** 因响应头长度上限被截掉的条数 */
  omitted: number
}

/**
 * 读下载响应带回的导出提醒：base64url(UTF-8 JSON `{items, omitted}`)，与后端 `encode_export_warnings` 同口径。
 * 头缺失或解析失败返回空结果，不影响下载。
 */
export function readExportWarnings(response: { headers?: unknown } | null | undefined): NoteExportWarnings {
  const empty: NoteExportWarnings = { items: [], omitted: 0 }
  const headers = response?.headers as any
  const raw = typeof headers?.get === 'function' ? headers.get(NOTE_EXPORT_WARNINGS_HEADER) : headers?.[NOTE_EXPORT_WARNINGS_HEADER]
  if (typeof raw !== 'string' || !raw) return empty
  try {
    const b64 = raw.replace(/-/g, '+').replace(/_/g, '/')
    const binary = atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4))
    const data = JSON.parse(new TextDecoder().decode(Uint8Array.from(binary, c => c.charCodeAt(0))))
    const items = Array.isArray(data?.items) ? data.items.filter((x: unknown): x is string => typeof x === 'string') : []
    const omitted = Number.isInteger(data?.omitted) && data.omitted > 0 ? data.omitted : 0
    return { items, omitted }
  } catch {
    return empty
  }
}

/** 编辑页导出后列出的提醒：被截掉的部分单独成一条，指向交付中心看完整清单。 */
export function exportWarningLines(warnings: NoteExportWarnings): string[] {
  if (warnings.omitted <= 0) return warnings.items
  return [...warnings.items, `另有 ${warnings.omitted} 条提醒，完整清单请在交付中心生成附注后查看`]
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
