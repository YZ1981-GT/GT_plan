/**
 * 底稿列表「仅看逾期」（spec page-load-recovery-overdue-new-window R3.2 / R3.3），以及列表筛选开关与地址栏 `filter` 的同步。
 *
 * 项目看板「逾期底稿」卡片跳 `?view=list&filter=overdue`。逾期底稿取自看板同一个逾期接口（后端已排除已裁剪底稿），
 * 列表按 wp_index_id 筛；接口没取到时不筛并给出原因，免得列表空着让人以为没有逾期。
 * `filter` 只有一个值：仅看待重算（stale）与仅看逾期（overdue）互斥。
 */
import { ref, watch, type ComputedRef, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import { getOverdueWorkpapers } from '@/services/commonApi'

export const OVERDUE_FILTER = 'overdue'

/**
 * 开关 → 地址栏 `?filter=<value>`（地址 → 开关由各自的读取方负责）。开关与地址一致时什么都不改，与「地址 → 开关」互为幂等。
 * 纯前端筛选无需重拉；同步地址只为分享 / 刷新保留。
 */
export function syncFilterQuery(
  flag: Ref<boolean>, value: string, route: RouteLocationNormalizedLoaded, router: Pick<Router, 'replace'>,
): void {
  watch(flag, (on) => {
    const q = { ...route.query }
    if (on) {
      if (q.filter === value) return
      q.filter = value
    } else {
      if (q.filter !== value) return
      delete q.filter
    }
    router.replace({ query: q })
  }, { flush: 'post' })
}

export function useOverdueWorkpaperFilter(
  projectId: ComputedRef<string>, route: RouteLocationNormalizedLoaded, router: Pick<Router, 'replace'>,
) {
  const filterOverdue = ref(route.query.filter === OVERDUE_FILTER)
  const overdueIndexIds = ref<Set<string> | null>(null)
  const overdueLoadError = ref('')
  let seq = 0

  async function load() {
    const mine = ++seq
    overdueIndexIds.value = null
    overdueLoadError.value = ''
    try {
      const rows = await getOverdueWorkpapers(projectId.value)
      if (mine !== seq) return
      overdueIndexIds.value = new Set(rows.map((r: { wp_index_id?: string }) => String(r.wp_index_id || '')).filter(Boolean))
    } catch {
      if (mine === seq) overdueLoadError.value = '逾期清单读取失败'
    }
  }

  // 地址 → 开关（浏览器前进后退、站内跳到 ?filter=overdue）
  watch(() => route.query.filter, (f) => { filterOverdue.value = f === OVERDUE_FILTER })
  watch([filterOverdue, projectId], ([on]) => {
    if (on) void load()
    else { seq++; overdueIndexIds.value = null; overdueLoadError.value = '' }
  }, { immediate: true })
  syncFilterQuery(filterOverdue, OVERDUE_FILTER, route, router)

  return { filterOverdue, overdueIndexIds, overdueLoadError }
}
