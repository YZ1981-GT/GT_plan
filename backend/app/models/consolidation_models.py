"""集团合并相关表 ORM 模型"""

import enum
from datetime import date, datetime
from decimal import Decimal
import uuid
from uuid import UUID

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import AuditMixin, Base, SoftDeleteMixin, TimestampMixin


# ---------------------------------------------------------------------------
# 枚举类型
# ---------------------------------------------------------------------------


class ConsolMethod(str, enum.Enum):
    """合并方法"""
    full = "full"
    equity = "equity"
    proportional = "proportional"


class ScopeCompanyType(str, enum.Enum):
    """公司类型"""
    parent = "parent"
    subsidiary = "subsidiary"
    associate = "associate"
    joint_venture = "joint_venture"


class InclusionReason(str, enum.Enum):
    """纳入合并范围原因"""
    subsidiary = "subsidiary"
    associate = "associate"
    joint_venture = "joint_venture"
    special_purpose = "special_purpose"


class ScopeChangeType(str, enum.Enum):
    """合并范围变更类型"""
    none = "none"
    new_inclusion = "new_inclusion"
    exclusion = "exclusion"
    method_change = "method_change"


class EliminationEntryType(str, enum.Enum):
    """抵消分录类型"""
    equity = "equity"
    internal_trade = "internal_trade"
    internal_ar_ap = "internal_ar_ap"
    unrealized_profit = "unrealized_profit"
    other = "other"
    # 内部现金流量抵销：分录行的 account_code 是现金流量表行次（CFS-xxx），不进科目口径（V299）
    internal_cashflow = "internal_cashflow"


class TradeType(str, enum.Enum):
    """内部交易类型"""
    goods = "goods"
    services = "services"
    assets = "assets"
    other = "other"


class ReconciliationStatus(str, enum.Enum):
    """往来对账状态"""
    matched = "matched"
    unmatched = "unmatched"
    adjusted = "adjusted"


class CompetenceRating(str, enum.Enum):
    """组成部分审计师胜任能力评价"""
    reliable = "reliable"
    additional_procedures_needed = "additional_procedures_needed"
    unreliable = "unreliable"


class InstructionStatus(str, enum.Enum):
    """审计指令状态"""
    draft = "draft"
    sent = "sent"
    acknowledged = "acknowledged"


class OpinionTypeEnum(str, enum.Enum):
    """审计意见类型"""
    unqualified = "unqualified"
    qualified = "qualified"
    adverse = "adverse"
    disclaimer = "disclaimer"


class EvaluationStatusEnum(str, enum.Enum):
    """评价状态"""
    pending = "pending"
    accepted = "accepted"
    requires_followup = "requires_followup"


class ReviewStatusEnum(str, enum.Enum):
    """复核状态"""
    draft = "draft"
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"


class AccountCategory(str, enum.Enum):
    """科目类别"""
    asset = "asset"
    liability = "liability"
    equity = "equity"
    revenue = "revenue"
    expense = "expense"


# ---------------------------------------------------------------------------
# ORM 模型
# ---------------------------------------------------------------------------


class Company(Base, SoftDeleteMixin, TimestampMixin):
    """公司信息表"""
    __tablename__ = "companies"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    company_name: Mapped[str] = mapped_column(String, nullable=False)
    parent_code: Mapped[str | None] = mapped_column(String, nullable=True)
    ultimate_code: Mapped[str] = mapped_column(String, nullable=False)
    consol_level: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    shareholding: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    consol_method: Mapped[ConsolMethod | None] = mapped_column(Enum(ConsolMethod), nullable=True)
    acquisition_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    disposal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    functional_currency: Mapped[str] = mapped_column(String(3), server_default="CNY", nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)


class ConsolScope(Base, SoftDeleteMixin, TimestampMixin):
    """合并范围表"""
    __tablename__ = "consol_scope"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    company_name: Mapped[str | None] = mapped_column(String, nullable=True)
    company_type: Mapped[ScopeCompanyType | None] = mapped_column(Enum(ScopeCompanyType), nullable=True)
    ownership_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    is_included: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    inclusion_reason: Mapped[InclusionReason | None] = mapped_column(Enum(InclusionReason), nullable=True)
    exclusion_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope_change_type: Mapped[ScopeChangeType] = mapped_column(
        Enum(ScopeChangeType), server_default="none", nullable=False
    )
    scope_change_description: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConsolTrial(Base, SoftDeleteMixin, TimestampMixin):
    """合并试算表"""
    __tablename__ = "consol_trial"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    standard_account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    account_category: Mapped[AccountCategory | None] = mapped_column(Enum(AccountCategory), nullable=True)
    individual_sum: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    consol_adjustment: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    consol_elimination: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    consol_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    # 合并溯源 provenance（Phase 0 — consol-phase0-core-pipeline / B1）
    # {"by_company": [{company_code, company_name, amount}], "individual_sum": "...", "computed_at": "..."}
    consolidation_breakdown: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # 数据陈旧标记（P1 — 子公司 TB 变更后母公司 trial 需重算时置 true）
    is_stale: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)


class EliminationEntry(Base, SoftDeleteMixin, TimestampMixin, AuditMixin):
    """抵消分录表"""
    __tablename__ = "elimination_entries"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_no: Mapped[str] = mapped_column(String, nullable=False)
    entry_type: Mapped[EliminationEntryType] = mapped_column(Enum(EliminationEntryType), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    lines: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    entry_group_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # 留痕与筛选用（V167 起不参与金额分摊，ADR-CTREE-003）；实际存 list[str]
    related_company_codes: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # V167：分录归属的差额节点 —— None=所在合并项目的「合并差额」，非空=该企业代码的「母分差额」
    branch_entity_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # V172：分录来源 —— None=手工；ws_* = 合并工作底稿生成的草稿；legacy_sheet = 旧版明细表转入
    origin: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # V172：来源内确定性键（同来源同键只对应一笔未删分录，重复生成按此更新草稿）
    origin_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # V241：工作表自动生成草稿所绑定的来源版本向量摘要。
    source_version: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    source_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_continuous: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    prior_year_entry_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    review_status: Mapped[ReviewStatusEnum] = mapped_column(
        Enum(ReviewStatusEnum), server_default="draft", nullable=False
    )
    reviewer_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # V172：同来源同键只对应一笔未删分录（重复生成按来源键更新草稿，不重复入账）
        Index(
            "ux_elim_entries_origin",
            "project_id", "year", "origin", "origin_key",
            unique=True,
            postgresql_where=text("is_deleted = false AND origin_key IS NOT NULL"),
            sqlite_where=text("is_deleted = 0 AND origin_key IS NOT NULL"),
        ),
    )


class InternalTrade(Base, SoftDeleteMixin, TimestampMixin):
    """内部交易表"""
    __tablename__ = "internal_trade"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    seller_company_code: Mapped[str] = mapped_column(String, nullable=False)
    buyer_company_code: Mapped[str] = mapped_column(String, nullable=False)
    trade_type: Mapped[TradeType | None] = mapped_column(Enum(TradeType), nullable=True)
    trade_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    cost_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    unrealized_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    inventory_remaining_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class InternalArAp(Base, SoftDeleteMixin, TimestampMixin):
    """内部往来表"""
    __tablename__ = "internal_ar_ap"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    debtor_company_code: Mapped[str] = mapped_column(String, nullable=False)
    creditor_company_code: Mapped[str] = mapped_column(String, nullable=False)
    debtor_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    creditor_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    difference_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    difference_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciliation_status: Mapped[ReconciliationStatus] = mapped_column(
        Enum(ReconciliationStatus), server_default="unmatched", nullable=False
    )


class GoodwillCalc(Base, SoftDeleteMixin, TimestampMixin):
    """商誉计算表"""
    __tablename__ = "goodwill_calc"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    subsidiary_company_code: Mapped[str] = mapped_column(String, nullable=False)
    acquisition_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    acquisition_cost: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    identifiable_net_assets_fv: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    parent_share_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    goodwill_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    accumulated_impairment: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    current_year_impairment: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    carrying_amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    is_negative_goodwill: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    negative_goodwill_treatment: Mapped[str | None] = mapped_column(Text, nullable=True)


class MinorityInterest(Base, SoftDeleteMixin, TimestampMixin):
    """少数股东权益表"""
    __tablename__ = "minority_interest"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    subsidiary_company_code: Mapped[str] = mapped_column(String, nullable=False)
    subsidiary_net_assets: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    minority_share_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    minority_equity: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    subsidiary_net_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    minority_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    minority_equity_opening: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    minority_equity_movement: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_excess_loss: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    excess_loss_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)


class ForexTranslation(Base, SoftDeleteMixin, TimestampMixin):
    """外币折算表"""
    __tablename__ = "forex_translation"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    functional_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reporting_currency: Mapped[str] = mapped_column(String(3), server_default="CNY", nullable=True)
    bs_closing_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    pl_average_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    equity_historical_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    opening_retained_earnings_translated: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    translation_difference: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    translation_difference_oci: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)


class ComponentAuditor(Base, SoftDeleteMixin, TimestampMixin):
    """组成部分审计师表"""
    __tablename__ = "component_auditors"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    firm_name: Mapped[str] = mapped_column(String, nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String, nullable=True)
    contact_info: Mapped[str | None] = mapped_column(String, nullable=True)
    competence_rating: Mapped[CompetenceRating | None] = mapped_column(Enum(CompetenceRating), nullable=True)
    rating_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    independence_confirmed: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    independence_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class ComponentInstruction(Base, SoftDeleteMixin, TimestampMixin, AuditMixin):
    """组成部分审计指令表"""
    __tablename__ = "component_instructions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    component_auditor_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("component_auditors.id"), nullable=False
    )
    instruction_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    materiality_level: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    audit_scope_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    reporting_format: Mapped[str | None] = mapped_column(Text, nullable=True)
    special_attention_items: Mapped[str | None] = mapped_column(Text, nullable=True)
    instruction_file_path: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[InstructionStatus] = mapped_column(
        Enum(InstructionStatus), server_default="draft", nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ComponentResult(Base, SoftDeleteMixin, TimestampMixin):
    """组成部分审计结果表"""
    __tablename__ = "component_results"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    component_auditor_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("component_auditors.id"), nullable=False
    )
    received_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    opinion_type: Mapped[OpinionTypeEnum | None] = mapped_column(Enum(OpinionTypeEnum), nullable=True)
    identified_misstatements: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    significant_findings: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_file_path: Mapped[str | None] = mapped_column(String, nullable=True)
    group_team_evaluation: Mapped[str | None] = mapped_column(Text, nullable=True)
    needs_additional_procedures: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    evaluation_status: Mapped[EvaluationStatusEnum] = mapped_column(
        Enum(EvaluationStatusEnum), server_default="pending", nullable=False
    )


# ---------------------------------------------------------------------------
# 差额表 + 自定义查询模板（Phase 11 合并深度开发）
# ---------------------------------------------------------------------------


class ConsolWorksheet(Base, SoftDeleteMixin, TimestampMixin):
    """合并差额表 — 每个企业树节点 × 科目 × 年度一行。

    V167 起 ``node_company_code`` 存节点键 ``node_key``（``{企业代码}:{角色}``，
    如 ``X:consol`` / ``X:consol_elim`` / ``X:parent``）；列名沿用，语义见
    ``consol_group_tree``（合并户与母公司户同企业代码，节点身份必须含角色）。
    """
    __tablename__ = "consol_worksheet"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    node_company_code: Mapped[str] = mapped_column(String(50), nullable=False)
    account_code: Mapped[str] = mapped_column(String(50), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    adjustment_debit: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    adjustment_credit: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    elimination_debit: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    elimination_credit: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    net_difference: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    children_amount_sum: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)
    consolidated_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), server_default="0", nullable=False)

    __table_args__ = (
        Index(
            "uq_consol_worksheet_node_account_year",
            "project_id", "node_company_code", "account_code", "year",
            unique=True,
            postgresql_where=text("is_deleted = false"),
        ),
    )


class ConsolQueryTemplate(Base, SoftDeleteMixin, TimestampMixin):
    """自定义查询模板"""
    __tablename__ = "consol_query_template"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    row_dimension: Mapped[str] = mapped_column(String(50), nullable=False)
    col_dimension: Mapped[str] = mapped_column(String(50), nullable=False)
    value_field: Mapped[str] = mapped_column(String(50), nullable=False)
    filters: Mapped[dict | None] = mapped_column(JSONB, server_default="{}", nullable=True)
    transpose: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    aggregation_mode: Mapped[str] = mapped_column(String(20), server_default="self", nullable=False)


# ---------------------------------------------------------------------------
# 合并附注模板推送日志（历史迁移建表，raw SQL 写入，ORM 只声明以消除 db_extra 漂移）
# ---------------------------------------------------------------------------


class ConsolNoteTemplatePushLog(Base):
    """合并附注模板推送日志 —— 仅 ORM 映射，写入走 raw SQL。"""

    __tablename__ = "consol_note_template_push_log"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    consol_project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    section_id: Mapped[str] = mapped_column(Text, nullable=False)
    template_version_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    pushed_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    pushed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    entity_count: Mapped[int] = mapped_column(
        Integer, server_default=text("0"), nullable=False
    )
    success_count: Mapped[int] = mapped_column(
        Integer, server_default=text("0"), nullable=False
    )
    failure_count: Mapped[int] = mapped_column(
        Integer, server_default=text("0"), nullable=False
    )
    # `'[]'` 而不是 `'[]'::jsonb`：带 `::` 的文本被原样塞进 CREATE TABLE，SQLite 报
    # `unrecognized token: ":"`，任何走 `Base.metadata.create_all(sqlite)` 的测试都在 setup
    # 阶段报错（2026-10-27 实测 117 例）。真实表由 V204 创建，PG 对 jsonb 列的 `DEFAULT '[]'`
    # 隐式转型，两种写法在真实库上等价。守卫：tests/test_orm_server_default_dialect_neutral.py
    # NOTE: 不写 `'[]'::jsonb`（PG 字面 cast）—— SQLite 测试 dialect 不识别 `::`，整批 create_all 报
    # "unrecognized token"（回收站 / WOPI 等 SQLite 用例因此全挂）。`'[]'` 在 PG/SQLite 双方言下都能解析为
    # 合法空 JSON 数组（同 workpaper_models / custom_query_models 约定；守卫 test_model_server_default_portability）。
    failures: Mapped[dict | None] = mapped_column(
        JSONB, server_default=text("'[]'"), nullable=True
    )
