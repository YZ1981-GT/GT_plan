import { describe, it, expect } from 'vitest'
import { parseLinkedWorkpapers, statusLabel, categoryTagType } from '../aProgramConsoleFormat'

describe('aProgramConsoleFormat（从 GtAProgramConsole 抽出的纯函数）', () => {
  it('关联底稿：中英文分隔符 + 区间展开 + 去重保序', () => {
    expect(parseLinkedWorkpapers('D1-13至D1-16、D2；D1-14')).toEqual(['D1-13', 'D1-14', 'D1-15', 'D1-16', 'D2'])
    expect(parseLinkedWorkpapers('d4-2~4 / E1')).toEqual(['D4-2', 'D4-3', 'D4-4', 'E1'])
    expect(parseLinkedWorkpapers('')).toEqual([])
  })

  it('区间跨编码或超过 50 张不展开，原样保留', () => {
    expect(parseLinkedWorkpapers('D1-1至D2-3')).toEqual(['D1-1至D2-3'])
    expect(parseLinkedWorkpapers('D1-1~99')).toEqual(['D1-1~99'])
  })

  it('状态文字与类别色', () => {
    expect(statusLabel('not_applicable')).toBe('已裁剪')
    expect(statusLabel('x')).toBe('待执行')
    expect(categoryTagType('IPO 补充')).toBe('warning')
    expect(categoryTagType('舞弊应对')).toBe('danger')
  })
})
