/**
 * 子编码底稿打开时转到科目主底稿（spec trim-refresh-sampling-defect-closure R3）。
 *
 * 子编码底稿（D2-6 = 「D2-6至D2-13」整册）与科目主底稿（D2）用同一个科目组件：页面打开子底稿也渲染整个
 * 科目组件，但读写用子底稿自己的 id，一键刷新、一键抽凭只写主底稿 ⇒ 两份数据分叉。进入编辑器前查一次
 * `GET /api/workpapers/{id}/account-host`：能转就 replace 到主底稿并定位页签；子底稿存过主底稿没有 / 不同的
 * 数据时不转，照常打开并提示（数据由用户决定怎么合并）。接口失败按原底稿打开。
 */
import type { RouteLocationNormalized, RouteLocationRaw } from 'vue-router'
import http from '@/utils/http'

export interface AccountHostDivergence { item_id: string; state: string; label: string }
export interface AccountHostInfo {
  wp_id: string
  wp_code: string
  host_wp_id: string | null
  host_wp_code: string | null
  sheet: string | null
  blocked: boolean
  divergent: AccountHostDivergence[]
  message: string
}

/** `?sub=1`：用户明确要看子底稿本身（提示里的入口），不再转 */
export const STAY_ON_SUB_QUERY = 'sub'

export function hostRedirectTarget(to: RouteLocationNormalized, info: AccountHostInfo | null): RouteLocationRaw | null {
  if (!info?.host_wp_id || info.blocked || info.host_wp_id === String(to.params.wpId || '')) return null
  const query: Record<string, any> = { ...to.query }
  if (!query.sheet && info.sheet) query.sheet = info.sheet
  return { name: 'WorkpaperEditor', params: { ...to.params, wpId: info.host_wp_id }, query, replace: true }
}

function notify(type: 'info' | 'warning', title: string, message: string) {
  import('element-plus').then(({ ElNotification }) => {
    ElNotification({ type, title, message, duration: type === 'warning' ? 0 : 4500 })
  }).catch(() => undefined)
}

export function divergenceText(info: AccountHostInfo): string {
  const shown = info.divergent.slice(0, 5).map((d) => `${d.item_id}（${d.label}）`).join('、')
  const more = info.divergent.length > 5 ? ` 等 ${info.divergent.length} 项` : ''
  return `${info.message}。涉及：${shown}${more}`
}

export async function accountHostRedirect(to: RouteLocationNormalized): Promise<RouteLocationRaw | true> {
  const wpId = String(to.params.wpId || '')
  if (!wpId || to.query[STAY_ON_SUB_QUERY] === '1') return true
  let info: AccountHostInfo | null = null
  try {
    const res: any = await http.get(`/api/workpapers/${wpId}/account-host`)
    info = (res?.data ?? null) as AccountHostInfo | null
  } catch {
    return true
  }
  const target = hostRedirectTarget(to, info)
  if (target) {
    notify('info', `已打开科目主底稿 ${info!.host_wp_code}`, `${info!.wp_code} 与 ${info!.host_wp_code} 是同一套页签与数据，在主底稿里编辑。`)
    return target
  }
  if (info?.blocked) notify('warning', `${info.wp_code} 有未合并的数据`, divergenceText(info))
  return true
}

/** 全局守卫：进入底稿编辑器且换了底稿时才查（同一底稿内切页签、改查询参数不查） */
export function accountHostGuard(to: RouteLocationNormalized, from: RouteLocationNormalized) {
  if (to.name !== 'WorkpaperEditor' || to.params.wpId === from.params.wpId) return true
  return accountHostRedirect(to)
}
