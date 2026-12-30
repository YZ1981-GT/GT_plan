/**
 * 路由页面文件加载失败的自动恢复（spec page-load-recovery-overdue-new-window R1）。
 *
 * 路由页面是动态导入的模块：下载失败时 vue-router 进 `onError`，页面停在原地。
 * Chromium 会记住失败的模块请求，同一页面里再导入同一地址仍失败 ⇒ 只能整页加载目标地址（换一张新的模块表）。
 * 同一目标 60 秒内只自动一次，防止循环刷新；自动过仍失败时给出没下载成功的文件名与可能原因。
 * 构建版预加载失败（`vite:preloadError` 不拦截时）同样让动态导入抛错，最终进这里。
 */
import type { Router } from 'vue-router'

const RETRY_KEY = 'gt:route-load-retry'
const RETRY_WINDOW_MS = 60_000
export const GENERIC_ROUTE_ERROR_MESSAGE = '页面加载失败，请刷新重试'

const MODULE_LOAD_PATTERNS = [
  /Failed to fetch dynamically imported module/i, // Chromium / Edge
  /error loading dynamically imported module/i, // Firefox
  /Importing a module script failed/i, // Safari
  /Unable to preload CSS/i, // Vite 构建版
  /Failed to load module script/i,
]

function errorText(err: unknown): string {
  if (err && typeof err === 'object' && 'message' in err) return String((err as { message: unknown }).message ?? '')
  return String(err ?? '')
}

export function isModuleLoadError(err: unknown): boolean {
  const text = errorText(err)
  return MODULE_LOAD_PATTERNS.some((re) => re.test(text))
}

/** 报错里第一个地址的文件名（去掉查询串）；取不到返回空串 */
export function failedModuleName(err: unknown): string {
  const url = /(https?:\/\/[^\s'"]+|\/[^\s'"]+\.(?:vue|ts|js|mjs|css)[^\s'"]*)/.exec(errorText(err))?.[1]
  if (!url) return ''
  const path = url.split(/[?#]/)[0]
  return path.slice(path.lastIndexOf('/') + 1)
}

export function moduleLoadFailureMessage(err: unknown): string {
  const name = failedModuleName(err)
  return `页面加载失败：页面文件${name ? ` ${name} ` : ''}没有下载成功（已自动重新加载一次）。`
    + '可能是网络中断、前端服务正在重启，或浏览器扩展 / 安全软件拦截了本站，请检查后刷新重试'
}

export interface RouteLoadRecoveryOptions {
  notify: (message: string) => void
  /** 整页打开目标地址；默认 `window.location.assign` */
  reload?: (href: string) => void
  storage?: Pick<Storage, 'getItem' | 'setItem'>
  now?: () => number
}

/** 返回 true = 已触发整页加载；false = 不自动（同一目标刚自动过，或会话存储不可用） */
export function tryAutoReload(
  href: string,
  storage: Pick<Storage, 'getItem' | 'setItem'>,
  now: number,
  reload: (href: string) => void,
): boolean {
  try {
    const last = JSON.parse(storage.getItem(RETRY_KEY) || 'null') as { href?: string; at?: number } | null
    if (last && last.href === href && typeof last.at === 'number' && now - last.at < RETRY_WINDOW_MS) return false
    storage.setItem(RETRY_KEY, JSON.stringify({ href, at: now }))
  } catch {
    return false // 记不下就不自动刷新，免得刷新后又失败、无限循环
  }
  reload(href)
  return true
}

/** 最近 30 秒内没拿到正常响应的页面文件（Chromium 的资源计时带 responseStatus；失败请求为 0） */
function recentFailedModules(): string[] {
  try {
    const since = performance.now() - 30_000
    return (performance.getEntriesByType('resource') as PerformanceResourceTiming[])
      .filter((e) => e.startTime >= since && /\/(src|\.vite|@fs|node_modules)\//.test(e.name))
      .filter((e) => {
        const status = (e as PerformanceResourceTiming & { responseStatus?: number }).responseStatus
        return typeof status === 'number' && status !== 200 && status !== 304
      })
      .map((e) => `${(e as PerformanceResourceTiming & { responseStatus?: number }).responseStatus} ${e.name}`)
      .slice(0, 20)
  } catch {
    return []
  }
}

/** 整页重新加载当前地址（单独导出，组件测试可替换） */
export function reloadPage(): void {
  window.location.reload()
}

export interface ComponentLoadRecoveryOptions {
  /** 当前页面地址（同一地址 60 秒内只自动一次，与路由恢复共用记录） */
  href: string
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null
  now?: number
  reload?: () => void
}

/**
 * 页面里异步加载的组件（底稿宿主、页签、弹窗）文件没下载成功时的恢复。
 *
 * 路由已经进入、错误发生在页面内部，`router.onError` 收不到，只有错误边界接得住。Chromium 记住失败的模块地址，
 * 错误边界原地「重试」只会用同一地址再失败一次（开发服务器热更新期间拉取失败后，点任何页签都报
 * 「Failed to fetch dynamically imported module …?t=…」）。⇒ 同一页面 60 秒内自动整页重载一次，再失败给出文件名与原因。
 */
export function recoverComponentLoadError(
  err: unknown,
  opts: ComponentLoadRecoveryOptions,
): { reloading: boolean; message: string } {
  reportToDevServer(err, opts.href, 'component-module-load')
  let storage = opts.storage
  if (storage === undefined) {
    try { storage = window.sessionStorage } catch { storage = null }
  }
  const reload = opts.reload ?? reloadPage
  if (storage && tryAutoReload(opts.href, storage, opts.now ?? Date.now(), () => reload())) {
    return { reloading: true, message: '页面文件已更新，正在重新加载…' }
  }
  return { reloading: false, message: moduleLoadFailureMessage(err) }
}

/** 开发环境把浏览器端的路由错误写到前端服务窗口（vite.config.ts 的 gt-client-route-error-log），排查时不用用户截图 */
function reportToDevServer(error: unknown, href: string, kind: string): void {
  try {
    import.meta.hot?.send('gt:route-error', {
      kind, href, message: errorText(error).slice(0, 500), failed: recentFailedModules(),
      ua: navigator.userAgent.slice(0, 160), at: new Date().toISOString(),
    })
  } catch {
    // 上报只为排查，失败不影响页面
  }
}

export function installRouteLoadRecovery(router: Router, opts: RouteLoadRecoveryOptions): void {
  const reload = opts.reload ?? ((href: string) => window.location.assign(href))
  const now = opts.now ?? Date.now
  router.onError((error, to) => {
    console.error('[路由错误]', error)
    reportToDevServer(error, to?.fullPath ?? '', isModuleLoadError(error) ? 'module-load' : 'other')
    if (!isModuleLoadError(error)) {
      // 带上原始报错（截断）：不同浏览器的失败原因不同，截图即可定位
      const detail = errorText(error).trim().slice(0, 120)
      opts.notify(detail ? `${GENERIC_ROUTE_ERROR_MESSAGE}（${detail}）` : GENERIC_ROUTE_ERROR_MESSAGE)
      return
    }
    const href = router.resolve(to.fullPath).href
    let storage: Pick<Storage, 'getItem' | 'setItem'> | null = opts.storage ?? null
    if (!storage) {
      try { storage = window.sessionStorage } catch { storage = null }
    }
    if (storage && tryAutoReload(href, storage, now(), reload)) return
    opts.notify(moduleLoadFailureMessage(error))
  })
}
