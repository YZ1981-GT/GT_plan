/**
 * B60 整册初始页签：打开 B60-1 等整册子底稿时，路由守卫转到 B60 并带 `?tab=<子底稿编码>`
 * （spec trim-review-retro-improvements R1）。请求的页签可见才选中，不可见（适用性为否、子底稿未生成）
 * 停在默认页签。
 */
export function pickB60Tab(requested: unknown, visibleIds: readonly string[]): string | null {
  const code = typeof requested === 'string' ? requested.trim() : ''
  return code && visibleIds.includes(code) ? code : null
}
