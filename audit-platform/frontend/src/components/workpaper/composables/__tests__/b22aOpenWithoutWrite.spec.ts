/**
 * B22A 打开不写库（spec page-4xx-and-open-without-write R2）。
 *
 * 打开时的旧 IT 数据迁移（含迁移标记 `B22A-it-migrated`）原先立即 PUT（和平药房实测打开 B22A 即写）。
 * 现在迁移结果经 `stage` 只放内存并登记，本底稿第一次用户写时随之保存：
 * 立即保存把暂存条目放在本次条目前面一起发、只发一次；防抖整表保存本就带上整份 Map，随后清掉暂存。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'

const h = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, put: h.put, post: vi.fn() } }))
vi.mock('element-plus', () => ({ ElMessage: { warning: vi.fn(), error: vi.fn(), success: vi.fn(), info: vi.fn() } }))

import { useB22AFormData, type ChecklistItem } from '../useB22AFormData'
import { useB22AControlMatrix } from '../useB22AControlMatrix'

const item = (item_id: string, conclusion: string | null = null, remark: string | null = null): ChecklistItem => (
  { item_id, conclusion, remark, wp_ref: null }
)
const putIds = (call: number) => (h.put.mock.calls[call][1].items as Array<{ item_id: string }>).map((x) => x.item_id)

function withFormData<T>(fn: (fd: ReturnType<typeof useB22AFormData>) => Promise<T> | T): Promise<T> {
  const scope = effectScope()
  return Promise.resolve(scope.run(() => fn(useB22AFormData(ref('wp-b22a'))))!).finally(() => scope.stop())
}

describe('useB22AFormData：暂存条目随第一次用户写落库', () => {
  beforeEach(() => {
    h.get.mockReset()
    h.put.mockReset().mockResolvedValue({})
    vi.useFakeTimers()
  })
  afterEach(() => vi.useRealTimers())

  it('stage 只写内存不发请求；第一次立即保存把暂存条目一起发，之后不再重复', () => withFormData(async (fd) => {
    fd.stage([item('B22A-it-migrated', 'Y'), item('B22A-it-env-app-note', null, '迁移说明')])
    expect(h.put).not.toHaveBeenCalled()
    expect(fd.allResponses.value.get('B22A-it-migrated')?.conclusion).toBe('Y')

    await fd.saveImmediate([item('B22A-T1-conclusion', '有效')])
    expect(h.put).toHaveBeenCalledTimes(1)
    expect(putIds(0)).toEqual(['B22A-it-migrated', 'B22A-it-env-app-note', 'B22A-T1-conclusion'])

    await fd.saveImmediate([item('B22A-T2-conclusion', '有效')])
    expect(putIds(1)).toEqual(['B22A-T2-conclusion'])
  }))

  it('本次条目与暂存同号时以本次为准、不重复发', () => withFormData(async (fd) => {
    fd.stage([item('B22A-it-migrated', 'Y'), item('B22A-it-sod-count', null, '2')])
    await fd.saveImmediate([item('B22A-it-sod-count', null, '3')])
    expect(putIds(0)).toEqual(['B22A-it-migrated', 'B22A-it-sod-count'])
    expect(h.put.mock.calls[0][1].items[1].remark).toBe('3')
  }))

  it('暂存条目取保存时 Map 里的当前值（暂存后又被改过）', () => withFormData(async (fd) => {
    fd.stage([item('B22A-it-env-app-note', null, '旧')])
    fd.allResponses.value.set('B22A-it-env-app-note', item('B22A-it-env-app-note', null, '新'))
    await fd.saveImmediate([item('B22A-T1-conclusion', '有效')])
    expect(h.put.mock.calls[0][1].items[0]).toMatchObject({ item_id: 'B22A-it-env-app-note', remark: '新' })
  }))

  it('防抖整表保存带上暂存条目，并清空暂存（后续立即保存不再补发）', () => withFormData(async (fd) => {
    fd.stage([item('B22A-it-migrated', 'Y')])
    fd.saveDebouncedText(item('B22A-T1-desc', null, '用户输入'))
    expect(h.put).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(2000)
    expect(putIds(0)).toEqual(expect.arrayContaining(['B22A-it-migrated', 'B22A-T1-desc']))
    await fd.saveImmediate([item('B22A-T2-conclusion', '有效')])
    expect(putIds(1)).toEqual(['B22A-T2-conclusion'])
  }))

  it('卸载时没有用户编辑：暂存条目不落库', async () => {
    const scope = effectScope()
    scope.run(() => {
      const fd = useB22AFormData(ref('wp-b22a'))
      fd.stage([item('B22A-it-migrated', 'Y')])
      fd.flushPendingSave()
    })
    scope.stop()
    await vi.runAllTimersAsync()
    expect(h.put).not.toHaveBeenCalled()
  })
})

describe('useB22AControlMatrix：打开时的旧 IT 数据迁移走暂存', () => {
  it('空白底稿：迁移批次（含迁移标记）交给 stage，不立即保存', () => {
    const responses = ref(new Map<string, ChecklistItem>())
    const save = vi.fn(async () => {})
    const stage = vi.fn()
    const scope = effectScope()
    scope.run(() => useB22AControlMatrix(responses, save, undefined, stage).migrateLegacyItData())
    scope.stop()
    expect(save).not.toHaveBeenCalled()
    expect(stage).toHaveBeenCalledTimes(1)
    expect((stage.mock.calls[0] as unknown as [ChecklistItem[]])[0].map((x) => x.item_id)).toContain('B22A-it-migrated')
    expect(responses.value.get('B22A-it-migrated')?.conclusion).toBe('Y')
  })

  it('新结构已有内容：只打迁移标记，同样走 stage', () => {
    const responses = ref(new Map<string, ChecklistItem>([['B22A-it-env-app-note', item('B22A-it-env-app-note', null, '已有')]]))
    const save = vi.fn(async () => {})
    const stage = vi.fn()
    const scope = effectScope()
    scope.run(() => useB22AControlMatrix(responses, save, undefined, stage).migrateLegacyItData())
    scope.stop()
    expect(save).not.toHaveBeenCalled()
    expect(stage).toHaveBeenCalledWith([expect.objectContaining({ item_id: 'B22A-it-migrated', conclusion: 'Y' })])
  })

  it('宿主 GtB22AControlMatrix 把 useB22AFormData 的 stage 传给控制矩阵（否则打开迁移退回立即保存）', () => {
    const src = readFileSync(resolve(__dirname, '../../GtB22AControlMatrix.vue'), 'utf-8')
      .replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
    expect(src).toMatch(/\bstage,?\s*\n?\s*\}\s*=\s*useB22AFormData\(/)
    expect(src).toMatch(/useB22AControlMatrix\(allResponses, saveImmediate, saveDebouncedText, stage\)/)
  })

  it('不传 stage 的旧调用方：退回立即保存（行为不变）', () => {
    const responses = ref(new Map<string, ChecklistItem>())
    const save = vi.fn(async () => {})
    const scope = effectScope()
    scope.run(() => useB22AControlMatrix(responses, save).migrateLegacyItData())
    scope.stop()
    expect(save).toHaveBeenCalledTimes(1)
  })
})
