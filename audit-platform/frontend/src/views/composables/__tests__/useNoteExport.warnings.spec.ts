/** 附注编辑页导出 Word 后列出导出提醒（spec note-word-export-entry-unification R3.1 / R3.2 / R3.3）。 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed } from 'vue'

const { requestNoteWord, showDeliveryWarnings } = vi.hoisted(() => ({
  requestNoteWord: vi.fn(),
  showDeliveryWarnings: vi.fn(),
}))

vi.mock('@/services/noteWordExport', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/services/noteWordExport')>()),
  requestNoteWord,
}))
vi.mock('@/utils/deliveryWarnings', () => ({ showDeliveryWarnings }))
vi.mock('@/utils/http', () => ({ default: { post: vi.fn() } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('element-plus', () => ({
  ElMessage: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), warning: vi.fn() }),
  ElMessageBox: { confirm: vi.fn(), alert: vi.fn() },
}))

import { NOTE_EXPORT_WARNINGS_HEADER } from '@/services/noteWordExport'
import { useNoteExport } from '@/views/composables/useNoteExport'

/** 与后端 encode_export_warnings 同口径的测试用编码 */
function encode(items: string[], omitted = 0): string {
  const bytes = new TextEncoder().encode(JSON.stringify({ items, omitted }))
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

const TITLE = '附注导出提醒（不影响本次导出）'

describe('useNoteExport 导出提醒', () => {
  const originalCreate = URL.createObjectURL
  const originalRevoke = URL.revokeObjectURL

  beforeEach(() => {
    requestNoteWord.mockReset()
    showDeliveryWarnings.mockReset()
    URL.createObjectURL = vi.fn(() => 'blob:note') as any
    URL.revokeObjectURL = vi.fn() as any
  })

  afterEach(() => {
    URL.createObjectURL = originalCreate
    URL.revokeObjectURL = originalRevoke
  })

  function exporter() {
    return useNoteExport({ projectId: computed(() => 'p1'), year: computed(() => 2025) })
  }

  it('下载后按后端给的提醒逐条弹窗', async () => {
    requestNoteWord.mockResolvedValue({
      data: new Blob(['docx']),
      headers: { [NOTE_EXPORT_WARNINGS_HEADER]: encode(['以下报表项目有余额，但附注没有表格数据：使用权资产。']) },
    })
    await exporter().onExportWord()
    expect(showDeliveryWarnings).toHaveBeenCalledWith(['以下报表项目有余额，但附注没有表格数据：使用权资产。'], TITLE)
  })

  it('提醒被截掉时末尾补一条「另有 N 条」', async () => {
    requestNoteWord.mockResolvedValue({
      data: new Blob(['docx']),
      headers: { [NOTE_EXPORT_WARNINGS_HEADER]: encode(['甲'], 2) },
    })
    await exporter().onExportWord()
    expect(showDeliveryWarnings).toHaveBeenCalledWith(['甲', '另有 2 条提醒，完整清单请在交付中心生成附注后查看'], TITLE)
  })

  it('没有提醒头时交给弹窗函数的是空列表（弹窗函数对空列表不弹）', async () => {
    requestNoteWord.mockResolvedValue({ data: new Blob(['docx']), headers: {} })
    await exporter().onExportWord()
    expect(showDeliveryWarnings).toHaveBeenCalledWith([], TITLE)
  })

  it('用户取消确认（返回 null）时不下载也不弹提醒', async () => {
    requestNoteWord.mockResolvedValue(null)
    await exporter().onExportWord()
    expect(showDeliveryWarnings).not.toHaveBeenCalled()
    expect(URL.createObjectURL).not.toHaveBeenCalled()
  })
})
