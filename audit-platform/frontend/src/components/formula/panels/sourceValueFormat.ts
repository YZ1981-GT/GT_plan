/**
 * 值来源面板（FormulaHubPanel 底稿来源列表 / FormulaValueSourcePanel 下钻）的金额显示：
 * 有记录的 0 显示 0.00（与公式中心「计算值」列同口径：记了 0 ≠ 没有值），null / undefined / 空串显示「—」。
 */
import { fmtAmount } from '@/utils/formatters'

export const SOURCE_EMPTY = '—'

/** 标量值：数值 → 两位小数千分位（0 → 0.00，-0 归一为 0.00）；空 → 「—」；非数值返回 null 交调用方处理 */
export function fmtSourceNumber(value: unknown): string | null {
  if (value == null || (typeof value === 'string' && value.trim() === '')) return SOURCE_EMPTY
  if (typeof value === 'object') return null
  const n = Number(value)
  if (!Number.isFinite(n)) return null
  return fmtAmount(n === 0 ? 0 : n, 2, true)
}
