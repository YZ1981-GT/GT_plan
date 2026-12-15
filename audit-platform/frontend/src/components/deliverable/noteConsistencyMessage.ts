/**
 * 附注导出前一致性闸门：确认框正文（纯函数，供 DeliverableCenter 使用）
 *
 * Spec: deliverable-writeback-and-online-edit-integrity US-4（design §4.4）
 *
 * 🔴 确认框开了 `dangerouslyUseHTMLString`，章节标题、底稿编码来自库里的数据 ——
 *    原实现把它们原样拼进 HTML，字段里只要出现 `<` 就会被当成标签解析。这里统一转义后再拼。
 */
import type { D1NoteConsistencyFinding, NoteConsistency, NoteConsistencyItem } from '@/services/deliverableApi'

/** HTML 转义（元素内容与属性值两种位置都安全） */
export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function itemLine(item: NoteConsistencyItem): string {
  const name = escapeHtml(item.section_title || item.note_section || '')
  const codes = item.wp_codes?.length ? `（底稿 ${escapeHtml(item.wp_codes.join('、'))}）` : ''
  return `<p style="margin:2px 0;">• ${name}${codes}</p>`
}

/** 后端给的是精确到分的十进制字符串：按字符加千分位，不转浮点，零照常显示。 */
export function groupAmount(value: string | null | undefined, missing: string): string {
  if (value == null) return missing
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(value.trim())
  if (!match) return value
  return `${match[1]}${match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${match[3] ?? ''}`
}

function d1FindingLine(item: D1NoteConsistencyFinding): string {
  const title = `${escapeHtml(item.period)} · ${escapeHtml(item.metric)}`
  if (item.status === 'unknown') {
    return `<p style="margin:2px 0;color:#e6a23c;">• ${title}：${escapeHtml(item.reason || '缺少核对依据')}</p>`
  }
  const left = escapeHtml(item.main_table || '主表')
  const right = escapeHtml(item.category_table || '分类表')
  const main = escapeHtml(groupAmount(item.main_amount, '缺失'))
  const category = escapeHtml(groupAmount(item.category_amount, '缺失'))
  const diff = escapeHtml(groupAmount(item.difference, '无法计算'))
  const reason = item.status === 'difference' && item.reason ? `；${escapeHtml(item.reason)}` : ''
  return `<p style="margin:2px 0;color:#e74c3c;">• ${title}：${left} ${main} 元，${right} ${category} 元，${left}减${right} ${diff} 元${reason}</p>`
}

/** 一致性闸门确认框正文（HTML）：从未同步 / 已过期 / D1 表间差异 */
export function buildNoteConsistencyMessage(consistency: NoteConsistency | null | undefined): string {
  const neverSynced = consistency?.never_synced ?? []
  const stale = consistency?.stale ?? []
  const d1Findings = consistency?.d1_findings ?? []
  const parts: string[] = [
    '<p style="margin-bottom:8px;font-weight:600;">⚠️ 以下附注章节存在未解决的不一致，建议先处理后再导出：</p>',
  ]
  if (d1Findings.length) {
    parts.push(`<p style="color:#e74c3c;margin:6px 0 2px;font-weight:600;">D1 应收票据附注勾稽（${d1Findings.length} 项）：</p>`)
    parts.push(d1Findings.map(d1FindingLine).join(''))
  }
  if (neverSynced.length) {
    parts.push(`<p style="color:#e74c3c;margin:6px 0 2px;font-weight:600;">从未从底稿同步（${neverSynced.length} 章）：</p>`)
    parts.push(neverSynced.map(itemLine).join(''))
  }
  if (stale.length) {
    parts.push(`<p style="color:#e6a23c;margin:6px 0 2px;font-weight:600;">底稿已更新、附注陈旧（${stale.length} 章）：</p>`)
    parts.push(stale.map(itemLine).join(''))
  }
  parts.push('<p style="margin-top:10px;color:#666;font-size:var(--gt-display-font-size);">导出将使用当前已保存的附注内容。请先核实差异与缺失依据；如确认无误，可选「仍要导出」。</p>')
  return parts.join('')
}

/**
 * 一键全套命中附注一致性闸门：后端 409 + `{code: 'notes_inconsistent', never_synced, stale}`
 * （HTTPException 的 detail 由全局处理器放在 `message`，http 拦截器回填到 `detail`；两处都读）。
 * 是这种响应就返回待确认清单，否则返回 null（其余错误照常提示）。
 */
export function notesInconsistencyFromError(err: unknown): NoteConsistency | null {
  const res = (err as { response?: { status?: number; data?: { detail?: unknown; message?: unknown } } } | null)
    ?.response
  if (res?.status !== 409) return null
  const raw = res.data?.detail ?? res.data?.message
  if (!raw || typeof raw !== 'object') return null
  const d = raw as { code?: unknown; never_synced?: unknown; stale?: unknown }
  if (d.code !== 'notes_inconsistent') return null
  return {
    confirmed: false,
    never_synced: Array.isArray(d.never_synced) ? (d.never_synced as NoteConsistencyItem[]) : [],
    stale: Array.isArray(d.stale) ? (d.stale as NoteConsistencyItem[]) : [],
  }
}
