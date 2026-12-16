/**
 * D4 sheetName → 子组件路由键（原宿主 GtD4OperatingRevenue 内联的 currentSheet 判定，原样抽出供后端对拍）
 *
 * 判定顺序：跳过页 → 访谈记录模板 → 末尾编码（D4 / D4A / D4-n / D4-22A / D0-5）→ 附注（上市 / 国企或国有）→ 原名透传。
 */
import { isSkipWorkpaperSheet } from './workpaperSkipSheets'

export function resolveD4SheetCode(name: string): string {
  if (isSkipWorkpaperSheet(name)) return 'skip'
  if (name.includes('访谈记录与核对')) return 'D4-31T'
  // 提取末尾的D4编码（D4/D4A/D4-1/D4-22A等格式）
  const match = name.match(/D4(?:-\d+)?[A-Z]?$|D4$|D0-5$/)
  if (match) return match[0]
  // 附注特殊匹配
  if (name.includes('上市')) return '附注上市'
  if (name.includes('国企') || name.includes('国有')) return '附注国企'
  return name
}
export default resolveD4SheetCode
