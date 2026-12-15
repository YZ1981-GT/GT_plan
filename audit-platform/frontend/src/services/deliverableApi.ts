import { api } from '@/services/apiProxy'
import { deliverables, wordExports, trioDeliverables } from '@/services/apiPaths/report'

export interface DeliverableItem {
  task_id: string
  project_id: string
  doc_type: string
  status: string
  file_name: string | null
  version_no: number
  file_size: number | null
  exporter_name: string | null
  exported_at: string | null
  template_type: string | null
  selected_sections: string[] | null
  /**
   * 能力标志（spec deliverable-lineage-wiring-and-writeback-closure 需求 6.5）。
   * 单一真源在后端 `app/services/deliverable_capabilities.py`，经列表 DTO 下发。
   * 🔴 前端**不得**再写一份 doc_type 白名单 —— 双真源改一处另一处不红。
   * 兼容旧后端：字段缺失时按 false 处理（入口隐藏，比误显示更安全）。
   */
  supports_writeback?: boolean
  supports_section_refresh?: boolean
  /** 溯源能力（US-8）：财务报表恒 false，面板不请求 /section-states、改显说明文案。 */
  supports_lineage?: boolean
  /**
   * 报表差异告警（需求 10.3）：列表行即可见「数字与按试算表重算不一致」。
   * 判定由后端 `should_block_confirm` 唯一入口给出 —— 前端**不得**自己写
   * `if (drift_report)`（`{"diffs": []}` 是非空对象但表示已比对且一致）。
   */
  drift_blocked?: boolean
  drift_reason?: string | null
}

export interface DeliverableListResponse {
  items: DeliverableItem[]
  grouped: Record<string, DeliverableItem[]>
}

/** 报表差异检测的单条差异（后端 financial_report_drift_service.compare_cells 产出） */
export interface DeliverableDriftDiff {
  row_code: string
  row_name: string
  sheet: string
  period: 'current' | 'prior'
  coord: string
  file_value: string
  expected_value: string
  diff: string
  /** 该格在被编辑的上一版是否就已不一致；无基线可比时该字段不存在 */
  pre_existing?: boolean
}

export interface DeliverableDriftReport {
  diffs?: DeliverableDriftDiff[]
  checked?: number
  variant?: string
  stale?: boolean
  /** upstream_changed / pre_existing / manual_edit / unknown */
  attribution?: string
  baseline_version_no?: number
  pre_existing_count?: number
  introduced_count?: number
  /** 检测不可用（映射配置损坏）时才有 */
  unavailable?: string
}

export interface DeliverableVersion {
  id: string
  word_export_task_id: string
  version_no: number
  file_path: string | null
  html_path: string | null
  file_size: number | null
  created_by: string
  created_at: string | null
  selected_sections: string[] | null
  created_via: string | null
  /**
   * 溯源展示字段（spec deliverable-lineage-wiring-and-writeback-closure 需求 11.1/11.2/10.3）。
   * 全部由后端派生下发；`is_stale` 是**三态**（null = 未知，不得当 false 显示成"最新"）。
   * 兼容旧后端：字段缺失时按 undefined 处理。
   */
  edited_by?: string | null
  edited_at?: string | null
  edited_by_name?: string | null
  /** OO 编辑会话打开时的底版版本号（spec deliverable-writeback-and-online-edit-integrity §3.5） */
  base_version_no?: number | null
  /** 本版因陈旧底版覆盖掉的版本号；非空 ⇒ 编辑期间有人刷新 / 再生成，本版以旧内容为底 */
  overwrote_versions?: number[] | null
  bound_tb_hash?: string | null
  is_stale?: boolean | null
  drift_report?: DeliverableDriftReport | null
  /** 由后端 should_block_confirm 唯一入口判定，前端不得自己写 `if drift_report` */
  drift_blocked?: boolean
  drift_reason?: string | null
}

export interface ReportBodyRenderResult {
  task_id: string
  version_no: number
  download_url: string
  html_preview: string
  platform_persist_failed: boolean
  report_body_json: Record<string, unknown> | null
  validation_warning: string | null
}

export async function fetchDeliverables(
  projectId: string,
  params?: { doc_type?: string; status?: string; keyword?: string },
): Promise<DeliverableListResponse> {
  const qs = new URLSearchParams()
  if (params?.doc_type) qs.set('doc_type', params.doc_type)
  if (params?.status) qs.set('status', params.status)
  if (params?.keyword) qs.set('keyword', params.keyword)
  const suffix = qs.toString() ? `?${qs}` : ''
  return api.get<DeliverableListResponse>(`${deliverables.list(projectId)}${suffix}`)
}

export async function fetchVersionChain(projectId: string, taskId: string): Promise<DeliverableVersion[]> {
  return api.get<DeliverableVersion[]>(deliverables.versions(projectId, taskId))
}

export async function renderReportBody(
  projectId: string,
  body: {
    year: number
    opinion_type: string
    company_type?: string
    is_pie?: boolean
    include_emphasis?: boolean
    selected_sections?: string[]
  },
): Promise<ReportBodyRenderResult> {
  return api.post<ReportBodyRenderResult>(deliverables.renderReportBody(projectId), body)
}

// ─── 报告正文两阶段生成（preview → OPT 弹窗 → confirm，§11/§13.1） ───────────

/** preview 请求体 */
export interface ReportBodyPreviewRequest {
  year: number
  opinion_type: string
  /** 企业子类型（type_a..type_d）；留空由后端从项目/fallback 解析 */
  company_subtype?: string | null
  /** 报告详简版，默认 simple */
  template_variant?: string
}

/** preview 返回的单个可选段落（OPT 块） */
export interface OptionalSection {
  section_id: string
  description: string
  /** 段落预览文本（前若干字） */
  preview: string
  /** 默认是否保留（勾选） */
  default_keep: boolean
  /** 所属分组中文标题（报告正文段落 / 补充信息段落） */
  group: string
}

/** preview 响应体 */
export interface ReportBodyPreviewResult {
  preview_session_id: string
  optional_sections: OptionalSection[]
  missing_fields: string[]
  template_version: string
  company_subtype_resolved: string
}

/** confirm 请求体 */
export interface ReportBodyConfirmRequest {
  year: number
  preview_session_id: string
  /** 用户勾选结果：section_id → 是否保留 */
  optional_sections: Record<string, boolean>
}

/** confirm 响应体 */
export interface ReportBodyConfirmResult {
  task_id: string
  version_no: number
  download_url: string
  report_body_json: Record<string, unknown>
  validation_warning: string | null
}

/**
 * 报告正文生成第一步：preview（不落库）。
 * 返回可选段落清单 + 待补充字段，供 OptionalSectionDialog 展示。
 */
export async function previewReportBody(
  projectId: string,
  body: ReportBodyPreviewRequest,
): Promise<ReportBodyPreviewResult> {
  return api.post<ReportBodyPreviewResult>(deliverables.previewReportBody(projectId), body)
}

/**
 * 报告正文生成第二步：confirm（携 preview_session_id + 勾选入库，版本递增）。
 */
export async function confirmReportBody(
  projectId: string,
  body: ReportBodyConfirmRequest,
): Promise<ReportBodyConfirmResult> {
  return api.post<ReportBodyConfirmResult>(deliverables.confirmReportBody(projectId), body)
}

export function deliverableDownloadUrl(projectId: string, taskId: string, versionNo: number): string {
  return deliverables.download(projectId, taskId, versionNo)
}

/** 编制参考版（含内部提示的 with_notes 副本，§13.2）下载 URL。 */
export function deliverableGuidanceDownloadUrl(
  projectId: string,
  taskId: string,
  versionNo: number,
): string {
  return deliverables.guidanceDownload(projectId, taskId, versionNo)
}

export async function renderDisclosureNotes(
  projectId: string,
  body: {
    year: number
    template_type?: string
    selected_sections?: string[]
    /** 导出前一致性闸门：不一致时可知情确认导出 */
    confirm_inconsistent?: boolean
    /** 确认令牌绑定本次展示的勾稽/附注数据版本与所选章节 */
    consistency_token?: string | null
  },
) {
  return api.post<DeliverableExportResponse>(deliverables.renderDisclosureNotes(projectId), body)
}

export async function renderFinancialReports(
  projectId: string,
  body: {
    year: number
    template_type?: string
    report_types?: string[]
    /** audited（审定，默认）| unadjusted（未审） */
    data_mode?: 'audited' | 'unadjusted'
  },
) {
  return api.post<DeliverableExportResponse>(deliverables.renderFinancialReports(projectId), body)
}

/** 附注章节一致性清单项（导出前闸门用，章节级定位 + 回底稿改的入口信息） */
export interface NoteConsistencyItem {
  note_section: string
  section_title: string
  wp_codes?: string[]
  /** wp_code → working_paper.id（后端是对象，不是数组） */
  wp_ids?: Record<string, string>
  wp_sheet?: string | null
}

/** 附注与底稿披露表的一致性结果（导出前闸门） */
export interface NoteConsistency {
  /** 用户是否已显式确认带不一致导出 */
  confirmed: boolean
  /** 从未从底稿同步过的章节 */
  never_synced: NoteConsistencyItem[]
  /** 底稿已更新、附注陈旧未重新同步的章节 */
  stale: NoteConsistencyItem[]
  d1_findings?: D1NoteConsistencyFinding[]
  confirmation_token?: string | null
  snapshot_digest?: string | null
}

/** D1 应收票据主表与计提方法分类表差额/缺数项 */
export interface D1NoteConsistencyFinding {
  note_section: string | null
  period: string
  main_table: string
  category_table: string
  metric: string
  main_amount: string | null
  category_amount: string | null
  difference: string | null
  status: 'difference' | 'unknown' | string
  reason?: string | null
  /** 同期对照组；主表 vs 分类表为空 */
  comparison?: 'tb_vs_category' | 'd1_1_vs_main' | null
}

export interface DeliverableExportResponse {
  /** 需确认（requires_confirmation=true）时为空 */
  task_id: string | null
  version_no: number | null
  download_url: string | null
  platform_persist_failed: boolean
  file_name: string | null
  /** 导出提醒（不阻断导出）：报表不平衡 / 合计不一致 / 附注残留占位等，中文 */
  warnings?: string[]
  /** 导出前一致性闸门命中：附注与底稿不一致且未确认，前端应弹确认框、不建版本 */
  requires_confirmation?: boolean
  /** 一致性清单（requires_confirmation 时含待确认章节；成功时 confirmed 标记是否带不一致导出） */
  consistency?: NoteConsistency | null
}

export interface CompletenessResult {
  passed: boolean
  missing_doc_types: string[]
  missing_financial_reports: string[]
  has_confirmed: boolean
  trio_consistent: boolean
  trio_message: string | null
  /**
   * 三件套各自绑定的 tb_hash（需求 11.3 三列对照）。
   * 键为 doc_type，值为完整 hash 或 null（该类尚未生成 / 无绑定）。
   * 兼容旧后端：字段缺失时按空处理。
   */
  trio_tb_hashes?: Record<string, string | null>
  /** 与多数不同的 doc_type（需求 11.4：给「重新生成这一类」入口） */
  trio_lagging?: string[]
  trio_majority_tb_hash?: string | null
  /** 不一致但无法判定滞后方（各类绑定互不相同）⇒ 建议三类一并重新生成 */
  trio_ambiguous?: boolean
  warnings: string[]
}

export async function fetchCompleteness(
  projectId: string,
  year: number,
): Promise<CompletenessResult> {
  return api.get<CompletenessResult>(deliverables.completeness(projectId, year))
}

export async function submitApproval(projectId: string, taskId: string) {
  return api.post(deliverables.submitApproval(projectId, taskId), {})
}

export async function approveDeliverable(projectId: string, taskId: string, year: number) {
  return api.post(deliverables.approve(projectId, taskId, year), {})
}

export async function rejectDeliverable(projectId: string, taskId: string, reason: string) {
  return api.post(deliverables.reject(projectId, taskId), { reason })
}

export async function archiveDeliverables(
  projectId: string,
  body: { year: number; force?: boolean },
) {
  return api.post<{ archived_count: number }>(deliverables.archive(projectId), body)
}

export async function createPackage(projectId: string, body: { year: number; ignore_incomplete?: boolean }) {
  return api.post<{ job_id: string; warnings: string[] }>(deliverables.packageDownload(projectId), body)
}

export function packageFileUrl(projectId: string, jobId: string) {
  return deliverables.packageFile(projectId, jobId)
}

export async function fetchOnlyOfficeHealth(projectId: string) {
  return api.get<{ available: boolean; enabled: boolean; message?: string }>(
    deliverables.onlyofficeHealth(projectId),
  )
}

export async function fetchOnlyOfficeConfig(
  projectId: string,
  taskId: string,
  versionNo: number,
  year: number,
) {
  return api.get<{ config: Record<string, unknown>; token: string; mode: string; documentType: string }>(
    deliverables.onlyofficeConfig(projectId, taskId, versionNo, year),
  )
}

export async function deleteDeliverable(projectId: string, taskId: string) {
  return api.delete<{ message: string }>(`/api/projects/${projectId}/deliverables/${taskId}`)
}

// ─── 一键生成全套（job_type=full_deliverables，audit-report-template-integration §14） ──

/** ExportJob 明细项 */
export interface ExportJobItem {
  id: string
  job_id: string
  word_export_task_id: string | null
  status: string
  error_message: string | null
  finished_at: string | null
}

/** ExportJob 响应（含进度 + payload metadata：kam_warning / resolved_optional_sections） */
export interface ExportJobResult {
  id: string
  project_id: string
  job_type: string
  status: string
  payload: Record<string, unknown> | null
  progress_total: number
  progress_done: number
  failed_count: number
  initiated_by: string
  created_at: string | null
  updated_at: string | null
  items: ExportJobItem[]
}

/** 一键生成全套请求体 */
export interface FullDeliverablesRequest {
  year: number
  template_variant?: string
  steps?: string[]
  optional_sections?: Record<string, boolean> | null
  /** 附注与底稿不一致时，用户确认后带 true 重发（导出前一致性闸门，与「生成附注」同义） */
  confirm_inconsistent?: boolean
}

/**
 * 创建「一键生成全套」后台任务（同步执行：审定报表 → 未审报表 → 附注 → 报告正文）。
 * 返回 ExportJob（含进度与明细），前端据 job_id 轮询 fetchExportJob。
 * 附注与底稿不一致且未带 confirm_inconsistent ⇒ 409 notes_inconsistent（不建任务）。
 * 调用方自管提示（确认框 / 失败原因），故静默全局拦截器：否则 409 先弹一次通用提示，
 * 5xx 还会把整套生成自动重跑两次。
 */
export async function createFullDeliverables(
  projectId: string,
  body: FullDeliverablesRequest,
): Promise<ExportJobResult> {
  return api.post<ExportJobResult>(wordExports.fullDeliverables(projectId), body, { _silent: true } as any)
}

/** 轮询全套生成任务进度。 */
export async function fetchExportJob(
  projectId: string,
  jobId: string,
): Promise<ExportJobResult> {
  return api.get<ExportJobResult>(wordExports.jobStatus(projectId, jobId))
}

// ─── 章节状态（溯源锚点是否已写入的唯一判据，需求 6.4）────────────────────

export interface DeliverableSectionStateItem {
  section_code: string
  source_snapshot_hash: string | null
  is_stale: boolean
  last_writeback_baseline_hash: string | null
  anchor_name: string | null
  rendered_block_hash?: string | null
  block_locate_mode?: string | null
  version_no: number | null
}

/**
 * 拉取出品物章节状态列表。
 *
 * `sections` 为空数组即「该出品物无锚点」——这是判定「旧版本出品物、
 * 溯源不可用」的**唯一判据**（不可由前端按 doc_type 猜测）。
 */
export async function fetchSectionStates(projectId: string, taskId: string) {
  return api.get<{ sections: DeliverableSectionStateItem[] }>(
    `/api/projects/${projectId}/deliverables/${taskId}/section-states`,
  )
}


// ─── 三件套正式出具：重试与尝试历史（chain-closure-phase4-deliverable-center-trio Task 11） ──

/** 三件套步骤键（后端 TRIO_STEPS 固定顺序） */
export type TrioStepKey = 'financial_report' | 'disclosure_notes' | 'audit_report'

/** 三件套步骤中文名映射 */
export const TRIO_STEP_LABEL: Record<TrioStepKey, string> = {
  financial_report: '审定财务报表',
  disclosure_notes: '报表附注',
  audit_report: '审计报告正文',
}

/** 三件套单次尝试记录（append-only） */
export interface TrioJobAttempt {
  id: string
  job_id: string
  item_id: string
  attempt_no: number
  status: 'running' | 'succeeded' | 'failed'
  started_at: string | null
  finished_at: string | null
  snapshot_id: string | null
  error_type: string | null
  error_message: string | null
  diagnostic_detail: string | null
  file_path: string | null
  file_size: number | null
  file_sha256: string | null
  version_id: string | null
  created_by: string | null
}

/** 三件套 job item（带状态投影） */
export interface TrioJobItem {
  id: string
  job_id: string
  step_key: TrioStepKey
  sequence: number
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'blocked' | 'skipped'
  attempt_count: number
  last_attempt_id: string | null
  error_message: string | null
  snapshot_id: string | null
  finished_at: string | null
}

/** 三件套 job（顶层聚合） */
export interface TrioJob {
  id: string
  project_id: string
  year: number
  kind: 'deliverable_trio'
  status: 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'blocked'
  snapshot_id: string | null
  trio_total: number
  trio_succeeded: number
  created_by: string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
  items: TrioJobItem[]
}

/** 重试三件套失败项 */
export async function retryTrioJob(
  projectId: string,
  jobId: string,
): Promise<TrioJob> {
  return api.post<TrioJob>(trioDeliverables.retry(projectId, jobId), {})
}

/** 获取三件套 item 的所有尝试记录 */
export async function getTrioItemAttempts(
  projectId: string,
  itemId: string,
): Promise<TrioJobAttempt[]> {
  const result = await api.get<{ attempts: TrioJobAttempt[] }>(
    trioDeliverables.itemAttempts(projectId, itemId),
  )
  return result.attempts ?? []
}

/** 查询三件套就绪状态 */
export async function checkTrioReadiness(
  projectId: string,
  year: number,
): Promise<Record<string, unknown>> {
  return api.get(trioDeliverables.readiness(projectId), { params: { year } })
}

/** 创建三件套后的轻量回执；完整详情通过 getTrioJob 读取。 */
export interface TrioCreateResult {
  job_id: string
  status: TrioJob['status']
  trio_succeeded: number
  trio_total: number
  outcomes: Array<{ step: TrioStepKey; succeeded: boolean; error_message: string | null }>
}

/** 创建三件套出具任务。后端年度是 query 参数，不在请求体。 */
export async function createTrioJob(
  projectId: string,
  year: number,
): Promise<TrioCreateResult> {
  return api.post<TrioCreateResult>(
    trioDeliverables.create(projectId), {}, { params: { year }, _silent: true } as any,
  )
}

/** 查询三件套 job 详情 */
export async function getTrioJob(
  projectId: string,
  jobId: string,
): Promise<TrioJob> {
  return api.get<TrioJob>(trioDeliverables.jobDetail(projectId, jobId))
}

/** 获取三件套 item 下载链接（用于 window.open 或 <a> 标签） */
export function downloadTrioItemUrl(
  projectId: string,
  itemId: string,
): string {
  return trioDeliverables.itemDownload(projectId, itemId)
}

/** 查询三件套出具历史 */
export async function getTrioHistory(
  projectId: string,
  year: number,
): Promise<TrioJob[]> {
  const result = await api.get<{ jobs: TrioJob[] }>(
    trioDeliverables.history(projectId), { params: { year } },
  )
  return result.jobs ?? []
}
