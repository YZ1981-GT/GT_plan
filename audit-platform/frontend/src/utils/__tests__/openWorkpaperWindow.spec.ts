import { afterEach, describe, expect, it, vi } from 'vitest'

const hoisted = vi.hoisted(() => ({ warning: vi.fn() }))
vi.mock('element-plus', () => ({ ElMessage: { warning: hoisted.warning } }))

import { isNewWindowClick, openWorkpaperWindow, POPUP_BLOCKED_MESSAGE } from '../openWorkpaperWindow'

const router = { resolve: (to: any) => ({ href: `/projects/${to.params.projectId}/workpapers/${to.params.wpId}/edit?${new URLSearchParams(to.query)}` }) }

describe('openWorkpaperWindow', () => {
  afterEach(() => { vi.restoreAllMocks(); hoisted.warning.mockReset() })

  it('在新窗口打开编辑页，不带 noopener（新窗口要复制会话存储里的登录）', () => {
    const open = vi.spyOn(window, 'open').mockReturnValue({} as Window)
    expect(openWorkpaperWindow(router as any, 'p1', 'w1', { year: '2025', sheet: 'D2-1' })).toBe(true)
    expect(open).toHaveBeenCalledWith('/projects/p1/workpapers/w1/edit?year=2025&sheet=D2-1', '_blank')
    expect(open.mock.calls[0]).toHaveLength(2)
  })

  it('浏览器拦截时提示', () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    expect(openWorkpaperWindow(router as any, 'p1', 'w1')).toBe(false)
    expect(hoisted.warning).toHaveBeenCalledWith(POPUP_BLOCKED_MESSAGE)
  })

  it('Ctrl / ⌘ 点击才算新窗口', () => {
    expect(isNewWindowClick({ ctrlKey: true })).toBe(true)
    expect(isNewWindowClick({ metaKey: true })).toBe(true)
    expect(isNewWindowClick({})).toBe(false)
    expect(isNewWindowClick(undefined)).toBe(false)
  })
})
