/**
 * D3-2 「预填性质 / 预计账龄」：调用后端 `POST /api/workpapers/{wpId}/d3/estimate-nature-aging`
 * （只填空白：款项性质为空的行按关键字归类，期末账龄全为 0 的行按序时账先进先出预计；标记存 D3-estimate-meta）。
 */
import http from '@/utils/http'

export interface D3EstimateOutcome {
  status: 'estimated' | 'unchanged' | 'skipped' | 'conflict' | 'error'
  natureFilled: number
  agingEstimated: number
  priorAssumed: number
  noLedger: number
  reason?: string
}

function sumValues(box: unknown): number {
  if (!box || typeof box !== 'object') return 0
  return Object.values(box as Record<string, unknown>).reduce<number>((s, v) => s + (Number(v) || 0), 0)
}

export function parseEstimateResponse(res: any): D3EstimateOutcome {
  const data = res?.data?.data ?? res?.data ?? res ?? {}
  const status = ['estimated', 'unchanged', 'skipped', 'conflict'].includes(data?.status) ? data.status : 'error'
  return {
    status,
    natureFilled: sumValues(data?.nature_filled),
    agingEstimated: sumValues(data?.aging_estimated),
    priorAssumed: Number(data?.prior_assumed ?? 0) || 0,
    noLedger: Number(data?.no_ledger_count ?? 0) || 0,
    reason: typeof data?.reason === 'string' ? data.reason : undefined,
  }
}

export function estimatePrompt(o: D3EstimateOutcome): { level: 'success' | 'info' | 'warning' | 'error'; text: string } {
  if (o.status === 'estimated') {
    const extra = [
      o.priorAssumed ? `期初账龄按「1 年以内」假设 ${o.priorAssumed} 行` : '',
      o.noLedger ? `${o.noLedger} 行序时账里没有该单位，按期初余额顺延` : '',
    ].filter(Boolean).join('；')
    return { level: 'success', text: `已预填款项性质 ${o.natureFilled} 行、预计账龄 ${o.agingEstimated} 行${extra ? `（${extra}）` : ''}，请复核后再出具` }
  }
  if (o.status === 'unchanged' || o.status === 'skipped') return { level: 'info', text: o.reason || '没有可预填的行' }
  if (o.status === 'conflict') return { level: 'warning', text: o.reason || '明细表刚被修改，请刷新后重试' }
  return { level: 'error', text: o.reason || '预填失败' }
}

export async function estimateNatureAging(wpId: string): Promise<D3EstimateOutcome> {
  try {
    return parseEstimateResponse(await http.post(`/api/workpapers/${wpId}/d3/estimate-nature-aging`, null, {
      _silent: true,
    } as any))
  } catch (e: any) {
    const msg = e?.response?.data?.message ?? e?.response?.data?.detail
    return { status: 'error', natureFilled: 0, agingEstimated: 0, priorAssumed: 0, noLedger: 0,
      reason: typeof msg === 'string' ? msg : '预填失败，请稍后重试' }
  }
}
