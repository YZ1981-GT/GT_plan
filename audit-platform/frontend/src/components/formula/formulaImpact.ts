/** 公式修改前的影响范围说明（纯函数）。 */
export function formatImpactPreview(data: any): string {
  if (!data || !Array.isArray(data.downstream) || !Number.isInteger(data.downstream_total)) {
    return '影响范围：依赖查询未返回完整结果，请人工核对'
  }
  const total = data.downstream_total
  const labels = data.downstream.slice(0, 5).map((r: any) => r?.label).filter(Boolean).join('、')
  const missing = Array.isArray(data.unavailable_domains) && data.unavailable_domains.length
    ? `；未纳入：${data.unavailable_domains.map((r: any) => r?.label).filter(Boolean).join('、')}`
    : ''
  return total
    ? `影响范围：识别到直接引用 ${total} 项${labels ? `（${labels}${total > 5 ? '等' : ''}）` : ''}${missing}`
    : `影响范围：未识别到下游引用${missing}`
}
