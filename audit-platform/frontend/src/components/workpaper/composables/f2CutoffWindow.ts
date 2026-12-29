/**
 * F2 存货截止的主窗换算（spec cutoff-panel-params-persistence ADR-6 / R3.2 / R3.3）。
 *
 * 账→单（voucher_to_source）主窗是截止日前，对照窗最多 2 天；
 * 单→账（source_to_voucher）主窗是截止日后，对照窗最多 2 天。
 * symmetric 前后取较大的天数。面板上看到的天数是换算后的，写回 meta 要反算。
 */

export interface F2WindowMeta {
  sampleDaysBefore?: string
  sampleDaysAfter?: string
  sampleWindowMode?: string
}

export interface F2WindowReverse {
  sampleDaysBefore?: string
  sampleDaysAfter?: string
  sampleWindowMode?: string
  /** 对照窗被改到大于 2 天，已改成对称窗口 */
  switchedToSymmetric: boolean
}

export function f2SamplingDays(meta: F2WindowMeta, trace: string): { daysBefore: number; daysAfter: number } {
  const before = Number(meta.sampleDaysBefore) || 5
  const after = Number(meta.sampleDaysAfter) || 5
  if ((meta.sampleWindowMode || 'primary') === 'symmetric') {
    const n = Math.max(before, after)
    return { daysBefore: n, daysAfter: n }
  }
  // 账→单侧重截止日前；单→账侧重截止日后。对照窗留不超过 2 天。
  if (trace === 'voucher_to_source') {
    return { daysBefore: before, daysAfter: Math.min(after, 2) }
  }
  return { daysBefore: Math.min(before, 2), daysAfter: after }
}

/** 面板报告的是换算后的天数。主窗一侧写回原字段；对照窗只有改到大于 2 天才写回并改成对称。 */
export function reverseF2Window(
  reported: { daysBefore: number; daysAfter: number },
  meta: F2WindowMeta,
  trace: string,
): F2WindowReverse {
  if ((meta.sampleWindowMode || 'primary') === 'symmetric') {
    return {
      sampleDaysBefore: String(reported.daysBefore),
      sampleDaysAfter: String(reported.daysAfter),
      sampleWindowMode: 'symmetric',
      switchedToSymmetric: false,
    }
  }
  const controlIsAfter = trace === 'voucher_to_source'
  const controlDays = controlIsAfter ? reported.daysAfter : reported.daysBefore
  if (controlDays > 2) {
    return {
      sampleDaysBefore: String(reported.daysBefore),
      sampleDaysAfter: String(reported.daysAfter),
      sampleWindowMode: 'symmetric',
      switchedToSymmetric: true,
    }
  }
  if (controlIsAfter) {
    return { sampleDaysBefore: String(reported.daysBefore), switchedToSymmetric: false }
  }
  return { sampleDaysAfter: String(reported.daysAfter), switchedToSymmetric: false }
}
