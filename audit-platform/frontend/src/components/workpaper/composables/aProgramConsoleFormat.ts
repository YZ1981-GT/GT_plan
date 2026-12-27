/**
 * aProgramConsoleFormat — GtAProgramConsole 的纯展示函数（标签色 / 状态文字 / 关联底稿解析）。
 * 从组件抽出以守住 large_component_guard 的行数上限；无状态、不依赖组件实例。
 */
type TagType = 'primary' | 'success' | 'warning' | 'danger' | 'info'

export function categoryTagType(category: string): TagType {
  switch (category) {
    case '常规★': return 'primary'
    case 'IPO 加项': return 'warning'
    case '备选程序':
    case '备选': return 'info'
    case '舞弊应对': return 'danger'
    default:
      if (category.includes('IPO') || category.includes('舞弊')) return 'warning'
      return 'info'
  }
}

export function statusTagType(status: string): TagType {
  switch (status) {
    case 'completed': return 'success'
    case 'in_progress': return 'warning'
    case 'not_applicable': return 'info'
    default: return 'primary'
  }
}

export function statusLabel(status: string): string {
  switch (status) {
    case 'completed': return '已完成'
    case 'in_progress': return '执行中'
    case 'not_applicable': return '已裁剪'
    default: return '待执行'
  }
}

export function historyItemType(action: string): TagType {
  if (action.includes('完成')) return 'success'
  if (action.includes('裁剪')) return 'info'
  if (action.includes('执行')) return 'warning'
  return 'primary'
}

/** 「关联底稿」单元格 → 底稿编码列表；支持中英文分隔符与区间写法（D1-13至D1-16 / D1-13~16），去重保序 */
export function parseLinkedWorkpapers(value: string): string[] {
  if (!value) return []
  const parts = value.split(/[/,;、，；\n]/).map(s => s.trim()).filter(Boolean)
  const out: string[] = []

  for (const token of parts) {
    const m = token.match(/^([A-Z]\d+)-(\d+)\s*(?:到|至|~|～|-)\s*(?:([A-Z]\d+)-)?(\d+)$/i)
    if (m) {
      const base1 = (m[1] || '').toUpperCase()
      const start = Number(m[2])
      const base2 = (m[3] || base1).toUpperCase()
      const end = Number(m[4])
      if (base1 === base2 && Number.isFinite(start) && Number.isFinite(end) && end >= start && end - start <= 50) {
        for (let i = start; i <= end; i += 1) out.push(`${base1}-${i}`)
        continue
      }
    }
    out.push(token)
  }
  return out.filter((v, i) => out.indexOf(v) === i)
}
