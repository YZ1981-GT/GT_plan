import { describe, expect, it, vi } from 'vitest'
vi.mock('@/stores/displayPrefs', () => ({ useDisplayPrefsStore: () => ({ setUnit() {}, setShowZero() {}, setDecimals() {} }) }))
import {
  UNIFORM_MODE_NOTE, canUndoWriteJob, cycleOf, lineNotices, remainingText, undoReceipt,
} from '../batchRunCopy'

describe('一键抽凭弹窗文案', () => {
  it('撤销结果分开全部撤销、部分撤销和跳过', () => {
    const text = undoReceipt([
      { status: 'undone', kept: [] },
      { status: 'partial', kept: [{}, {}] },
      { status: 'skipped', reason: '正在编辑' },
    ])
    expect(text).toContain('全部撤销 1 张')
    expect(text).toContain('部分撤销 1 张')
    expect(text).toContain('跳过 1 张')
    expect(text).toContain('保留已核对 2 行')
    expect(text).toContain('正在编辑')
  })

  it('只有写入任务能撤销，预检不能', () => {
    expect(canUndoWriteJob('voucher_sampling_batch', 'succeeded')).toBe(true)
    expect(canUndoWriteJob('voucher_sampling_batch', 'failed')).toBe(true)
    expect(canUndoWriteJob('voucher_sampling_preview', 'succeeded')).toBe(false)
    expect(canUndoWriteJob('voucher_sampling_batch', 'running')).toBe(false)
  })

  it('按已用时间估算剩余分钟', () => {
    const start = '2027-01-01T00:00:00Z'
    const now = Date.parse(start) + 2 * 60 * 1000
    expect(remainingText(start, 2, 6, now)).toBe('大约还需 4 分钟')
    expect(remainingText(start, 0, 6, now)).toBe('')
    expect(remainingText(start, 6, 6, now)).toBe('')
  })

  it('预检行带编辑锁和同稿重复', () => {
    expect(lineNotices({ lock_note: '张三正在编辑', same_wp_duplicates: 2 }))
      .toEqual(['张三正在编辑', '与本底稿其他抽凭表重复 2 笔'])
    expect(lineNotices({})).toEqual([])
  })

  it('统一笔数说明规则仍生效，循环按底稿编码首字母', () => {
    expect(UNIFORM_MODE_NOTE).toContain('截止窗口')
    expect(cycleOf('k8-5')).toBe('K')
    expect(cycleOf('')).toBe('')
  })
})
