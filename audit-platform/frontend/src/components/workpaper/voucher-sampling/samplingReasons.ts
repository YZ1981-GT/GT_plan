/**
 * 抽凭样本「选取原因」代码 → 中文（spec voucher-sampling-subject-rules R3.2）。
 *
 * 后端 `voucher_sampling_plan` 在每笔样本上记 `why`，行元数据 `_gt.why` 同值；
 * 一键抽凭预检样本表与抽凭表「来源」列（VoucherRowMetaCell）共用这一份。
 */
export const SAMPLE_REASON_LABELS: Readonly<Record<string, string>> = {
  key: '关键项目',
  mus: 'MUS 命中',
  random: '随机',
  cutoff: '截止窗口',
  full: '全查',
  walkthrough: '穿行',
}

/** 未登记的代码原样返回，空值返回空串。 */
export function sampleReasonLabel(code: unknown): string {
  const text = code == null ? '' : String(code).trim()
  return SAMPLE_REASON_LABELS[text] ?? text
}
