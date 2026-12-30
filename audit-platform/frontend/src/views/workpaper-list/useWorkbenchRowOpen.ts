/**
 * 底稿工作台 / 列表：点行打开底稿、行操作（WorkpaperWorkbenchView 伴生模块，行数门见 line-budget.spec.ts）。
 *
 * 普通点击在当前窗口打开；Ctrl（⌘）+ 点击或行操作「新窗口编辑」在新窗口打开（spec page-load-recovery-overdue-new-window R2）。
 * 子底稿行打开父底稿编辑器并带 `?sheet=子底稿编码` 定位页签。
 */
import type { Router } from 'vue-router'
import type { RowAction } from '@/components/common/GtRowActions.vue'
import type { WpChildEmits, WpListContext } from '@/composables/useWorkpaperListContext'
import { downloadWorkpaper } from '@/services/workpaperApi'
import { isNewWindowClick, openWorkpaperWindow } from '@/utils/openWorkpaperWindow'

interface RowLike { id?: string; wp_code?: string }

export const WP_ROW_ACTIONS: RowAction[] = [
  { key: 'edit', label: '编辑', priority: 1 },
  { key: 'edit-new-window', label: '新窗口编辑', priority: 2 },
  { key: 'download', label: '下载', priority: 3 },
  { key: 'assign', label: '委派', priority: 4 },
]

export function useWorkbenchRowOpen(opts: {
  router: Pick<Router, 'push' | 'resolve'>
  projectId: () => string
  year: () => number | null | undefined
  emit: WpChildEmits
  ctx: Pick<WpListContext, 'filterOverdue'>
}) {
  const { router, emit } = opts
  /** 新窗口带上审计年度（与当前窗口同一年度） */
  const yearQuery = (): Record<string, string> => (opts.year() ? { year: String(opts.year()) } : {})
  const openNew = (wpId: string, extra: Record<string, string> = {}) =>
    openWorkpaperWindow(router, opts.projectId(), wpId, { ...yearQuery(), ...extra })

  function onWorkbenchRowClick(row: RowLike, ev?: unknown) {
    if (!row.id) return
    if (isNewWindowClick(ev)) openNew(row.id)
    else emit('navigate', row.id)
  }

  function onChildRowClick(parentRow: RowLike, childRow: RowLike, ev?: unknown) {
    if (!parentRow.id) return
    const sheet = childRow.wp_code || ''
    if (isNewWindowClick(ev)) { openNew(parentRow.id, { sheet }); return }
    router.push({ name: 'WorkpaperEditor', params: { projectId: opts.projectId(), wpId: parentRow.id }, query: { sheet } })
  }

  function getWpRowActions(_row: unknown): RowAction[] {
    return WP_ROW_ACTIONS
  }

  function handleWpRowAction(key: string, row: RowLike) {
    if (!row.id) return
    if (key === 'edit') emit('navigate', row.id)
    else if (key === 'edit-new-window') openNew(row.id)
    else if (key === 'download') downloadWorkpaper(opts.projectId(), row.id)
    else if (key === 'assign') emit('mutate', { action: 'assign', data: { wp_id: row.id, wp_code: row.wp_code } })
  }

  function clearOverdueFilter() {
    if (opts.ctx.filterOverdue) opts.ctx.filterOverdue.value = false
  }

  return { onWorkbenchRowClick, onChildRowClick, getWpRowActions, handleWpRowAction, clearOverdueFilter }
}
