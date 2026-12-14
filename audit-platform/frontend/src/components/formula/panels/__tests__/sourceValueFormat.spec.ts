/**
 * 值来源面板金额显示：有记录的 0 显示 0.00，空值显示「—」（与公式中心「计算值」列同口径）。
 */
import { describe, it, expect } from 'vitest'
import { fmtSourceNumber, runStatusText, SOURCE_EMPTY } from '../sourceValueFormat'

describe('runStatusText', () => {
  it('已知运行状态译成中文', () => {
    expect(runStatusText('succeeded')).toBe('成功')
    expect(runStatusText('failed')).toBe('失败')
    expect(runStatusText('running')).toBe('进行中')
    expect(runStatusText('queued')).toBe('排队中')
    expect(runStatusText('partially_failed')).toBe('部分失败')
    expect(runStatusText('partial')).toBe('部分成功')
    expect(runStatusText('stale')).toBe('已过期')
  })

  it('未知取值原样回落；空值显示空值符号', () => {
    expect(runStatusText('some_new_state')).toBe('some_new_state')
    expect(runStatusText(null)).toBe(SOURCE_EMPTY)
    expect(runStatusText(undefined)).toBe(SOURCE_EMPTY)
    expect(runStatusText('')).toBe(SOURCE_EMPTY)
  })
})

describe('fmtSourceNumber', () => {
  it('有记录的 0（数字 / 字符串 / -0）显示 0.00', () => {
    expect(fmtSourceNumber(0)).toBe('0.00')
    expect(fmtSourceNumber('0')).toBe('0.00')
    expect(fmtSourceNumber(-0)).toBe('0.00')
  })

  it('null / undefined / 空串显示空值符号', () => {
    expect(fmtSourceNumber(null)).toBe(SOURCE_EMPTY)
    expect(fmtSourceNumber(undefined)).toBe(SOURCE_EMPTY)
    expect(fmtSourceNumber('')).toBe(SOURCE_EMPTY)
    expect(fmtSourceNumber('  ')).toBe(SOURCE_EMPTY)
    expect(SOURCE_EMPTY).toBe('—')
  })

  it('非零数值两位小数千分位；非数值交调用方（返回 null）', () => {
    expect(fmtSourceNumber(1234.5)).toBe('1,234.50')
    expect(fmtSourceNumber('-57700')).toBe('-57,700.00')
    expect(fmtSourceNumber('银行承兑汇票')).toBeNull()
    expect(fmtSourceNumber({ 期初余额: 0 })).toBeNull()
  })

  it('带单位（后端按值绑定反查）：笔数整数千分位、比率百分比、判定是 / 否', () => {
    expect(fmtSourceNumber(3, 'count')).toBe('3')
    expect(fmtSourceNumber('3', 'count')).toBe('3')
    expect(fmtSourceNumber(0, 'count')).toBe('0')
    expect(fmtSourceNumber(12345, 'count')).toBe('12,345')
    expect(fmtSourceNumber(0.0801, 'ratio')).toBe('8.01%')
    expect(fmtSourceNumber(1, 'bool')).toBe('是')
    expect(fmtSourceNumber(false, 'bool')).toBe('否')
    expect(fmtSourceNumber(3, null)).toBe('3.00')  // 无单位仍按金额
    expect(fmtSourceNumber(null, 'count')).toBe(SOURCE_EMPTY)
    expect(fmtSourceNumber('银行承兑汇票', 'count')).toBeNull()
  })
})
