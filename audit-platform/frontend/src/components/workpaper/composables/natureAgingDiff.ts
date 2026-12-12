/**
 * 审定表「按性质分类合计 vs 按账龄分类合计」差额提示（D3-1 / F1-1 共用）。
 * 差额达到 1 分才提示：明细逐行浮点累加的尾差（如 -7.45e-9）不算不一致；金额按平台金额格式两位小数。
 */
import { fmtAmountUnit } from '@/utils/formatters'

export function natureAgingDiffWarning(diff: number): string | null {
  if (!Number.isFinite(diff) || Math.abs(diff) < 0.005) return null
  const sign = diff > 0 ? '+' : ''
  return `性质分类合计≠账龄分类合计，差额：${sign}${fmtAmountUnit(diff)}元`
}
