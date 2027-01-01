/** 期后抽凭的日期窗口。

一键抽凭的期后表取资产负债表日次日起 90 天，凭证和本年账放在同一个审计年度里
（`voucher_sampling_batch.POST_WINDOW_DAYS`）。底稿里打开的抽凭引擎必须用同一个窗口，
请求年度仍是审计年度；传次年会被抽取接口拒绝。
*/
export const POST_SAMPLING_DAYS = 90

export interface PostSamplingWindow {
  dateFrom: string
  dateTo: string
}

function iso(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export function postSamplingWindow(
  cutoff: string | null | undefined,
  days = POST_SAMPLING_DAYS,
): PostSamplingWindow | null {
  const day = (cutoff || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return null
  const start = new Date(`${day}T00:00:00`)
  if (Number.isNaN(start.getTime()) || iso(start) !== day) return null
  const from = new Date(start)
  from.setDate(from.getDate() + 1)
  const to = new Date(start)
  to.setDate(to.getDate() + days)
  return { dateFrom: iso(from), dateTo: iso(to) }
}
