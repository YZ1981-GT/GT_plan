import { describe, expect, it, vi, beforeEach } from 'vitest'
import { computed, nextTick, reactive } from 'vue'
import { flushPromises } from '@vue/test-utils'

const hoisted = vi.hoisted(() => ({ getOverdue: vi.fn() }))
vi.mock('@/services/commonApi', () => ({ getOverdueWorkpapers: hoisted.getOverdue }))

import { useOverdueWorkpaperFilter } from '../useOverdueWorkpaperFilter'

function setup(query: Record<string, string> = {}) {
  const route = reactive({ query: { ...query } }) as any
  const router = { replace: vi.fn(({ query: q }: any) => { route.query = q }) }
  const api = useOverdueWorkpaperFilter(computed(() => 'p1'), route, router as any)
  return { route, router, ...api }
}

describe('useOverdueWorkpaperFilter', () => {
  beforeEach(() => { hoisted.getOverdue.mockReset() })

  it('开启后按逾期接口取 wp_index_id 集合，并把 filter=overdue 写进地址', async () => {
    hoisted.getOverdue.mockResolvedValue([{ wp_index_id: 'i1' }, { wp_index_id: 'i2' }])
    const s = setup({ view: 'list' })
    s.filterOverdue.value = true
    await flushPromises()
    expect(hoisted.getOverdue).toHaveBeenCalledWith('p1')
    expect([...(s.overdueIndexIds.value || [])]).toEqual(['i1', 'i2'])
    expect(s.route.query).toEqual({ view: 'list', filter: 'overdue' })
  })

  it('关闭后去掉地址里的 filter，集合清空', async () => {
    hoisted.getOverdue.mockResolvedValue([{ wp_index_id: 'i1' }])
    const s = setup({ view: 'list', filter: 'overdue' })
    s.filterOverdue.value = true
    await flushPromises()
    s.filterOverdue.value = false
    await flushPromises()
    await nextTick()
    expect(s.route.query).toEqual({ view: 'list' })
    expect(s.overdueIndexIds.value).toBeNull()
  })

  it('接口失败时集合为 null（列表不筛）并给出原因', async () => {
    hoisted.getOverdue.mockRejectedValue(new Error('500'))
    const s = setup()
    s.filterOverdue.value = true
    await flushPromises()
    expect(s.overdueIndexIds.value).toBeNull()
    expect(s.overdueLoadError.value).toBe('逾期清单读取失败')
  })
})
