/**
 * D1 子页签导入提示（spec consol-note-d1-refresh-integrity 收尾遗留）。
 *
 * 后端导入成功但有没写入的格（如 D1-1 有明细的种类未审数跟随明细、试算平衡表数是推送键）时返回 `notices`；
 * 原前端只弹「成功导入 N 行」，提示被丢掉。这里钉住：提示带进 ImportResult.warnings，页签弹不自动关闭的提醒。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref, type VNode } from 'vue'

const notify = vi.fn()
const success = vi.fn()
vi.mock('element-plus', () => ({
  ElNotification: (opts: unknown) => notify(opts),
  ElMessage: { success: (msg: string) => success(msg), error: vi.fn() },
}))
vi.mock('@/utils/http', () => ({ default: { post: vi.fn() } }))

import http from '@/utils/http'
import { importWarnings } from '../useD1ImportExport'
import { notifyD1ImportWarnings, useD1TabImportExport } from '../useD1TabImportExport'

const mockPost = http.post as ReturnType<typeof vi.fn>

function messageText(): string {
  const vnode = (notify.mock.calls.at(-1)?.[0] as { message: VNode }).message
  return String(vnode.children)
}

beforeEach(() => {
  notify.mockReset()
  success.mockReset()
  mockPost.mockReset()
})

describe('importWarnings', () => {
  it('优先取逐条 notices，否则取 warning 一句，都没有为空', () => {
    expect(importWarnings({ notices: ['甲', '乙'], warning: '甲；乙' })).toEqual(['甲', '乙'])
    expect(importWarnings({ warning: '数据行数超过限制，已截断' })).toEqual(['数据行数超过限制，已截断'])
    expect(importWarnings({})).toEqual([])
    expect(importWarnings(undefined)).toEqual([])
  })
})

describe('notifyD1ImportWarnings', () => {
  it('没有提示不弹', () => {
    notifyD1ImportWarnings('审定表', [])
    expect(notify).not.toHaveBeenCalled()
  })

  it('逐条列出、不自动关闭；超过 8 条只列前 8 条并写总数', () => {
    const many = Array.from({ length: 10 }, (_, i) => `提示${i + 1}`)
    notifyD1ImportWarnings('审定表', many)
    const opts = notify.mock.calls[0][0] as { type: string; title: string; duration: number }
    expect([opts.type, opts.title, opts.duration]).toEqual(['warning', '审定表导入有 10 条提示', 0])
    const text = messageText()
    expect(text.split('\n')).toEqual([...many.slice(0, 8), '……等共 10 条'])
  })
})

describe('useD1TabImportExport 导入', () => {
  it('🔴 后端返回 notices ⇒ 成功提示之外再弹提醒', async () => {
    mockPost.mockResolvedValueOnce({ data: { imported_count: 1, field_count: 1, notices: [
      '「原值-银行承兑汇票」期末未审跟随 D1-2 明细（120.00），导入值 999.00 未写入，如需调整请改 D1-2',
      '「试算平衡表数」由统一刷新从试算表取数，导入值未写入',
    ] } })
    const { onImportFile } = useD1TabImportExport(ref('wp-1'), 'D1-1')
    await onImportFile(new File(['x'], 'D1-1.xlsx'))
    expect(success).toHaveBeenCalledWith('成功导入 1 行')
    expect((notify.mock.calls[0][0] as { title: string }).title).toBe('审定表导入有 2 条提示')
    expect(messageText()).toContain('跟随 D1-2 明细')
  })

  it('没有提示 ⇒ 只弹成功', async () => {
    mockPost.mockResolvedValueOnce({ data: { imported_count: 2, field_count: 3 } })
    const { onImportFile } = useD1TabImportExport(ref('wp-1'), 'D1-2')
    await onImportFile(new File(['x'], 'D1-2.xlsx'))
    expect(success).toHaveBeenCalledWith('成功导入 2 行')
    expect(notify).not.toHaveBeenCalled()
  })
})
