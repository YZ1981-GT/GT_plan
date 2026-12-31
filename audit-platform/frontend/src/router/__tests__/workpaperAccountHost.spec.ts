import { beforeEach, describe, expect, it, vi } from 'vitest'

const { get, notify } = vi.hoisted(() => ({ get: vi.fn(), notify: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get } }))
vi.mock('element-plus', () => ({ ElNotification: notify }))

import { accountHostGuard, accountHostRedirect, divergenceText, hostRedirectTarget, redirectNotice, type AccountHostInfo } from '../workpaperAccountHost'

const base: AccountHostInfo = {
  wp_id: 'sub', wp_code: 'D2-6', host_wp_id: 'main', host_wp_code: 'D2', sheet: '应收账款检查表D2-7',
  blocked: false, divergent: [], message: '已打开科目主底稿 D2',
}
const route = (over: Record<string, any> = {}) => ({
  name: 'WorkpaperEditor', params: { projectId: 'p', wpId: 'sub' }, query: {}, ...over,
}) as any

beforeEach(() => {
  vi.resetAllMocks()
})

describe('子编码底稿转科目主底稿（spec trim-refresh-sampling-defect-closure R3）', () => {
  it('能转：换成主底稿 id、定位子底稿页签、保留其他查询参数', () => {
    expect(hostRedirectTarget(route({ query: { cell: 'C5' } }), base)).toEqual({
      name: 'WorkpaperEditor', params: { projectId: 'p', wpId: 'main' },
      query: { cell: 'C5', sheet: '应收账款检查表D2-7' }, replace: true,
    })
  })

  it('深链已带页签不覆盖；子底稿有未合并数据 / 没有主底稿 / 本身就是主底稿时不转', () => {
    expect((hostRedirectTarget(route({ query: { sheet: 'D2-9' } }), base) as any).query.sheet).toBe('D2-9')
    expect(hostRedirectTarget(route(), { ...base, blocked: true })).toBeNull()
    expect(hostRedirectTarget(route(), { ...base, host_wp_id: null })).toBeNull()
    expect(hostRedirectTarget(route({ params: { projectId: 'p', wpId: 'main' } }), base)).toBeNull()
    expect(hostRedirectTarget(route(), null)).toBeNull()
  })

  it('接口失败或 ?sub=1 照常打开；有未合并数据时提示条目', async () => {
    get.mockRejectedValueOnce(new Error('500'))
    expect(await accountHostRedirect(route())).toBe(true)
    expect(await accountHostRedirect(route({ query: { sub: '1' } }))).toBe(true)
    expect(get).toHaveBeenCalledTimes(1)
    const blocked = { ...base, blocked: true, message: '本底稿有 2 个条目与科目主底稿 D2 不一致',
      divergent: [{ item_id: 'D2-vc-current-rows', state: 'differs', label: '与主底稿不同' },
        { item_id: 'D2-vc-post-rows', state: 'missing_in_host', label: '主底稿没有' }] }
    get.mockResolvedValueOnce({ data: blocked })
    expect(await accountHostRedirect(route())).toBe(true)
    expect(divergenceText(blocked)).toContain('D2-vc-current-rows（与主底稿不同）、D2-vc-post-rows（主底稿没有）')
  })

  it('整册子底稿：转到整册主底稿并带整册页签 tab，不带页签名；深链已带 tab 不覆盖（spec trim-review-retro-improvements R1）', () => {
    const bundle: AccountHostInfo = { ...base, wp_id: 'b601', wp_code: 'B60-1', host_wp_id: 'b60', host_wp_code: 'B60',
      sheet: null, tab: 'B60-1', message: '已打开 B60 整册的 B60-1 页签' }
    expect(hostRedirectTarget(route({ params: { projectId: 'p', wpId: 'b601' } }), bundle)).toEqual({
      name: 'WorkpaperEditor', params: { projectId: 'p', wpId: 'b60' }, query: { tab: 'B60-1' }, replace: true,
    })
    expect((hostRedirectTarget(route({ query: { tab: 'B60-3' } }), bundle) as any).query.tab).toBe('B60-3')
    expect(redirectNotice(bundle)).toEqual({
      title: '已打开 B60 整册的 B60-1 页签', message: 'B60-1 在 B60 整册里编辑，数据仍存在 B60-1 名下。',
    })
    expect(redirectNotice(base).title).toBe('已打开科目主底稿 D2')
  })

  it('同一底稿内切页签不查；其他页面不查', async () => {
    expect(accountHostGuard(route(), route())).toBe(true)
    expect(accountHostGuard(route({ name: 'WorkpaperList' }), route({ params: { wpId: 'x' } }))).toBe(true)
    get.mockResolvedValueOnce({ data: base })
    expect(await accountHostGuard(route(), route({ params: { projectId: 'p', wpId: 'other' } })))
      .toMatchObject({ params: { wpId: 'main' } })
  })
})
