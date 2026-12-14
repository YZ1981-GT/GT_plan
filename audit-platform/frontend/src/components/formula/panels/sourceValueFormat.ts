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

/** 运行状态（值来源 / 推送 / 报表生成 / 刷新任务各运行表的 status 取值）→ 中文 */
const RUN_STATUS_TEXT: Record<string, string> = {
  succeeded: '成功', completed: '完成', failed: '失败', running: '进行中', queued: '排队中', pending: '等待',
  partially_failed: '部分失败', partial: '部分成功', cancelled: '已取消', skipped: '跳过', stale: '已过期',
}

/** 运行状态显示文字：已知取值译成中文；未知取值原样回落；空 → 「—」 */
export function runStatusText(status: string | null | undefined): string {
  if (!status) return SOURCE_EMPTY
  return RUN_STATUS_TEXT[status] ?? status
}
