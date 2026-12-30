import { describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import {
  GENERIC_ROUTE_ERROR_MESSAGE, failedModuleName, installRouteLoadRecovery, isModuleLoadError, recoverComponentLoadError,
} from '../routeLoadRecovery'

const CHROME_ERR = 'Failed to fetch dynamically imported module: http://localhost:3030/src/views/WorkpaperList.vue?t=1'

function memoryStorage() {
  const m = new Map<string, string>()
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v) } }
}

function setup(component: () => Promise<any>, storage = memoryStorage()) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/list', component },
    ],
  })
  const notify = vi.fn()
  const reload = vi.fn()
  let t = 1_000_000
  installRouteLoadRecovery(router, { notify, reload, storage, now: () => t })
  return { router, notify, reload, advance: (ms: number) => { t += ms } }
}

describe('routeLoadRecovery', () => {
  it('认各浏览器的动态导入失败', () => {
    expect(isModuleLoadError(new TypeError(CHROME_ERR))).toBe(true)
    expect(isModuleLoadError(new TypeError('error loading dynamically imported module: http://x/a.js'))).toBe(true)
    expect(isModuleLoadError(new TypeError('Importing a module script failed.'))).toBe(true)
    expect(isModuleLoadError(new Error('Unable to preload CSS for /assets/a.css'))).toBe(true)
    expect(isModuleLoadError(new Error('Cannot read properties of undefined'))).toBe(false)
    expect(failedModuleName(new TypeError(CHROME_ERR))).toBe('WorkpaperList.vue')
  })

  it('首次失败整页打开目标地址，60 秒内再失败只提示并写明文件名', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const { router, notify, reload, advance } = setup(() => Promise.reject(new TypeError(CHROME_ERR)))
    await router.push('/')
    await router.push('/list?year=2025').catch(() => {})
    expect(reload).toHaveBeenCalledWith('/list?year=2025')
    expect(notify).not.toHaveBeenCalled()

    advance(10_000)
    await router.push('/list?year=2025').catch(() => {})
    expect(reload).toHaveBeenCalledTimes(1)
    expect(notify).toHaveBeenCalledTimes(1)
    expect(notify.mock.calls[0][0]).toContain('WorkpaperList.vue')

    advance(61_000)
    await router.push('/list?year=2025').catch(() => {})
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it('不是页面文件加载失败：原提示带原始报错，不刷新', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const { router, notify, reload } = setup(() => Promise.reject(new Error('boom in guard')))
    await router.push('/')
    await router.push('/list').catch(() => {})
    expect(reload).not.toHaveBeenCalled()
    expect(notify).toHaveBeenCalledWith(`${GENERIC_ROUTE_ERROR_MESSAGE}（boom in guard）`)
  })

  it('页面内异步组件加载失败：首次整页重载，60 秒内再失败只给出文件名与原因', () => {
    const storage = memoryStorage()
    const reload = vi.fn()
    const err = new TypeError('Failed to fetch dynamically imported module: http://localhost:3030/src/components/workpaper/GtE1MonetaryFund.vue?t=1798622752513')
    const href = 'http://localhost:3030/projects/p/workpapers/w/edit'
    const first = recoverComponentLoadError(err, { href, storage, now: 1_000_000, reload })
    expect(first.reloading).toBe(true)
    expect(reload).toHaveBeenCalledTimes(1)
    const again = recoverComponentLoadError(err, { href, storage, now: 1_010_000, reload })
    expect(again.reloading).toBe(false)
    expect(reload).toHaveBeenCalledTimes(1)
    expect(again.message).toContain('GtE1MonetaryFund.vue')
    const later = recoverComponentLoadError(err, { href, storage, now: 1_070_001, reload })
    expect(later.reloading).toBe(true)
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it('页面内异步组件加载失败：会话存储不可用时不自动重载（防无限刷新）', () => {
    const reload = vi.fn()
    const out = recoverComponentLoadError(new TypeError(CHROME_ERR), { href: '/x', storage: null, reload })
    expect(out.reloading).toBe(false)
    expect(reload).not.toHaveBeenCalled()
    expect(out.message).toContain('WorkpaperList.vue')
  })

  it('会话存储不可写时不自动刷新，直接提示', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const broken = { getItem: () => null, setItem: () => { throw new Error('denied') } }
    const { router, notify, reload } = setup(() => Promise.reject(new TypeError(CHROME_ERR)), broken)
    await router.push('/')
    await router.push('/list').catch(() => {})
    expect(reload).not.toHaveBeenCalled()
    expect(notify).toHaveBeenCalledTimes(1)
  })
})
