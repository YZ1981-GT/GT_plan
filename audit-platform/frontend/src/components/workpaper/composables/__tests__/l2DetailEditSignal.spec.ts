/**
 * L2-2 明细写入信号只在保存 / 导入**成功**且涉及明细时计数（spec page-4xx-and-open-without-write R4.3）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'

const h = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn(), httpPost: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.get, put: h.put, post: h.post } }))
vi.mock('@/utils/http', () => ({ default: { post: h.httpPost, get: vi.fn() } }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }))

import { useL2FormData } from '../useL2FormData'
import { useL2ImportExport } from '../useL2ImportExport'
import { l2DetailWriteRevision, resetL2DetailWriteSignal } from '../l2DetailEditSignal'

function formData() {
  const scope = effectScope()
  const fd = scope.run(() => useL2FormData({ wpId: ref('wp-1'), projectId: ref('p1') }))!
  return { fd, scope }
}

describe('l2DetailEditSignal', () => {
  beforeEach(() => {
    for (const fn of Object.values(h)) fn.mockReset()
    resetL2DetailWriteSignal()
  })

  it('明细保存成功计一次；其他条目不计；保存失败不计', async () => {
    const { fd, scope } = formData()
    h.put.mockResolvedValue({})
    await fd.saveField('L2-L2-1-conclusion', { conclusion: '已核对' })
    expect(l2DetailWriteRevision('wp-1')).toBe(0)
    await fd.saveField('L2-L2-2-rows', { remark: '[]' })
    expect(l2DetailWriteRevision('wp-1')).toBe(1)
    h.put.mockRejectedValue(new Error('500'))
    await fd.saveBatch([{ itemId: 'L2-L2-2-rows', data: { remark: '[{}]' } }])
    expect(l2DetailWriteRevision('wp-1')).toBe(1)
    scope.stop()
  })

  it('导入 L2-2 或整本成功计数，导入失败不计', async () => {
    const io = useL2ImportExport({ wpId: ref('wp-1'), projectId: ref('p1') })
    h.httpPost.mockResolvedValue({ data: { imported_count: 3 } })
    await io.importData(new File(['x'], 'a.xlsx'), 'L2-2')
    await io.importData(new File(['x'], 'a.xlsx'))
    expect(l2DetailWriteRevision('wp-1')).toBe(2)
    h.httpPost.mockRejectedValue(new Error('400'))
    await io.importData(new File(['x'], 'a.xlsx'), 'L2-2')
    expect(l2DetailWriteRevision('wp-1')).toBe(2)
  })
})
