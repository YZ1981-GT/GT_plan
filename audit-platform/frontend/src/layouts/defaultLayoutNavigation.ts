/**
 * DefaultLayout 目录导航的纯逻辑（项目切换 / 附注章节点击）。
 * 组件与属性测试共用这一份实现：原先测试里各抄了一份，抄的项目切换还停在「回退当前项目年度」的旧口径。
 */
import { yearQuery } from '@/utils/resolveAuditYear'

const TAB_ROUTES: Readonly<Record<string, string>> = {
  reports: 'financial-reports',
  notes: 'disclosure-notes',
  workpapers: 'workpapers',
  trial_balance: 'trial-balance',
}

/** 目录页签 → 项目下子路由。只认自有键：原先 `map[tab]` 对 `valueOf` 之类返回 Object.prototype 上的函数 */
export function tabToRoute(tab: string): string {
  return Object.prototype.hasOwnProperty.call(TAB_ROUTES, tab) ? TAB_ROUTES[tab] : 'disclosure-notes'
}

/** 切到另一个项目的目标路由；同项目返回 null。年度只认目录项自带的，没有就不带（不回退当前项目的年度） */
export function projectSwitchTarget(
  item: { project_id: string; year?: number },
  currentProjectId: unknown,
  activeTab: string,
): { path: string; query: { year?: string } } | null {
  if (item.project_id === currentProjectId) return null
  return { path: `/projects/${item.project_id}/${tabToRoute(activeTab)}`, query: yearQuery(item.year) }
}

export type NoteNavigationAction<Q extends object> =
  | { type: 'eventBus'; payload: { noteSection: string } }
  | { type: 'routerPush'; path: string; query: Q & { section: string } }

/** 附注章节点击：已在附注页走事件总线，否则跳到附注页并带 section（保留当前 query） */
export function noteNavigationAction<Q extends object>(
  code: string,
  route: { name?: unknown; params: { projectId?: unknown }; query: Q },
): NoteNavigationAction<Q> {
  if (route.name === 'DisclosureNotes') return { type: 'eventBus', payload: { noteSection: code } }
  return {
    type: 'routerPush',
    path: `/projects/${String(route.params.projectId ?? '')}/disclosure-notes`,
    query: { ...route.query, section: code },
  }
}
