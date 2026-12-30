/**
 * 在新窗口打开底稿编辑页（spec page-load-recovery-overdue-new-window R2）。
 *
 * 不带 noopener：登录令牌在 sessionStorage，只有 window.open 打开的窗口会复制它（同 ChatNoteSaveDialog / queryResultLinks）。
 * 新窗口的窗口编号由 clientInstance 认领时换新号，各窗口编辑锁互相独立；同一张底稿在第二个窗口只读。
 */
import type { Router } from 'vue-router'
import { ElMessage } from 'element-plus'

export const POPUP_BLOCKED_MESSAGE = '浏览器拦截了新窗口，请允许本站弹出窗口'

export function workpaperEditorHref(
  router: Pick<Router, 'resolve'>, projectId: string, wpId: string, query: Record<string, string> = {},
): string {
  return router.resolve({ name: 'WorkpaperEditor', params: { projectId, wpId }, query }).href
}

/** 返回 false = 被浏览器拦截 */
export function openWorkpaperWindow(
  router: Pick<Router, 'resolve'>, projectId: string, wpId: string, query: Record<string, string> = {},
): boolean {
  const win = window.open(workpaperEditorHref(router, projectId, wpId, query), '_blank')
  if (!win) {
    ElMessage.warning(POPUP_BLOCKED_MESSAGE)
    return false
  }
  return true
}

/** Ctrl（Mac 为 ⌘）+ 点击 = 在新窗口打开 */
export function isNewWindowClick(ev: unknown): boolean {
  const e = ev as { ctrlKey?: boolean; metaKey?: boolean } | null | undefined
  return !!(e && (e.ctrlKey || e.metaKey))
}
