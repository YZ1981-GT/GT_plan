/**
 * 后台更新本底稿的提示（spec adjustment-detail-dimensions 复盘）：公式中枢关联 / 调整带入提交后发 formula.pushed，
 * 页面只提示、点了才只重载被改的条目；保存版本冲突也走同一个入口（必须载入后重做）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { pushedItemsFor, useLinkagePushNotice } from '../useLinkagePushNotice'

const evt = (over: Record<string, unknown> = {}) => ({
  project_id: 'p', year: 2025, dry_run: false, wp_ids: ['wp-2'], stages: ['linkage'],
  changed_items: ['D2-detail-rows', 'D2-adj-central-applied', 'D1-adj-rows'], ...over,
})

function setup() {
  let handler: (data: unknown) => void = () => {}
  const close = vi.fn()
  const subscribe = vi.fn((_pid: string, _name: string, h: (d: unknown) => void) => { handler = h; return { close } })
  const reloadItems = vi.fn(async (ids: readonly string[]) => [...ids])
  const discard = vi.fn()
  const n = useLinkagePushNotice({ projectId: ref('p'), wpId: ref('wp-2'), itemPrefix: 'D2-', reloadItems, discard,
    subscribe: subscribe as any })
  return { n, emit: (d: unknown) => handler(d), subscribe, reloadItems, discard, close }
}

describe('useLinkagePushNotice', () => {
  it('只认本底稿、非试运行、本前缀的条目', () => {
    expect(pushedItemsFor(evt(), 'wp-2', 'D2-')).toEqual(['D2-detail-rows', 'D2-adj-central-applied'])
    expect(pushedItemsFor(evt({ dry_run: true }), 'wp-2', 'D2-')).toEqual([])
    expect(pushedItemsFor(evt({ wp_ids: ['other'] }), 'wp-2', 'D2-')).toEqual([])
    expect(pushedItemsFor(null, 'wp-2', 'D2-')).toEqual([])
  })

  it('订阅 formula.pushed；多次更新合并；载入只重载这几条、先放弃本地修改、epoch 加一', async () => {
    const { n, emit, subscribe, reloadItems, discard, close } = setup()
    expect(subscribe).toHaveBeenCalledWith('p', 'formula.pushed', expect.any(Function))
    emit(evt({ changed_items: ['D2-detail-rows'] }))
    emit(evt({ changed_items: ['D2-bd-aging-rows', 'D2-detail-rows'] }))
    expect(n.notice.value).toEqual({ kind: 'pushed', itemIds: ['D2-bd-aging-rows', 'D2-detail-rows'] })
    expect(await n.loadLatest()).toBe(true)
    expect(discard.mock.calls.map((c) => c[0])).toEqual(['D2-bd-aging-rows', 'D2-detail-rows'])
    expect(reloadItems).toHaveBeenCalledWith(['D2-bd-aging-rows', 'D2-detail-rows'])
    expect(n.notice.value).toBeNull()
    expect(n.epoch.value).toBe(1)
    n.close()
    expect(close).toHaveBeenCalled()
  })

  it('保存冲突优先：冲突后再来的后台更新并入条目但不降级成普通提示；载入失败保留提示', async () => {
    const { n, emit, reloadItems } = setup()
    n.markConflict(['D2-detail-rows'])
    emit(evt({ changed_items: ['D2-bd-aging-rows'] }))
    expect(n.notice.value).toEqual({ kind: 'conflict', itemIds: ['D2-detail-rows'] })
    reloadItems.mockRejectedValueOnce(new Error('net'))
    expect(await n.loadLatest()).toBe(false)
    expect(n.notice.value?.kind).toBe('conflict')
    expect(n.epoch.value).toBe(0)
  })
})

describe('D2 宿主接线', () => {
  const src = readFileSync(resolve(__dirname, '../../GtD2AccountsReceivable.vue'), 'utf-8')
  const formData = readFileSync(resolve(__dirname, '../useD2FormData.ts'), 'utf-8')

  it('宿主用 D2- 前缀订阅、各页随 epoch 重挂、卸载时关闭；保存冲突转成提示', () => {
    expect(src).toContain("itemPrefix: 'D2-'")
    expect(src).toContain(':key="pushNotice.epoch.value"')
    expect(src).toContain('pushNotice.close()')
    expect(src).toContain('pushNotice.markConflict(ids)')
    expect(formData).toMatch(/status === 409 \|\| status === 428/)
  })
})
