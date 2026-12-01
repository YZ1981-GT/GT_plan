"""第一阶段MVP报表：Pydantic Schema 定义

覆盖所有报表模块 API 请求/响应模型：
- 报表生成 (ReportGenerateRequest, ReportRow, ReportDrilldown)
- 现金流量表工作底稿 (CFSWorksheetData, CFSAdjustmentCreate, CFSReconciliation)
- 附注 (DisclosureNoteTree, DisclosureNoteDetail, NoteValidationFinding)
- 审计报告 (AuditReportGenerate, AuditReportParagraph)
- PDF导出 (ExportTaskCreate, ExportTaskStatus)
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.report_models import (
    CashFlowCategory,
    CompanyType,
    ContentType,
    ExportTaskStatus,
    ExportTaskType,
    FinancialReportType,
    NoteStatus,
    OpinionType,
    ReportStatus,
    SourceTemplate,
)


# ===================================================================
# 1. 报表生成 (Report)
# ===================================================================


class ReportGenerateRequest(BaseModel):
    """生成报表请求"""
    project_id: UUID
    year: int


class ReportRow(BaseModel):
    """报表行数据"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    row_code: str
    row_name: str | None = None
    current_period_amount: Decimal | None = None
    prior_period_amount: Decimal | None = None
    indent_level: int = 0
    is_total_row: bool = False
    formula_used: str | None = None
    source_accounts: dict | list | None = None
    # 逐行新鲜度（services/report_freshness.row_status；报表视图显式给值，不从 ORM 原始 is_stale 列读）：
    # 已标过期 / 计算版本不是当前版本（存量行判过期，D13-A）/ 生成时公式与当前生效公式不同；计算失败与口径留空两种原因
    is_stale: bool = False
    calc_error: str | None = None
    blank_reason: str | None = None
    # R2：过期原因稳定码与中文（``report_freshness.STALE_REASONS``）；未过期为 None。
    # 🔴 schema 不声明 = pydantic 直接丢弃 —— 路由已把整个 row_status 展开进 dict，
    # 少这两行就会出现「视图只说已过期、tooltip 却能说出原因」的不一致。
    stale_reason: str | None = None
    stale_reason_label: str | None = None


class ReportResponse(BaseModel):
    """报表响应"""
    report_type: FinancialReportType
    year: int
    rows: list[ReportRow] = []
    is_balanced: bool = True
    balance_check_message: str | None = None


class ReportDrilldownAccount(BaseModel):
    """穿透查询 — 贡献科目"""
    account_code: str
    account_name: str | None = None
    amount: Decimal | None = None


class ReportDrilldown(BaseModel):
    """报表行穿透查询结果"""
    row_code: str
    row_name: str | None = None
    formula: str | None = None
    current_period_amount: Decimal | None = None
    contributing_accounts: list[ReportDrilldownAccount] = []


class ConsistencyCheckResult(BaseModel):
    """跨报表一致性校验结果"""
    check_name: str
    passed: bool
    expected_value: Decimal | None = None
    actual_value: Decimal | None = None
    difference: Decimal | None = None


class ReportConsistencyResponse(BaseModel):
    """跨报表一致性校验响应"""
    all_passed: bool
    checks: list[ConsistencyCheckResult] = []


# ===================================================================
# 2. 报表格式配置 (ReportConfig)
# ===================================================================


class ReportConfigRow(BaseModel):
    """报表配置行"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    report_type: FinancialReportType
    row_number: int
    row_code: str
    row_name: str
    indent_level: int = 0
    formula: str | None = None
    # 🔴 分类/说明/来源必须随行下发：此前响应模型只有 formula，
    # 导致 report_config 里已有的 formula_category 前端永远收不到 ⇒ 公式看板
    # 满屏「未分类」，前端只能自己客户端兜底补 auto_calc（改一处数据看不出效果）。
    formula_category: str | None = None
    formula_description: str | None = None
    formula_source: str | None = None
    # V179: 调整列净额公式
    aje_formula: str | None = None
    rje_formula: str | None = None
    applicable_standard: str
    is_total_row: bool = False
    parent_row_code: str | None = None
    # V199 formula-global-settings-sync：修改公式须带 expected_version = 本字段（CAS）；
    # 项目行另有基线来源与是否暂缓固定（层级标签）。
    formula_version: int = 1
    pinned: bool = False
    base_origin: str | None = None


class ReportConfigCloneRequest(BaseModel):
    """克隆报表配置请求。

    ``mode``：
      * ``sync``（**默认**）—— 幂等落入「有公式的行」，已存在则跳过
        （``overwrite=true`` 时覆盖）。公式管理中心的「把报表预设落入项目」走这一档。
      * ``strict``（legacy，需显式指定）—— 一次性全量克隆（含无公式的结构行）；
        项目级已存在则 400。仅为兼容历史调用方保留。

    🔴 默认值从 ``strict`` 改为 ``sync``：默认档应当是可重复执行、不炸的那个。
    strict 二次调用直接 400，且会把无公式的结构行一并复制（取数层不看这些行）。
    """

    project_id: UUID
    applicable_standard: str | None = "enterprise"
    mode: Literal["strict", "sync"] = "sync"
    overwrite: bool = False


# ===================================================================
# 3. 现金流量表工作底稿 (CFS Worksheet)
# ===================================================================


class CFSWorksheetRow(BaseModel):
    """工作底稿行"""
    account_code: str
    account_name: str | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    period_change: Decimal | None = None
    allocated_amount: Decimal | None = None
    unallocated_amount: Decimal | None = None


class CFSWorksheetData(BaseModel):
    """工作底稿数据"""
    project_id: UUID
    year: int
    rows: list[CFSWorksheetRow] = []
    is_balanced: bool = False


class CFSAdjustmentCreate(BaseModel):
    """创建CFS调整分录"""
    year: int
    description: str | None = None
    debit_account: str
    credit_account: str
    amount: Decimal
    cash_flow_category: CashFlowCategory | None = None
    cash_flow_line_item: str | None = None


class CFSAdjustmentUpdate(BaseModel):
    """修改CFS调整分录"""
    description: str | None = None
    debit_account: str | None = None
    credit_account: str | None = None
    amount: Decimal | None = None
    cash_flow_category: CashFlowCategory | None = None
    cash_flow_line_item: str | None = None


class CFSAdjustmentResponse(BaseModel):
    """CFS调整分录响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    adjustment_no: str
    description: str | None = None
    debit_account: str
    credit_account: str
    amount: Decimal
    cash_flow_category: CashFlowCategory | None = None
    cash_flow_line_item: str | None = None
    is_auto_generated: bool = False
    created_at: datetime | None = None


class CFSReconciliationRow(BaseModel):
    """平衡状态行"""
    account_code: str
    account_name: str | None = None
    period_change: Decimal | None = None
    allocated_total: Decimal | None = None
    unallocated: Decimal | None = None


class CFSReconciliation(BaseModel):
    """工作底稿平衡状态"""
    rows: list[CFSReconciliationRow] = []
    all_balanced: bool = False


class CFSCashReconciliation(BaseModel):
    """现金勾稽校验"""
    net_increase: Decimal | None = None
    closing_cash: Decimal | None = None
    opening_cash: Decimal | None = None
    expected_increase: Decimal | None = None
    is_reconciled: bool = False
    difference: Decimal | None = None


# ===================================================================
# 4. 附注 (Disclosure Notes)
# ===================================================================


class DisclosureNoteTreeNode(BaseModel):
    """附注目录树节点"""
    note_section: str
    section_title: str
    account_name: str | None = None
    content_type: ContentType | None = None
    status: NoteStatus = NoteStatus.draft
    sort_order: int | None = None
    children: list[DisclosureNoteTreeNode] = []


class DisclosureNoteTree(BaseModel):
    """附注目录树"""
    project_id: UUID
    year: int
    nodes: list[DisclosureNoteTreeNode] = []


class DisclosureNoteDetail(BaseModel):
    """附注章节详情"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    note_section: str
    section_title: str
    account_name: str | None = None
    content_type: ContentType | None = None
    table_data: dict | None = None
    text_content: str | None = None
    guidance_text: str | None = None
    source_template: SourceTemplate | None = None
    status: NoteStatus = NoteStatus.draft
    sort_order: int | None = None
    updated_at: datetime | None = None
    # workpaper-html-renderer Task 10.3: 同步标记（design §12.1）
    last_sync_source: str | None = None
    last_sync_wp_id: UUID | None = None
    last_sync_at: datetime | None = None
    last_sync_user_id: UUID | None = None
    # 内容摘要（text_content + table_data 的稳定哈希前缀）：详情下发、保存回传，
    # 供调用方做跨会话乐观锁（expected_digest）。
    content_digest: str | None = None


class DisclosureNoteUpdate(BaseModel):
    """更新附注章节"""
    table_data: dict | None = None
    text_content: str | None = None
    guidance_text: str | None = None
    status: NoteStatus | None = None
    # 跨会话 CAS（2026-11-26 穿透复盘 P0）：调用方编辑起点的内容摘要。
    # 缺省 = 不校验（既有自动写入 / AI 写回兼容）；携带时不匹配 → 409 NOTE_CONTENT_CONFLICT。
    expected_digest: str | None = None


class DisclosureNoteGenerateRequest(BaseModel):
    """生成附注请求。defer_formulas 用于“骨架→底稿同步→最终公式”的首次生成编排。"""
    project_id: UUID
    year: int
    template_type: Literal["soe", "listed", "custom"] = "soe"
    defer_formulas: bool = False


# ===================================================================
# 5. 附注校验 (Note Validation)
# ===================================================================


class NoteValidationFinding(BaseModel):
    """校验发现"""
    note_section: str
    table_name: str | None = None
    check_type: str
    severity: str  # error / warning / info
    message: str
    expected_value: Decimal | None = None
    actual_value: Decimal | None = None
    cell_reference: str | None = None


class NoteValidationResponse(BaseModel):
    """校验结果响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    validation_timestamp: datetime
    findings: list[dict] = []
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0


class NoteValidationFindingConfirm(BaseModel):
    """确认校验发现"""
    reason: str


# ===================================================================
# 6. 审计报告 (Audit Report)
# ===================================================================


class AuditReportGenerateRequest(BaseModel):
    """生成审计报告请求"""
    project_id: UUID
    year: int
    opinion_type: OpinionType
    company_type: CompanyType = CompanyType.non_listed


class AuditReportParagraph(BaseModel):
    """审计报告段落"""
    section_name: str
    content: str


class AuditReportResponse(BaseModel):
    """审计报告响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    opinion_type: OpinionType
    company_type: CompanyType
    report_date: date | None = None
    signing_partner: str | None = None
    paragraphs: dict | None = None
    financial_data: dict | None = None
    status: ReportStatus = ReportStatus.draft
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AuditReportStatusUpdate(BaseModel):
    """更新审计报告状态"""
    status: ReportStatus


class AuditReportTemplateResponse(BaseModel):
    """审计报告模板响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    opinion_type: OpinionType
    company_type: CompanyType
    section_name: str
    section_order: int
    template_text: str
    is_required: bool = True


# ===================================================================
# 7. PDF导出 (Export)
# ===================================================================


class ExportTaskCreate(BaseModel):
    """创建导出任务"""
    project_id: UUID
    task_type: ExportTaskType = ExportTaskType.full_archive
    document_type: str | None = None
    password: str | None = None


class ExportTaskStatusResponse(BaseModel):
    """导出任务状态响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    task_type: ExportTaskType
    document_type: str | None = None
    status: ExportTaskStatus
    progress_percentage: int = 0
    file_path: str | None = None
    file_size: int | None = None
    password_protected: bool = False
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_message: str | None = None
    created_at: datetime | None = None


class ExportHistoryResponse(BaseModel):
    """导出历史响应"""
    tasks: list[ExportTaskStatusResponse] = []


# ===================================================================
# S5 来源信封（formula-provenance-envelope）
# ===================================================================


class ReportProvenanceResponse(BaseModel):
    """报表本期最终值来源信封端点响应。"""

    row_code: str
    value_slot: Literal["current"] = "current"
    value: Any = None
    envelope: dict[str, Any] | None = None
    run: dict[str, Any] | None = None
    stale: bool = False
    #: 过期原因稳定码与中文（``report_freshness.STALE_REASONS``）；未过期为 None。
    #: 界面据此区分「定义被改了」「计算逻辑升版了」「只是被标记待重算」—— 这决定用户是去改公式
    #: 还是直接重新生成（spec formula-explainability-and-operability-closure R2）。
    stale_reason: str | None = None
    stale_reason_label: str | None = None
    legacy: bool = False
    computed_by_label: str | None = None
    inputs_redacted: bool = False
