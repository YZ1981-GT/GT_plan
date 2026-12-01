/**
 * 公式来源信封的展示格式化（spec formula-explainability-and-operability-closure R1）。
 *
 * 报表（`ReportProvenanceTooltip`）与附注（`CellTraceDialog`）读的是**同一个**后端契约
 * （`formula_provenance.redact_final_provenance` 的输出：`FinalValueProvenanceV1`），所以展示
 * 逻辑收在这里一份 —— 两处各写一份格式化必然漂移（memory 铁律：同一判据写两份，改一处时守卫照绿）。
 *
 * 后端早已保存 `error_code`、运行 `error_summary` 和逐项取数输入，改造前两处界面一条都不渲染：
 * 用户看到的只有「失败」两个字，过期只说「定义或计算版本已变化」。
 */

/** 一次实际取数的记录（后端 `InputAtom`）。 */
export interface ProvenanceInput {
  kind?: string
  key?: string
  value?: unknown
  source_ref?: string | null
}

/** 一次不可变的公式计算尝试（后端 `ProvenanceEnvelopeV1`）。 */
export interface ProvenanceAttempt {
  calculation_status?: string
  calculated_value?: unknown
  computed_at?: string | null
  definition_ref?: { kind?: string; id?: string }
  definition_version?: number
  definition_layer?: string
  input_count?: number
  inputs_truncated?: boolean
  input_digest?: string
  /** 稳定错误码：失败 / 跳过时后端必写（`ProvenanceEnvelopeV1` 的 model_validator 保证） */
  error_code?: string | null
  inputs?: ProvenanceInput[]
}

/** 最终值来源（后端 `FinalValueProvenanceV1`）。 */
export interface FinalValueProvenance {
  value_state?: string
  calculation_applied?: boolean
  applied_attempt?: ProvenanceAttempt | null
  last_calculation?: ProvenanceAttempt | null
}

export interface ProvenanceInputRow {
  label: string
  value: string
  sourceRef: string
}

export const CALCULATION_SUCCEEDED = 'succeeded'
export const CALCULATION_FAILED = 'failed'

/** 逐项输入的展示上限：tooltip / 弹窗放得下的条数（后端另有 200 的截断上限）。 */
export const INPUT_DISPLAY_LIMIT = 12

export const VALUE_STATE_LABELS: Record<string, string> = {
  auto: '自动计算并已采用',
  manual: '人工填写',
  locked: '已锁定',
  kept: '保留旧值',
  pending_confirm: '等待确认，尚未采用',
  failed: '计算失败，保留旧值',
}

/** 最终值状态中文；未知状态原样显示（不吞掉后端新增的状态）。 */
export function valueStateLabel(
  provenance: FinalValueProvenance | null | undefined,
  fallback = '暂无状态',
): string {
  const state = provenance?.value_state
  if (!state) return fallback
  return VALUE_STATE_LABELS[state] || state
}

/**
 * 这一格算失败 / 跳过时的稳定错误码（R1.1）。
 *
 * 成功或没有计算记录时返回空串，调用方据此不渲染该行；失败而后端没给码时显式说「未记录错误码」
 * —— 留空白会让用户以为界面坏了。
 */
export function attemptErrorCode(attempt: ProvenanceAttempt | null | undefined): string {
  if (!attempt || attempt.calculation_status === CALCULATION_SUCCEEDED) return ''
  return attempt.error_code || '未记录错误码'
}

/**
 * 运行级错误摘要（R1.2）。与单格 `error_code` 分开展示：前者说明"这次运行整体出了什么事"，
 * 后者说明"这一格为什么没算出来"，二者不是同一层。
 *
 * `failedCount` 的来源字段按域不同（报表 `run.failed_rows`、附注 `formula_run.failed_count`），
 * 由调用方映射后传入，这里只负责文案。
 */
export function runErrorText(
  run: { errorSummary?: string | null; failedCount?: number | null } | null | undefined,
  unit = '行',
): string {
  if (!run?.errorSummary) return ''
  const failed = typeof run.failedCount === 'number' && run.failedCount > 0
    ? `（本次 ${run.failedCount} ${unit}失败）` : ''
  return `${run.errorSummary}${failed}`
}

/** 逐项取数明细（R1.3）：最多 `limit` 项；空值显示「空」而不是空白。 */
export function provenanceInputRows(
  attempt: ProvenanceAttempt | null | undefined,
  limit: number = INPUT_DISPLAY_LIMIT,
): ProvenanceInputRow[] {
  const items = attempt?.inputs
  if (!Array.isArray(items) || !items.length) return []
  return items.slice(0, limit).map((item) => ({
    label: [item.kind, item.key].filter(Boolean).join(' · ') || '未命名来源',
    value: item.value == null ? '空' : String(item.value),
    sourceRef: item.source_ref || '',
  }))
}

/** 未展示的输入项数：后端截断与本地截断都算在内。 */
export function hiddenInputCount(
  attempt: ProvenanceAttempt | null | undefined,
  shownCount: number,
): number {
  if (!attempt) return 0
  const total = attempt.input_count ?? shownCount
  return Math.max(0, total - shownCount)
}

/** 输入摘要一行：条数 + 是否截断 + digest 前 12 位。 */
export function inputSummaryText(
  attempt: ProvenanceAttempt | null | undefined,
  empty = '暂无',
): string {
  if (!attempt) return empty
  const count = attempt.input_count ?? 0
  const truncated = attempt.inputs_truncated ? '，展示已截断' : ''
  const digest = attempt.input_digest ? attempt.input_digest.slice(0, 12) : '—'
  return `${count} 项${truncated} · 摘要 ${digest}`
}

/**
 * 过期提示文案（R2.5）：带具体类别，不再只说「定义或计算版本已变化」。
 *
 * 类别由后端 `report_freshness.STALE_REASONS` 给出（marked / calc_version / definition_hash /
 * formula_text）；拿不到类别时退回不带类别的提示，不编造原因。
 */
export function staleText(
  stale: boolean | undefined,
  reasonLabel?: string | null,
  reasonCode?: string | null,
): string {
  if (!stale) return ''
  const label = reasonLabel || reasonCode
  return label ? `结果已过期：${label}` : '结果已过期'
}
