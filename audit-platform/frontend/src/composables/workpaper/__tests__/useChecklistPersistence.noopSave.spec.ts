/**
 * 共享持久化适配器：与库里相同的值不写库（spec page-4xx-and-open-without-write）。
 *
 * 「载入回填 → 监听字段 → 把同一个值存回去」在 160+ 个宿主里各写各的，
 * 这里统一判：没有未落库改动、没有在途请求、打补丁后与最近一次载入 / 保存成功的值相同 ⇒ 不发请求。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'

vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn(), put: vi.fn() },
}))

import { api } from '@/services/apiProxy'
import { useChecklistPersistence } from '../useChecklistPersistence'
import { clearHtmlDraftSources, clearWorkpaperDraftAccessors } from '../workpaperDraftOverlay'

const WP_ID = '22222222-2222-4222-8222-222222222222'

function mount() {
  const scope = effectScope()
  let persistence!: ReturnType<typeof useChecklistPersistence>
  scope.run(() => { persistence = useChecklistPersistence({ wpId: ref(WP_ID) }) })
  persistence.hydrate([{ item_id: 'A', remark: '100', conclusion: null, version: 'v1' }])
  return { persistence, scope }
}

function echo(remark: string) {
  vi.mocked(api.put).mockResolvedValue({
    data: [{ item_id: 'A', remark, conclusion: null, wp_ref: null, version: 'v2' }],
  } as never)
}

afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
  clearHtmlDraftSources()
  clearWorkpaperDraftAccessors()
})

describe('与库里相同的值不写库', () => {
  it('saveDebounced 同值：不发请求、不标未保存', async () => {
    vi.useFakeTimers()
    const { persistence, scope } = mount()
    persistence.saveDebounced('A', { remark: '100' })
    expect(persistence.stateOf('A').status).toBe('saved')
    await vi.runAllTimersAsync()
    expect(api.put).not.toHaveBeenCalled()
    scope.stop()
  })

  it('save 同值：不发请求', async () => {
    const { persistence, scope } = mount()
    await persistence.save('A', { remark: '100' })
    expect(api.put).not.toHaveBeenCalled()
    scope.stop()
  })

  it('不同值照常保存', async () => {
    echo('200')
    const { persistence, scope } = mount()
    await persistence.save('A', { remark: '200' })
    expect(api.put).toHaveBeenCalledTimes(1)
    scope.stop()
  })

  it('改成别的值又改回原值：仍保存原值（排队中的改动必须被覆盖）', async () => {
    vi.useFakeTimers()
    echo('100')
    const { persistence, scope } = mount()
    persistence.saveDebounced('A', { remark: '999' })
    persistence.saveDebounced('A', { remark: '100' })
    await vi.runAllTimersAsync()
    expect(api.put).toHaveBeenCalledTimes(1)
    const body = JSON.stringify(vi.mocked(api.put).mock.calls[0])
    expect(body).toContain('"100"')
    expect(body).not.toContain('"999"')
    scope.stop()
  })

  it('保存成功后再存同值不重复写（以最近一次保存成功的值为准）', async () => {
    echo('200')
    const { persistence, scope } = mount()
    await persistence.save('A', { remark: '200' })
    await persistence.save('A', { remark: '200' })
    expect(api.put).toHaveBeenCalledTimes(1)
    scope.stop()
  })

  it('库里没有的条目（新条目）照常保存', async () => {
    vi.mocked(api.put).mockResolvedValue({
      data: [{ item_id: 'B', remark: '', conclusion: null, wp_ref: null, version: 'v1' }],
    } as never)
    const { persistence, scope } = mount()
    await persistence.save('B', { remark: '' })
    expect(api.put).toHaveBeenCalledTimes(1)
    scope.stop()
  })

  it('结论列不同也算改动', async () => {
    echo('100')
    const { persistence, scope } = mount()
    await persistence.save('A', { conclusion: '是' })
    expect(api.put).toHaveBeenCalledTimes(1)
    scope.stop()
  })
})
