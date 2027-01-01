/** 一键抽凭弹窗的文案与判定（spec voucher-sampling-batch-hardening R12）。纯函数，便于单测。 */

export interface UndoTable {
  status?: string
  reason?: string
  kept?: unknown[]
}

export function undoReceipt(tables: UndoTable[]): string {
  const undone = tables.filter((row) => row.status === 'undone')
  const partial = tables.filter((row) => row.status === 'partial')
  const skipped = tables.filter((row) => row.status === 'skipped')
  const kept = [...undone, ...partial].reduce((n, row) => n + (row.kept?.length ?? 0), 0)
  const parts = [
    undone.length ? `全部撤销 ${undone.length} 张` : '',
    partial.length ? `部分撤销 ${partial.length} 张` : '',
    skipped.length ? `跳过 ${skipped.length} 张` : '',
  ].filter(Boolean)
  let text = parts.join('，') || '没有可撤销的表'
  if (kept) text += `，保留已核对 ${kept} 行`
  const reasons = skipped.map((row) => row.reason || '').filter(Boolean)
  if (reasons.length) text += '：' + reasons.join('；')
  return text
}

/** 只有写入任务（含失败、已取消）能撤销；预检不写库，不给撤销。 */
export function canUndoWriteJob(operation?: string, status?: string): boolean {
  return operation === 'voucher_sampling_batch' && (status === 'succeeded' || status === 'failed' || status === 'cancelled')
}

export function remainingText(startedAt: string | null | undefined, current: number, total: number, now = Date.now()): string {
  if (!startedAt || current <= 0 || current >= total) return ''
  const elapsed = now - Date.parse(startedAt)
  if (!Number.isFinite(elapsed) || elapsed < 1000) return ''
  const minutes = Math.max(1, Math.round((elapsed / current) * (total - current) / 60000))
  return `大约还需 ${minutes} 分钟`
}

export function lineNotices(row: { lock_note?: string; same_wp_duplicates?: number }): string[] {
  const notes: string[] = []
  if (row.lock_note) notes.push(row.lock_note)
  if (row.same_wp_duplicates) notes.push(`与本底稿其他抽凭表重复 ${row.same_wp_duplicates} 笔`)
  return notes
}

export const UNIFORM_MODE_NOTE = '统一笔数仍套用各表的截止窗口、结转排除、借贷方向和科目范围，只是每表固定抽这么多笔。'

export function cycleOf(wpCode: string): string {
  const head = /^([A-Za-z])/.exec(wpCode || '')
  return head ? head[1].toUpperCase() : ''
}
