/**
 * useTrialRouteFocus.ts — 单体试算表深链：`?account_code=`（同义 `?highlight_row=`）定位科目行
 * （spec consol-five-feature-closure R5.3：合并页「打开单体试算」跳过来要能定位；原先这两个参数没人读）。
 *
 * 行加载完后找 `standard_account_code` 等于该编码的行：`setCurrentRow` + 滚动居中 + 闪烁标出；
 * 找不到提示「试算表中没有科目 {code}」。同一路由（fullPath）只执行一次，之后重新取数不再跳回。
 */
import { nextTick, watch } from 'vue'
import type { RouteLocationNormalizedLoaded } from 'vue-router'
import { ElMessage } from 'element-plus'

type ReadRef<T> = { readonly value: T }
interface FocusTable {
  setCurrentRow?: (row?: unknown) => void
  $el?: Element | null
}

export const accountNotFoundNotice = (code: string) => `试算表中没有科目 ${code}`

function first(v: unknown): string {
  const x = Array.isArray(v) ? v[0] : v
  return x === undefined || x === null ? '' : String(x).trim()
}

export function routeAccountCode(route: Pick<RouteLocationNormalizedLoaded, 'query'>): string {
  return first(route.query.account_code) || first(route.query.highlight_row)
}

export function useTrialRouteFocus(
  route: RouteLocationNormalizedLoaded,
  target: { rows: ReadRef<readonly any[]>; tableRef: ReadRef<FocusTable | null>; loading: ReadRef<boolean> },
  notify: { warning: (message: string) => void } = ElMessage,
): void {
  const done = new Set<string>()

  async function focus(): Promise<void> {
    const code = routeAccountCode(route)
    if (!code || target.loading.value || done.has(route.fullPath)) return
    const rows = target.rows.value
    if (!rows.length) return
    done.add(route.fullPath)
    const index = rows.findIndex((r) => String(r?.standard_account_code ?? '') === code)
    if (index < 0) {
      notify.warning(accountNotFoundNotice(code))
      return
    }
    await nextTick()
    const table = target.tableRef.value
    table?.setCurrentRow?.(rows[index])
    const tr = table?.$el?.querySelectorAll?.('.el-table__body-wrapper tbody tr.el-table__row')?.[index] as HTMLElement | undefined
    tr?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
    tr?.classList?.add('gt-highlight-row')
    if (tr) setTimeout(() => tr.classList.remove('gt-highlight-row'), 3000)
  }

  watch(
    () => [target.loading.value, target.rows.value.length, route.fullPath] as const,
    () => { void focus() },
    { immediate: true },
  )
}
