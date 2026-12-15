import { beforeEach, describe, expect, it, vi } from 'vitest'

const { post, confirm } = vi.hoisted(() => ({ post: vi.fn(), confirm: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { post } }))
vi.mock('element-plus', () => ({ ElMessageBox: { confirm } }))
import { requestNoteWord } from './noteWordExport'

function pending(token: string, stale = false, blob = false) {
  const payload = {
    message: {
      error_code: stale ? 'D1_NOTE_EXPORT_CONFIRMATION_STALE' : 'D1_NOTE_EXPORT_CONFIRMATION_REQUIRED',
      message: stale ? '版本已变化' : '请核对 D1',
      confirmation_token: token,
      never_synced: [], stale: [],
      d1_findings: [{ period: '期末', metric: '账面价值', status: 'difference', difference: '-2847711.97' }],
    },
  }
  return { response: { status: 409, data: blob ? new Blob([JSON.stringify(payload)]) : payload } }
}

beforeEach(() => {
  post.mockReset()
  confirm.mockReset()
})

describe('独立附注 Word 确认', () => {
  it('正常 DOCX 一次请求直接返回', async () => {
    const docx = { data: new Blob(['PK']) }
    post.mockResolvedValue(docx)
    expect(await requestNoteWord('/export', {}, () => true)).toBe(docx)
    expect(confirm).not.toHaveBeenCalled()
  })

  it('取消确认不发第二次请求', async () => {
    post.mockRejectedValue(pending('v1'))
    confirm.mockRejectedValue('cancel')
    expect(await requestNoteWord('/export', {}, () => true)).toBeNull()
    expect(post).toHaveBeenCalledTimes(1)
  })

  it('JSON blob 409 确认后第二次仍接收 DOCX', async () => {
    const docx = { data: new Blob(['PK']) }
    post.mockRejectedValueOnce(pending('v1', false, true)).mockResolvedValueOnce(docx)
    confirm.mockResolvedValue('confirm')
    expect(await requestNoteWord('/export', { year: 2025 }, () => true)).toBe(docx)
    expect(post.mock.calls[1][1]).toEqual({ year: 2025, confirmation_token: 'v1' })
    expect(confirm.mock.calls[0][0]).toContain('-2,847,711.97')
  })

  it('版本变化必须重新确认并发送新令牌', async () => {
    const docx = { data: new Blob(['PK']) }
    post.mockRejectedValueOnce(pending('v1')).mockRejectedValueOnce(pending('v2', true)).mockResolvedValueOnce(docx)
    confirm.mockResolvedValue('confirm')
    expect(await requestNoteWord('/export', {}, () => true)).toBe(docx)
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(confirm.mock.calls[1][1]).toContain('已变化')
    expect(post.mock.calls[2][1]).toEqual({ confirmation_token: 'v2' })
  })

  it('第二次取消不下载新版本', async () => {
    post.mockRejectedValueOnce(pending('v1')).mockRejectedValueOnce(pending('v2', true))
    confirm.mockResolvedValueOnce('confirm').mockRejectedValueOnce('cancel')
    expect(await requestNoteWord('/export', {}, () => true)).toBeNull()
    expect(post).toHaveBeenCalledTimes(2)
  })

  it('确认中切换项目年度不发送确认请求', async () => {
    let current = true
    post.mockRejectedValue(pending('v1'))
    confirm.mockImplementation(async () => { current = false })
    expect(await requestNoteWord('/export', {}, () => current)).toBeNull()
    expect(post).toHaveBeenCalledTimes(1)
  })
})
