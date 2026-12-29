/**
 * 「查看公式来源」弹窗（CellFormulaDetail）里点上游 / 下游条目的跳转。
 *
 * 条目 uri 形如 `WP:{底稿编码}:{sheet}:{标签}` / `NOTE:…` / `REPORT:…` / `TB:…`。
 * 原先报表页与附注页各写一份：底稿跳转只传 `{ id }`（编辑器路由要 projectId + wpId，push 直接报错），
 * 附注 / 报表用了不存在的路由名 DisclosureEditor / ReportView（实际是 DisclosureNotes / Reports）。
 * 返回 null = 已跳转；否则返回中文原因由调用方提示。
 */
import type { Router } from 'vue-router'
import { openWorkpaperCell } from '@/services/openWorkpaperCell'

export async function navigateCellDetailUri(
  router: Pick<Router, 'push'>, projectId: string, uri: string,
): Promise<string | null> {
  const parts = String(uri || '').split(':')
  const mod = parts[0]?.toUpperCase()
  if (mod === 'WP' && parts[1]) {
    return openWorkpaperCell(router, { projectId, wpCode: parts[1], sheet: parts[2] || null })
  }
  if (mod === 'NOTE') {
    await router.push({ name: 'DisclosureNotes', params: { projectId } })
    return null
  }
  if (mod === 'REPORT') {
    await router.push({ name: 'Reports', params: { projectId } })
    return null
  }
  if (mod === 'TB') {
    await router.push({ path: `/projects/${projectId}/trial-balance` })
    return null
  }
  return `暂不支持跳转到「${uri}」`
}
