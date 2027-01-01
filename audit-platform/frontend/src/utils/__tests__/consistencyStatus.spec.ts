import { describe, expect, it } from 'vitest'
import {
  checkReasonOf, severityLabel, statusLabel, statusRank, statusTagType, summaryText,
} from '../consistencyStatus'

describe('consistencyStatus — spec dashboard-consistency-gate-source 任务 4', () => {
  it('五态标签：error 显示「不可用（检查出错）」，不显示通过', () => {
    expect(statusLabel('passed')).toBe('通过')
    expect(statusLabel('failed')).toBe('失败')
    expect(statusLabel('not_executed')).toBe('未执行')
    expect(statusLabel('not_applicable')).toBe('不适用')
    expect(statusLabel('error')).toBe('不可用（检查出错）')
  })

  it('认不出的状态按不可用处理，绝不冒充业务未执行或通过', () => {
    expect(statusLabel(null)).toBe('不可用（检查出错）')
    expect(statusLabel(undefined)).toBe('不可用（检查出错）')
    expect(statusLabel('weird')).toBe('不可用（检查出错）')
    expect(statusRank(null)).toBe(statusRank('error'))
  })

  it('排序：失败 → 出错 → 未执行 → 通过 → 不适用', () => {
    const checks = [
      { status: 'passed' }, { status: 'not_applicable' }, { status: 'failed' },
      { status: 'not_executed' }, { status: 'error' },
    ]
    const sorted = [...checks].sort((a, b) => statusRank(a.status) - statusRank(b.status)).map(c => c.status)
    expect(sorted).toEqual(['failed', 'error', 'not_executed', 'passed', 'not_applicable'])
    expect(statusRank('failed')).toBeLessThan(statusRank('passed'))
  })

  it('严重程度中文：blocking 阻断 / warning 提示 / info 信息；未知回退提示', () => {
    expect(severityLabel('blocking')).toBe('阻断')
    expect(severityLabel('warning')).toBe('提示')
    expect(severityLabel('info')).toBe('信息')
    expect(severityLabel(null)).toBe('提示')
    expect(severityLabel('whatever')).toBe('提示')
  })

  it('原因：reason 优先，回退 details 字符串，都没有给占位文案', () => {
    expect(checkReasonOf({ reason: '差异 256,991.24' })).toBe('差异 256,991.24')
    expect(checkReasonOf({ details: '明细文本' })).toBe('明细文本')
    expect(checkReasonOf({})).toBe('原因未说明')
  })

  it('汇总文案：已执行、未执行、不可用分开；不适用为 0 时不显示', () => {
    expect(summaryText({ passed: 22, failed: 2, not_executed: 57, not_applicable: 0, error: 0 }))
      .toBe('已执行 24（通过 22 / 失败 2） / 未执行 57 / 不可用 0')
    expect(summaryText({ passed: 1, failed: 0, not_executed: 2, not_applicable: 3, error: 1 }))
      .toBe('已执行 1（通过 1 / 失败 0） / 未执行 2 / 不可用 1 / 不适用 3')
    expect(summaryText(null)).toBe('')
  })

  it('tag 类型：失败/出错 danger，未执行 warning，不适用 info（变异：error 记 success 应打红）', () => {
    expect(statusTagType('failed')).toBe('danger')
    expect(statusTagType('error')).not.toBe('success')
    expect(statusTagType('error')).toBe('warning')
    expect(statusTagType('passed')).toBe('success')
    expect(statusTagType('not_applicable')).toBe('info')
  })
})
