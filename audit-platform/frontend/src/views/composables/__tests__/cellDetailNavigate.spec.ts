import { beforeEach, describe, expect, it, vi } from 'vitest'

const openMock = vi.fn()
vi.mock('@/services/openWorkpaperCell', () => ({ openWorkpaperCell: (...args: unknown[]) => openMock(...args) }))

import { navigateCellDetailUri } from '../cellDetailNavigate'

describe('navigateCellDetailUri：「查看公式来源」条目跳转', () => {
  const push = vi.fn()
  const router = { push }
  beforeEach(() => { push.mockReset(); openMock.mockReset() })

  it('底稿条目按编码打开本项目底稿并带 sheet', async () => {
    openMock.mockResolvedValue(null)
    expect(await navigateCellDetailUri(router, 'p1', 'WP:D2:审定表D2-1:期末')).toBeNull()
    expect(openMock).toHaveBeenCalledWith(router, { projectId: 'p1', wpCode: 'D2', sheet: '审定表D2-1' })
  })

  it('底稿找不到时把原因交给调用方提示', async () => {
    openMock.mockResolvedValue('本项目未找到底稿 Z9（可能尚未生成）')
    expect(await navigateCellDetailUri(router, 'p1', 'WP:Z9')).toBe('本项目未找到底稿 Z9（可能尚未生成）')
  })

  it('附注 / 报表 / 试算表用真实存在的路由', async () => {
    await navigateCellDetailUri(router, 'p1', 'NOTE:五、1')
    await navigateCellDetailUri(router, 'p1', 'REPORT:balance_sheet:BS-001')
    await navigateCellDetailUri(router, 'p1', 'TB:1001')
    expect(push.mock.calls.map((c) => c[0])).toEqual([
      { name: 'DisclosureNotes', params: { projectId: 'p1' } },
      { name: 'Reports', params: { projectId: 'p1' } },
      { path: '/projects/p1/trial-balance' },
    ])
  })

  it('不认识的条目不跳转，返回原因', async () => {
    expect(await navigateCellDetailUri(router, 'p1', 'ADJ:x')).toBe('暂不支持跳转到「ADJ:x」')
    expect(push).not.toHaveBeenCalled()
  })
})
