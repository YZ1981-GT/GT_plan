"""第一阶段MVP核心：Pydantic Schema 定义

覆盖所有 API 请求/响应模型：
- 项目向导 (BasicInfoSchema, WizardState)
- 科目表 (AccountChartResponse, AccountTreeNode)
- 科目映射 (MappingInput, MappingSuggestion, MappingResult)
- 报表行次映射 (ReportLineMappingResponse, ReferenceCopyResult)
- 数据导入 (ImportProgress, ImportBatchResponse, DuplicateAction)
- 四表穿透 (BalanceFilter, LedgerFilter, BalanceRow, LedgerRow, AuxBalanceRow, AuxLedgerRow)
- 试算表 (TrialBalanceRow, ConsistencyReport)
- 调整分录 (AdjustmentCreate, AdjustmentUpdate, AdjustmentSummary)
- 重要性水平 (MaterialityInput, MaterialityResult, MaterialityOverride)
- 未更正错报 (MisstatementCreate, MisstatementSummary, ThresholdResult)
- 事件总线 (EventPayload)
"""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.audit_platform_models import (
    AccountCategory,
    AccountDirection,
    AccountSource,
    AdjustmentType,
    ImportStatus,
    MappingType,
    ReviewStatus,
)
from app.core.request_actor import current_actor_id as _current_actor_id
from app.schemas._common import AmountDecimal, OptionalAmountDecimal
from app.schemas.consol_context import ConsolContext


# ===================================================================
# 通用 / 分页
# ===================================================================


class PageParams(BaseModel):
    """分页参数"""
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class PageResult(BaseModel):
    """分页结果包装"""
    items: list[Any] = []
    total: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 0


class ValidationMessage(BaseModel):
    """校验消息"""
    field: str
    message: str
    severity: str = "error"  # error | warning


class ValidationResult(BaseModel):
    """校验结果"""
    valid: bool
    messages: list[ValidationMessage] = []


# ===================================================================
# 1. 项目向导 (ProjectWizard)
# ===================================================================


class WizardStep(str, enum.Enum):
    """向导步骤"""
    basic_info = "basic_info"
    account_import = "account_import"
    account_mapping = "account_mapping"
    materiality = "materiality"
    team_assignment = "team_assignment"
    template_set = "template_set"
    confirmation = "confirmation"


class BasicInfoSchema(BaseModel):
    """步骤1 - 基本信息"""
    client_name: str
    audit_year: int
    project_type: str  # annual / special / ipo / internal_control
    accounting_standard: str  # enterprise / small_enterprise / financial / government
    company_code: str = Field(min_length=18, max_length=18)  # 企业代码（统一社会信用代码，18位必填）
    short_name: str = Field(min_length=1, max_length=100)  # 项目简称（必填）
    template_type: str | None = None  # 附注模板类型：soe（国企版）/ listed（上市版）
    company_subtype: str | None = None  # 报告模板类型：type_a/type_b/type_c/type_d（audit-report-template-integration 需求 1.5）
    # 质控业务分类 / 专项场景（trim-generation-plan-followup-optimizations R4）：只在请求里出现时写回项目
    # （旧客户端不发就不动库里的值）；分类只收参考标准登记码，场景只收登记值，其他值 422。
    business_category: str | None = None  # A / A1~A8、B / B1~B6、C；null 或空串 = 未填写
    scenario: str | None = None  # normal / ipo / listed / refinancing / transfer / restructure / fraud_response
    custom_template_id: str | None = None
    custom_template_name: str | None = None
    custom_template_version: str | None = None
    report_scope: str | None = None  # 报表类型：standalone（单户）/ consolidated（合并）
    # 集团架构（consol-tree-three-code-autobuild 需求 1）：所有报表类型都可填写，
    # 企业树由这组字段自动推导。规范化与校验见 app.services.group_links.normalize_group_fields。
    # 「合并类型」字段已移除：合并方式由下级企业的与上级关系自动识别（需求 4），
    # 旧客户端仍发送该键时按 pydantic 默认 extra=ignore 忽略。
    parent_company_name: str | None = None  # 上级企业名称
    parent_company_code: str | None = None  # 上级企业代码（统一社会信用代码，可空）
    relation_to_parent: str | None = None  # 与上级关系：subsidiary（子公司）/ branch（分公司）
    ultimate_company_name: str | None = None  # 最终控制方名称
    ultimate_company_code: str | None = None  # 最终控制方代码（统一社会信用代码，可空）
    # 三码自引用确认只属于本次项目向导合同，随 wizard_state 保存，不写 projects 独立列。
    group_relation_confirmation: Literal["self_top", "self_ultimate"] | None = None
    signing_partner_id: UUID | None = None
    manager_id: UUID | None = None

    @field_validator("company_code", "parent_company_code", "ultimate_company_code", mode="before")
    @classmethod
    def _normalize_uscc_codes(cls, value: Any) -> Any:
        """三码入口统一规范化（R1.2/R2.2）：NFKC → strip → upper；空串归 None。

        放在长度约束之前：带首尾空格 / 全角字符的 18 位代码先规范化再判长度，
        不因空格被拒。None 与非字符串原样返回（None 由字段可空性处理；
        非字符串交给长度约束报「Input should be a valid string」的既有行为）。
        """
        from app.services.uscc_validator import normalize_uscc_input

        if value is None or not isinstance(value, str):
            return value
        return normalize_uscc_input(value)

    @field_validator("business_category", mode="before")
    @classmethod
    def _registered_category(cls, value: Any) -> str | None:
        from app.services.project_classification import normalize_category

        return normalize_category(value)

    @field_validator("scenario", mode="before")
    @classmethod
    def _registered_scenario(cls, value: Any) -> str | None:
        from app.services.project_classification import normalize_scenario

        return None if value is None else normalize_scenario(value)


class TeamMemberAssignment(BaseModel):
    """团队成员分工"""
    user_id: UUID
    role: str
    assigned_cycles: list[str] = []


class TeamAssignmentSchema(BaseModel):
    """步骤5 - 团队分工"""
    members: list[TeamMemberAssignment] = []


class TemplateSetSchema(BaseModel):
    """步骤6 - 底稿模板集"""
    template_set_id: UUID | None = None
    template_set_name: str | None = None


class WizardStepData(BaseModel):
    """单步骤数据"""
    step: WizardStep
    data: dict[str, Any] = {}
    completed: bool = False


class WizardState(BaseModel):
    """向导完整状态"""
    model_config = ConfigDict(from_attributes=True)

    project_id: UUID
    current_step: WizardStep = WizardStep.basic_info
    steps: dict[str, WizardStepData] = {}
    completed: bool = False


class WizardStepSaveResponse(WizardState):
    """保存向导步骤的响应：向导状态 + 给用户看的说明（如集团关系已同步到同企业另一口径项目）。

    notices 只随响应返回，不写入 projects.wizard_state。
    """
    notices: list[str] = []


class ProjectCreateResponse(BaseModel):
    """项目创建响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str | None = None
    client_name: str
    short_name: str | None = None
    company_code: str | None = None
    audit_year: int | None = None
    project_type: str | None = None
    status: str
    template_type: str | None = None
    # audit-report-template-integration 需求 1.5/14.2：企业子类型 type_a/b/c/d 读写往返
    company_subtype: str | None = None
    # 质控业务分类 / 专项场景（R4）：返回 project_classification 解释后的值 —— 迁移前残留在分类列的
    # IPO / refinancing 显示为「分类未填写 + 对应场景」，回填表单再保存即写成规范值
    business_category: str | None = None
    scenario: str = "normal"
    project_classification: dict[str, Any] | None = None
    report_scope: str | None = None
    # 集团架构（consol-tree-three-code-autobuild 需求 1.6）：详情回填与树视图用
    parent_company_name: str | None = None
    parent_company_code: str | None = None
    relation_to_parent: str | None = None
    ultimate_company_name: str | None = None
    ultimate_company_code: str | None = None
    # 派生值（ADR-CTREE-001）：直接消费本项目的合并项目
    parent_project_id: UUID | None = None
    consol_level: int = 1
    # 合并锁定态（Phase 0 consol_lock 列）：子公司被母项目锁定后单体不可改
    # 前端合并项目列表据此显示"🔒 已锁定"标签（Phase 3 需求 4.3）
    consol_lock: bool = False
    created_at: datetime
    # 本次请求产生的说明（仅创建/保存时非空），如「已从同企业的合并项目带入集团关系」
    notices: list[str] = []
    # V212 当前审计阶段与预审截止日（改动走 PUT /api/projects/{id}/audit-phase）
    current_audit_phase: str = "final"
    interim_cutoff_date: date | None = None
    # platform-global-display-settings-closure R4 / AC-05：项目默认金额单位随详情下发
    amount_unit: str | None = None


# ===================================================================
# 2. 科目表 (AccountChart)
# ===================================================================


class AccountChartResponse(BaseModel):
    """科目表记录响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    account_code: str
    account_name: str
    direction: AccountDirection
    level: int
    category: AccountCategory
    parent_code: str | None = None
    source: AccountSource
    created_at: datetime


class AccountTreeNode(BaseModel):
    """科目树节点（前端树形展示）"""
    account_code: str
    account_name: str
    direction: AccountDirection
    level: int
    category: AccountCategory
    parent_code: str | None = None
    children: list[AccountTreeNode] = []


class AccountImportResult(BaseModel):
    """科目导入结果"""
    total_imported: int
    by_category: dict[str, int] = {}
    errors: list[str] = []
    data_sheets_imported: dict[str, int] = {}  # {data_type: record_count}
    sheet_diagnostics: list[dict] = []  # [{sheet_name, guessed_type, matched_cols, missing_cols, row_count}]
    diagnostics: list[dict] = []
    validation: list[dict[str, Any]] = []
    validation_summary: dict[str, Any] = {}
    suggested_mapping: dict[str, str] = {}
    confidence_by_field: dict[str, float] = {}
    reasons: dict[str, str] = {}
    rule_version: str | None = None
    auto_apply_threshold: float | None = None
    needs_confirmation: list[str] = []
    year: int | None = None


# ===================================================================
# 3. 科目映射 (AccountMapping)
# ===================================================================


class MappingInput(BaseModel):
    """保存/确认映射请求"""
    original_account_code: str
    original_account_name: str | None = None
    standard_account_code: str
    mapping_type: MappingType = MappingType.manual
    year: int | None = None


class MappingUpdateInput(BaseModel):
    standard_account_code: str
    year: int | None = None


class MappingYearInput(BaseModel):
    year: int | None = None


class MappingSuggestion(BaseModel):
    """自动映射建议"""
    original_account_code: str
    original_account_name: str | None = None
    suggested_standard_code: str
    suggested_standard_name: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    match_method: str  # prefix / exact_name / fuzzy_name


class MappingResponse(BaseModel):
    """映射记录响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    original_account_code: str
    original_account_name: str | None = None
    standard_account_code: str
    #: 标准科目名称（取本项目标准科目表；列表接口填写，其余接口可为空）
    standard_account_name: str | None = None
    mapping_type: MappingType
    created_at: datetime


class MappingResult(BaseModel):
    """批量确认映射结果"""
    confirmed_count: int
    total_count: int
    completion_rate: float


class AutoMatchResult(BaseModel):
    """自动匹配并保存的结果"""
    saved_count: int
    skipped_count: int
    unmatched_count: int
    total_client: int
    completion_rate: float
    details: list[MappingSuggestion] = []


class MappingCompletionRate(BaseModel):
    """映射完成率"""
    mapped_count: int
    total_count: int
    completion_rate: float
    unmapped_with_balance: list[dict[str, Any]] = []


# ===================================================================
# 3a. 报表行次映射 (ReportLineMapping)
# ===================================================================


class ReportType(str, enum.Enum):
    """报表类型"""
    balance_sheet = "balance_sheet"
    income_statement = "income_statement"
    cash_flow = "cash_flow"


class ReportLineMappingType(str, enum.Enum):
    """报表行次映射类型"""
    ai_suggested = "ai_suggested"
    manual = "manual"
    reference_copied = "reference_copied"


class ReportLineMappingResponse(BaseModel):
    """报表行次映射响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    standard_account_code: str
    report_type: ReportType
    report_line_code: str
    report_line_name: str
    report_line_level: int
    parent_line_code: str | None = None
    mapping_type: ReportLineMappingType
    is_confirmed: bool
    confidence_score: float | None = None
    mapping_sign: str = "add"
    created_at: datetime


class ReportLineMappingUpdate(BaseModel):
    """更新报表行次映射"""
    report_type: ReportType
    report_line_code: str
    report_line_name: str
    report_line_level: int = Field(ge=1, le=10)
    parent_line_code: str | None = None
    is_confirmed: bool = True
    mapping_sign: str | None = None


class ReportLineMappingConfirm(BaseModel):
    """确认报表行次映射"""
    mapping_ids: list[UUID]


class ReferenceCopyRequest(BaseModel):
    """集团参照复制请求：``source_project_id``（选定的来源项目）与 ``source_company_code``（来源企业名称）二选一。

    试算表「参照其他单位」下拉选的是项目 id，原先却塞进 ``source_company_code`` 去比客户名称 —— 恒比不上，
    于是每次都落到「随便找一个其他项目」（spec consol-autotree-residual-closure R2.3）。
    """
    source_company_code: str | None = None
    source_project_id: UUID | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "ReferenceCopyRequest":
        has_name = bool((self.source_company_code or "").strip())
        if has_name == (self.source_project_id is not None):
            raise ValueError("来源项目与来源企业名称须且只能给一个")
        return self


class ReferenceCopyResult(BaseModel):
    """集团参照复制结果；``source_found=False`` = 没有找到可参照的来源项目（一条未复制）。"""
    copied_count: int
    unmatched_accounts: list[str] = []
    source_found: bool = True


class ReportLine(BaseModel):
    """报表行次（供调整分录下拉）"""
    report_line_code: str
    report_line_name: str
    report_line_level: int
    report_type: ReportType


# ===================================================================
# 4. 数据导入 (Import)
# ===================================================================


class ImportStartRequest(BaseModel):
    """启动导入请求（表单字段，文件通过 UploadFile 传入）"""
    source_type: str = "generic"  # yonyou / kingdee / sap / generic
    data_type: str  # balance / ledger / aux_balance / aux_ledger
    year: int | None = None


class ImportProgress(BaseModel):
    """导入进度（SSE / 轮询）"""
    batch_id: UUID
    status: ImportStatus
    stage: str = "pending"  # parsing / validating / importing / completed / failed
    records_processed: int = 0
    total_records: int = 0
    progress_percent: float = 0.0
    elapsed_seconds: float = 0.0
    validation_warnings: list[str] = []
    error_message: str | None = None


class ImportBatchResponse(BaseModel):
    """导入批次响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    source_type: str
    file_name: str
    data_type: str
    record_count: int
    status: ImportStatus
    validation_summary: dict[str, Any] | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class DuplicateAction(BaseModel):
    """重复记录处理"""
    action: str  # skip / overwrite


class RuleResult(BaseModel):
    """单条校验规则结果"""
    rule_name: str
    severity: str  # reject / warning
    passed: bool
    message: str | None = None
    details: list[dict[str, Any]] = []


class ImportValidationResult(BaseModel):
    """导入校验汇总"""
    passed: bool
    rules: list[RuleResult] = []
    has_reject: bool = False
    has_warning: bool = False


# ===================================================================
# 5. 四表穿透 (Drilldown)
# ===================================================================


class BalanceFilter(BaseModel):
    """科目余额表筛选"""
    category: AccountCategory | None = None
    level: int | None = None
    keyword: str | None = None
    year: int | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class LedgerFilter(BaseModel):
    """序时账筛选"""
    date_from: date | None = None
    date_to: date | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    voucher_no: str | None = None
    summary_keyword: str | None = None
    counterpart_account: str | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class AuxFilter(BaseModel):
    """辅助余额/明细筛选"""
    aux_type: str | None = None
    aux_code: str | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class BalanceRow(BaseModel):
    """科目余额表行"""
    model_config = ConfigDict(from_attributes=True)

    account_code: str
    account_name: str | None = None
    opening_balance: Decimal | None = None
    debit_amount: Decimal | None = None
    credit_amount: Decimal | None = None
    closing_balance: Decimal | None = None
    has_aux: bool = False


class LedgerRow(BaseModel):
    """序时账行"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    voucher_date: date
    voucher_no: str
    account_code: str
    account_name: str | None = None
    debit_amount: Decimal | None = None
    credit_amount: Decimal | None = None
    counterpart_account: str | None = None
    summary: str | None = None
    preparer: str | None = None
    running_balance: Decimal | None = None


class AuxBalanceRow(BaseModel):
    """辅助余额表行"""
    model_config = ConfigDict(from_attributes=True)

    aux_type: str
    aux_code: str | None = None
    aux_name: str | None = None
    opening_balance: Decimal | None = None
    debit_amount: Decimal | None = None
    credit_amount: Decimal | None = None
    closing_balance: Decimal | None = None


class AuxLedgerRow(BaseModel):
    """辅助明细账行"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    voucher_date: date | None = None
    voucher_no: str | None = None
    account_code: str
    aux_type: str | None = None
    aux_code: str | None = None
    aux_name: str | None = None
    debit_amount: Decimal | None = None
    credit_amount: Decimal | None = None
    summary: str | None = None
    preparer: str | None = None


# ===================================================================
# 6. 试算表 (TrialBalance)
# ===================================================================


class TrialBalanceRow(BaseModel):
    """试算表行"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    standard_account_code: str
    account_name: str | None = None
    account_category: AccountCategory
    unadjusted_amount: Decimal | None = None
    rje_adjustment: Decimal = Decimal("0")
    aje_adjustment: Decimal = Decimal("0")
    audited_amount: Decimal | None = None
    opening_balance: Decimal | None = None


class TrialBalanceCategorySubtotal(BaseModel):
    """试算表分类小计"""
    category: AccountCategory
    unadjusted_total: Decimal = Decimal("0")
    rje_total: Decimal = Decimal("0")
    aje_total: Decimal = Decimal("0")
    audited_total: Decimal = Decimal("0")
    rows: list[TrialBalanceRow] = []


class TrialBalanceResponse(BaseModel):
    """试算表完整响应"""
    categories: list[TrialBalanceCategorySubtotal] = []
    grand_total_unadjusted: Decimal = Decimal("0")
    grand_total_rje: Decimal = Decimal("0")
    grand_total_aje: Decimal = Decimal("0")
    grand_total_audited: Decimal = Decimal("0")
    is_balanced: bool = True


class ConsistencyCheckItem(BaseModel):
    """一致性校验项"""
    check_name: str
    passed: bool
    expected_value: Decimal | None = None
    actual_value: Decimal | None = None
    difference: Decimal | None = None
    account_code: str | None = None


class ConsistencyReport(BaseModel):
    """数据一致性校验报告"""
    all_passed: bool
    checks: list[ConsistencyCheckItem] = []
    checked_at: datetime | None = None


# ===================================================================
# 7. 调整分录 (Adjustment)
# ===================================================================


class AdjustmentLineItem(BaseModel):
    """调整分录明细行"""
    standard_account_code: str
    # 明细/二级科目码（可选）：仅用于精确推送到底稿明细表，NULL 时按一级 standard_account_code 处理。
    detail_account_code: str | None = None
    account_name: str | None = None
    report_line_code: str | None = None
    debit_amount: AmountDecimal = Decimal("0")
    credit_amount: AmountDecimal = Decimal("0")
    # 明细维度（V286，可选）：往来单位 / 项目 / 类别 / 账龄段 / 计提方式，用于把调整精确推到底稿审定表 / 明细表
    detail_dims: dict[str, str] | None = None

    @field_validator("detail_dims", mode="before")
    @classmethod
    def _check_dims(cls, value: Any) -> dict[str, str] | None:
        from app.services.adjustment_detail_dims import normalize_dims

        return normalize_dims(value)  # DetailDimsError 是 ValueError ⇒ 422 带中文原因


class AdjustmentCreate(BaseModel):
    """创建调整分录"""
    adjustment_type: AdjustmentType
    year: int
    company_code: str = "default"
    description: str | None = None
    # 自定义编号（可选）：不填自动编号；填写时同项目同年度不得与未删除分录组重复
    adjustment_no: str | None = None
    line_items: list[AdjustmentLineItem] = Field(min_length=1)


class AdjustmentUpdate(BaseModel):
    """修改调整分录"""
    expected_revision: int | None = Field(default=None, ge=1)
    description: str | None = None
    audit_phase: Literal["preliminary", "final"] | None = None
    line_items: list[AdjustmentLineItem] | None = None


class AdjustmentEntryResponse(BaseModel):
    """调整分录明细行响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    line_no: int
    standard_account_code: str
    detail_account_code: str | None = None
    account_name: str | None = None
    report_line_code: str | None = None
    debit_amount: Decimal = Decimal("0")
    credit_amount: Decimal = Decimal("0")
    detail_dims: dict[str, str] | None = None


class AdjustmentGroupResponse(BaseModel):
    """调整分录组响应"""
    entry_group_id: UUID
    adjustment_no: str
    adjustment_type: AdjustmentType
    description: str | None = None
    review_status: ReviewStatus
    content_revision: int = 1
    audit_phase: str = "final"
    external_reference: str | None = None
    import_batch_id: UUID | None = None
    reviewer_id: UUID | None = None
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None
    total_debit: Decimal = Decimal("0")
    total_credit: Decimal = Decimal("0")
    line_items: list[AdjustmentEntryResponse] = []
    created_by: UUID | None = None
    created_at: datetime | None = None
    # V124: 来源标记 + 溯源键（origin='workpaper' 时 source_ref='{wp_id}:{item_id}'）
    origin: str = "manual"
    source_ref: str | None = None


class AdjustmentSyncLineItem(BaseModel):
    """底稿汇聚调整明细行（standard_account_code 可空，服务层按 account_name 解析）"""
    standard_account_code: str | None = None
    account_name: str | None = None
    report_line_code: str | None = None
    debit_amount: AmountDecimal = Decimal("0")
    credit_amount: AmountDecimal = Decimal("0")
    detail_dims: dict[str, str] | None = None  # 明细维度（V286），同 AdjustmentLineItem

    @field_validator("detail_dims", mode="before")
    @classmethod
    def _check_dims(cls, value: Any) -> dict[str, str] | None:
        from app.services.adjustment_detail_dims import normalize_dims

        return normalize_dims(value)


class AdjustmentSyncRequest(BaseModel):
    """底稿调整分录组 → 集中式登记（workpaper-adjustment-centralization）"""
    year: int
    wp_id: UUID
    item_id: str                       # 底稿分录组 checklist item_id（幂等键构成）
    source_wp_code: str                # 来源底稿编码（展示/溯源）
    description: str | None = None
    adjustment_type: AdjustmentType    # 由底稿行 category 映射（报表调整→rje / 其余→aje）
    company_code: str = "default"
    line_items: list[AdjustmentSyncLineItem] = Field(min_length=1)


# ── adjustment-collaboration-and-propagation：调整分录协作接力 ──


class AdjustmentCollaborationAssignRequest(BaseModel):
    """转派/重派：把分录组转给项目成员补充+确认。"""
    assignee_id: UUID
    year: int
    note: str | None = None


class AdjustmentCollaborationContributeRequest(BaseModel):
    """被指派人补充明细行（提供整组新明细，服务层重建分录组并校验借贷平衡）。"""
    line_items: list[AdjustmentSyncLineItem] = Field(min_length=1)
    note: str | None = None


class AdjustmentCollaborationRejectRequest(BaseModel):
    """退回协作。"""
    reason: str


class AdjustmentCollaborationEventResponse(BaseModel):
    """协作历史事件响应。"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_type: str
    actor_id: UUID
    payload: dict | None = None
    created_at: datetime | None = None


class AdjustmentCollaborationResponse(BaseModel):
    """协作记录响应。"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    entry_group_id: UUID
    source_ref: str | None = None
    initiator_id: UUID
    assignee_id: UUID
    status: str
    round: int = 1
    note: str | None = None
    rejection_reason: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ReviewStatusChange(BaseModel):
    """变更复核状态"""
    status: ReviewStatus
    reason: str | None = None  # rejected 时必填
    expected_revision: int | None = Field(default=None, ge=1)


class AdjustmentSummary(BaseModel):
    """调整分录汇总统计"""
    aje_count: int = 0
    rje_count: int = 0
    aje_total_debit: Decimal = Decimal("0")
    aje_total_credit: Decimal = Decimal("0")
    rje_total_debit: Decimal = Decimal("0")
    rje_total_credit: Decimal = Decimal("0")
    status_counts: dict[str, int] = {}


class AdjustmentFilter(BaseModel):
    """调整分录筛选"""
    adjustment_type: AdjustmentType | None = None
    review_status: ReviewStatus | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=500)


class AccountOption(BaseModel):
    """科目下拉选项"""
    code: str
    name: str
    level: int = 1
    report_line: str | None = None  # 对应报表行次名称，用于下拉显示
    balance: Decimal | None = None  # 传年度时附试算表审定数（参考余额）


# ===================================================================
# 8. 重要性水平 (Materiality)
# ===================================================================


class MaterialityInput(BaseModel):
    """重要性水平计算输入"""
    benchmark_type: str  # pre_tax_profit / revenue / total_assets / net_assets / custom
    benchmark_amount: Decimal
    overall_percentage: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    performance_ratio: Decimal = Field(
        default=Decimal("50"), ge=Decimal("0"), le=Decimal("100")
    )
    trivial_ratio: Decimal = Field(
        default=Decimal("5"), ge=Decimal("0"), le=Decimal("100")
    )
    notes: str | None = None


class MaterialityResult(BaseModel):
    """重要性水平计算结果"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    project_id: UUID | None = None
    year: int | None = None
    benchmark_type: str
    benchmark_amount: Decimal
    overall_percentage: Decimal
    overall_materiality: Decimal
    performance_ratio: Decimal
    performance_materiality: Decimal
    trivial_ratio: Decimal
    trivial_threshold: Decimal
    is_override: bool = False
    override_reason: str | None = None
    notes: str | None = None
    calculated_by: UUID | None = None
    calculated_at: datetime | None = None


class MaterialityOverride(BaseModel):
    """手动覆盖重要性水平"""
    overall_materiality: Decimal | None = None
    performance_materiality: Decimal | None = None
    trivial_threshold: Decimal | None = None
    override_reason: str


class MaterialityChange(BaseModel):
    """重要性水平变更历史"""
    changed_at: datetime
    changed_by: UUID | None = None
    field_name: str
    old_value: str | None = None
    new_value: str | None = None
    reason: str | None = None


# ===================================================================
# 9. 事件总线 (EventBus)
# ===================================================================


class EventType(str, enum.Enum):
    """事件类型"""
    ADJUSTMENT_CREATED = "adjustment.created"
    ADJUSTMENT_UPDATED = "adjustment.updated"
    ADJUSTMENT_DELETED = "adjustment.deleted"
    MAPPING_CHANGED = "mapping.changed"
    DATA_IMPORTED = "data.imported"
    IMPORT_ROLLED_BACK = "import.rolled_back"
    IMPORT_PROGRESS = "import.progress"
    MATERIALITY_CHANGED = "materiality.changed"
    TRIAL_BALANCE_UPDATED = "trial_balance.updated"
    REPORTS_UPDATED = "reports.updated"
    WORKPAPER_SAVED = "workpaper.saved"
    # workpaper-html-onlyoffice-bidirectional-writeback-closure Task 15 / AC 13.1:
    # 业务内容 commit 与 representation generation 发布的耐久事件。与 WORKPAPER_SAVED
    # 分开是刻意的：后者是 HTML 保存的既有语义（含状态/复核变化），本事件只在
    # ContentMutationService 的唯一业务事务提交后发布，payload 固定携带
    # content version / representation / definition bundle identity。
    WORKPAPER_CONTENT_UPDATED = "workpaper.content.updated"
    NOTE_UPDATED = "note.updated"
    # R1 需求 2：复核意见 → 工单补偿联动
    REVIEW_RECORD_CREATED = "review_record.created"
    # Phase 17: 细化导入事件语义
    LEDGER_IMPORT_DETECTED = "ledger.import_detected"
    LEDGER_IMPORT_SUBMITTED = "ledger.import_submitted"
    LEDGER_IMPORT_FAILED = "ledger.import_failed"
    LEDGER_DATASET_VALIDATED = "ledger.dataset_validated"
    LEDGER_DATASET_ACTIVATED = "ledger.dataset_activated"
    LEDGER_DATASET_ROLLED_BACK = "ledger.dataset_rolled_back"
    # Phase 18: 事件链路失败通知
    SYNC_FAILED = "sync.failed"
    # Batch 3 Fix 3: 批量委派事件供 event_handlers 级联
    WORKPAPER_ASSIGNED = "workpaper.assigned"

    # Enterprise Linkage: Presence 事件
    PRESENCE_JOINED = "presence.joined"
    PRESENCE_LEFT = "presence.left"
    PRESENCE_EDITING_STARTED = "presence.editing_started"
    PRESENCE_EDITING_STOPPED = "presence.editing_stopped"

    # Enterprise Linkage: 批量提交 + 级联降级
    ADJUSTMENT_BATCH_COMMITTED = "adjustment.batch_committed"
    LINKAGE_CASCADE_DEGRADED = "linkage.cascade_degraded"

    # adj-formula-repair-and-approval-gate-wiring 需求 4.1:
    # 调整分录复核通过 → 下游重算/stale/SSE
    # payload: {project_id, year, account_codes: [...], entry_group_id}
    ADJUSTMENT_APPROVED = "adjustment.approved"
    # 调整分录撤回复核 → 与审批通过走同一套下游链路
    ADJUSTMENT_REVIEW_REVOKED = "adjustment.review_revoked"
    # 客户已入账标记/撤销 → 调整列重算与下游刷新
    ADJUSTMENT_CLIENT_BOOKING_CHANGED = "adjustment.client_booking_changed"
    # 最终财务处理（纳入工作试算表 / 不予更正 / 撤销）变化
    ADJUSTMENT_TREATMENT_CHANGED = "adjustment.treatment_changed"

    # Sprint 10: 底稿深度优化事件
    WORKPAPER_AUDITED_CONFIRMED = "workpaper.audited_confirmed"
    WORKPAPER_PROCEDURE_COMPLETED = "workpaper.procedure_completed"
    WORKPAPER_REVIEW_PASSED = "workpaper.review_passed"
    WORKPAPER_STALE_DETECTED = "workpaper.stale_detected"
    CROSS_CHECK_FAILED = "cross_check.failed"

    # Global Linkage Bus Sprint 3: 反向联动事件
    FORMULA_CONFIG_CHANGED = "formula_config.changed"
    PREFILL_MAPPING_CHANGED = "prefill_mapping.changed"
    NOTE_SECTION_SAVED = "note_section.saved"
    ACCOUNT_MAPPING_CHANGED = "account_mapping.changed"
    REPORT_ROW_CHANGED = "report_row.changed"
    # Global Linkage Bus Sprint 4: stale 传播专用事件
    LINKAGE_STALE_CHANGED = "linkage.stale_changed"

    # D 销售循环 F6: 函证回函 → D2 stale 传播
    CONFIRMATION_RECEIVED = "confirmation.received"

    # H-F8: 跨底稿引用更新（H9→H8 租赁两表反向回填）
    CROSS_REF_UPDATED = "cross_ref.updated"

    # Phase 7 F11: 复核进度实时通知
    REVIEW_ACCEPTED = "review.accepted"
    REVIEW_COMPLETED = "review.completed"

    # proposal-remaining-18 C-3: 批量导出 SSE 进度推送
    EXPORT_PROGRESS = "export.progress"
    EXPORT_COMPLETE = "export.complete"
    EXPORT_FAILED = "export.failed"

    # multi-standard-unification 需求 1.5: 适用准则统一源变更事件
    # payload: {project_id, year, old_standard: dict, new_standard: dict, changed_by: UUID}
    STANDARD_CHANGED = "standard_changed"

    # consol-phase3-frontend-drilldown 需求 5.2: 合并范围增删 → 失效/重建树缓存
    # payload: {project_id, year}；前端 ConsolidationIndex 监听后自动刷新企业树（ADR-CONSOL-303）
    CONSOL_SCOPE_CHANGED = "consol.scope_changed"

    # consol-phase1-arch-lock 需求 2.3: 抵销分录审批 → worksheet + trial 重算
    # consol-elimination-single-source-push 需求 8.1 起改为触发合并推送（差额表 → 试算 → 报表 → 附注标记）
    # payload: {project_id, year, extra: {entry_id}}
    ELIMINATION_APPROVED = "elimination.approved"
    # consol-elimination-single-source-push 需求 8.2: 撤销审批（已审批 → 草稿）→ 同样触发合并推送
    # payload: {project_id, year, extra: {entry_id}}
    ELIMINATION_REVOKED = "elimination.revoked"

    # report-config-baseline 需求 2.1: 主模板更新 → 克隆项目 stale 通知
    # payload: {project_id (placeholder), extra: {standard, report_type, row_code, config_id}}
    REPORT_CONFIG_MASTER_UPDATED = "report_config.master_updated"

    # B 类底稿联动: B3 独立性核对表完成 → A17-7 声明书状态更新
    CHECKLIST_COMPLETED = "checklist.completed"

    # cross-workpaper-dispatch-persistence: D0-1 跨底稿分发事件
    DISPATCH_CREATED = "dispatch.created"
    DISPATCH_REVOKED = "dispatch.revoked"
    # （CONSOL_NOTE_VALUE_CHANGED 从未有发布方 / 订阅方，随 V202 值确认退役删除；子企业附注保存 → 合并侧待更新走
    #  NOTE_SECTION_SAVED + consol.note_stale SSE，spec note-pull-followup-closure R16）


class EventPayload(BaseModel):
    """事件载荷"""
    event_type: EventType
    project_id: UUID
    year: int | None = None
    # 缺省取当前请求 / 事件派发上下文的操作人（app.core.request_actor），
    # 耐久任务据此解析授权主体；系统后台发布时为 None。
    actor_id: UUID | None = Field(default_factory=lambda: _current_actor_id())
    account_codes: list[str] | None = None
    batch_id: UUID | None = None
    entry_group_id: UUID | None = None
    context: ConsolContext | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_context_boundary(self) -> "EventPayload":
        """typed context 存在时必须与事件 envelope 的项目/年度一致。"""
        if self.context is None:
            return self
        if self.context.project_id != self.project_id:
            raise ValueError("事件项目与 ConsolContext.project_id 不一致")
        if self.year is None:
            raise ValueError("携带 ConsolContext 的事件必须携带顶层年度")
        if self.context.year != self.year:
            raise ValueError("事件年度与 ConsolContext.year 不一致")
        return self

    def resolved_context(self) -> ConsolContext | None:
        """返回 typed context；旧事件仍返回 None，由入口按业务边界显式 legacy 化。"""
        return self.context


# ===================================================================
# 10. 未更正错报 (UnadjustedMisstatement)
# ===================================================================


class MisstatementType(str, enum.Enum):
    """错报类型"""
    factual = "factual"
    judgmental = "judgmental"
    projected = "projected"


class MisstatementCreate(BaseModel):
    """创建未更正错报"""
    year: int
    source_adjustment_id: UUID | None = None
    misstatement_description: str
    affected_account_code: str | None = None
    affected_account_name: str | None = None
    misstatement_amount: AmountDecimal
    misstatement_type: MisstatementType
    management_reason: str | None = None
    management_communication_at: datetime | None = None
    auditor_evaluation: str | None = None
    # 溯源：来源底稿编码（如 K9/D4/G8-6），供 A13 错报汇总反查来源底稿。
    # 底稿"推送错报至A13"时携带，写入 unadjusted_misstatements.source_wp_code。
    source_wp_code: str | None = None
    # V164 / B3: durable 幂等键（来源身份串）。携带时同项目下重复推送不新增，返回既有记录。
    source_identity: str | None = None


class MisstatementUpdate(BaseModel):
    """更新未更正错报"""
    misstatement_description: str | None = None
    affected_account_code: str | None = None
    affected_account_name: str | None = None
    misstatement_amount: OptionalAmountDecimal = None
    misstatement_type: MisstatementType | None = None
    management_reason: str | None = None
    management_communication_at: datetime | None = None
    auditor_evaluation: str | None = None


class MisstatementResponse(BaseModel):
    """未更正错报响应"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    year: int
    source_adjustment_id: UUID | None = None
    misstatement_description: str
    affected_account_code: str | None = None
    affected_account_name: str | None = None
    misstatement_amount: Decimal
    misstatement_type: MisstatementType
    management_reason: str | None = None
    management_communication_at: datetime | None = None
    auditor_evaluation: str | None = None
    source_wp_code: str | None = None
    source_identity: str | None = None
    is_carried_forward: bool = False
    prior_year_id: UUID | None = None
    created_by: UUID | None = None
    created_at: datetime | None = None
    # V164 / B3: 本次请求是否命中 durable 幂等（True=返回既有记录未新增）。
    deduplicated: bool = False


class MisstatementCategorySummary(BaseModel):
    """按类型分组的错报小计"""
    misstatement_type: MisstatementType
    count: int = 0
    total_amount: Decimal = Decimal("0")


class MisstatementSummary(BaseModel):
    """未更正错报汇总"""
    by_type: list[MisstatementCategorySummary] = []
    cumulative_amount: Decimal = Decimal("0")
    overall_materiality: Decimal | None = None
    performance_materiality: Decimal | None = None
    trivial_threshold: Decimal | None = None
    exceeds_materiality: bool = False
    evaluation_complete: bool = False


class ThresholdResult(BaseModel):
    """重要性水平对比结果"""
    cumulative_amount: Decimal
    overall_materiality: Decimal
    exceeds: bool
    warning_message: str | None = None
