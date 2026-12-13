/**
 * 值来源面板金额显示：有记录的 0 显示 0.00，空值显示「—」（与公式中心「计算值」列同口径）。
 */
import { describe, it, expect } from 'vitest'
import { fmtSourceNumber, SOURCE_EMPTY } from '../sourceValueFormat'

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
})
