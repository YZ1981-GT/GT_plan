"""第一阶段MVP核心：10张业务表 ORM 模型

对应 Alembic 迁移脚本 002_mvp_core_tables.py，包含：
- 7 个 PostgreSQL 枚举类型
- 10 个 SQLAlchemy ORM 模型
"""

import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


# ---------------------------------------------------------------------------
# PostgreSQL 枚举类型（与迁移 002 一致）
# ---------------------------------------------------------------------------


class AccountDirection(str, enum.Enum):
    """科目借贷方向"""
    debit = "debit"
    credit = "credit"


class AccountCategory(str, enum.Enum):
    """科目类别（资产/负债/权益/收入/费用）"""
    asset = "asset"
    liability = "liability"
    equity = "equity"
    revenue = "revenue"
    expense = "expense"


class AccountSource(str, enum.Enum):
    """科目来源"""
    standard = "standard"
    client = "client"


class MappingType(str, enum.Enum):
    """映射类型"""
    auto_exact = "auto_exact"
    auto_fuzzy = "auto_fuzzy"
    manual = "manual"


class AdjustmentType(str, enum.Enum):
    """调整分录类型"""
    aje = "aje"
    rje = "rje"


class ReviewStatus(str, enum.Enum):
    """复核状态"""
    draft = "draft"
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"


class ImportStatus(str, enum.Enum):
    """导入批次状态"""
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"
    rolled_back = "rolled_back"


class MisstatementType(str, enum.Enum):
    """错报类型"""
    factual = "factual"
    judgmental = "judgmental"
    projected = "projected"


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


# ---------------------------------------------------------------------------
# ImportBatch 模型（先于四表数据表，因为它们有 FK 引用）
# ---------------------------------------------------------------------------


class ImportBatch(Base):
    """导入批次"""

    __tablename__ = "import_batches"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    data_type: Mapped[str] = mapped_column(String, nullable=False)
    record_count: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("0"), nullable=False
    )
    status: Mapped[ImportStatus] = mapped_column(
        sa.Enum(ImportStatus, name="import_status", create_type=False),
        server_default=text("'pending'"),
        nullable=False,
    )
    validation_summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    is_deleted: Mapped[bool | None] = mapped_column(
        server_default=text("false"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        Index("idx_import_batches_project_year", "project_id", "year"),
        Index(
            "uq_import_batches_one_processing_smart_job",
            "project_id",
            unique=True,
            postgresql_where=text("data_type = '__smart_import_job__' AND status = 'processing'"),
            sqlite_where=text("data_type = '__smart_import_job__' AND status = 'processing'"),
        ),
    )


# ---------------------------------------------------------------------------
# AccountChart 模型
# ---------------------------------------------------------------------------


class AccountChart(Base):
    """科目表（标准科目 + 客户科目）"""

    __tablename__ = "account_chart"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str] = mapped_column(String, nullable=False)
    direction: Mapped[AccountDirection] = mapped_column(
        sa.Enum(AccountDirection, name="account_direction", create_type=False),
        nullable=False,
    )
    level: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    category: Mapped[AccountCategory] = mapped_column(
        sa.Enum(AccountCategory, name="account_category", create_type=False),
        nullable=False,
    )
    parent_code: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[AccountSource] = mapped_column(
        sa.Enum(AccountSource, name="account_source", create_type=False),
        nullable=False,
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, index=True
    )  # Phase 17: 客户科目表关联业务级账表数据集
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "uq_account_chart_project_dataset_code_source",
            "project_id", "dataset_id", "account_code", "source",
            unique=True,
            postgresql_where=text("is_deleted = false AND dataset_id IS NOT NULL"),
            sqlite_where=text("is_deleted = false AND dataset_id IS NOT NULL"),
        ),
        Index(
            "uq_account_chart_project_code_source_legacy",
            "project_id", "account_code", "source",
            unique=True,
            postgresql_where=text("is_deleted = false AND dataset_id IS NULL"),
            sqlite_where=text("is_deleted = false AND dataset_id IS NULL"),
        ),
        Index(
            "idx_account_chart_project_dataset_deleted",
            "project_id", "dataset_id", "is_deleted",
        ),
    )


# ---------------------------------------------------------------------------
# AccountMapping 模型
# ---------------------------------------------------------------------------


class AccountMapping(Base):
    """科目映射关系"""

    __tablename__ = "account_mapping"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    original_account_code: Mapped[str] = mapped_column(String, nullable=False)
    original_account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    standard_account_code: Mapped[str] = mapped_column(String, nullable=False)
    mapping_type: Mapped[MappingType] = mapped_column(
        sa.Enum(MappingType, name="mapping_type", create_type=False),
        nullable=False,
    )
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "uq_account_mapping_project_original_code",
            "project_id", "original_account_code",
            unique=True,
        ),
    )


# ---------------------------------------------------------------------------
# TbBalance 模型
# ---------------------------------------------------------------------------


class TbBalance(Base):
    """科目余额表"""

    __tablename__ = "tb_balance"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # F41 / Sprint 7.5: 多租户预留列（暂恒为 'default'；get_active_filter 未启用租户校验）
    tenant_id: Mapped[str] = mapped_column(
        String(64), server_default=text("'default'"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    level: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    opening_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_debit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_credit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)
    opening_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    debit_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    credit_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_debit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_credit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    currency_code: Mapped[str] = mapped_column(
        String(3), server_default=text("'CNY'"), nullable=False
    )
    raw_extra: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, index=True
    )  # Phase 17: 关联 ledger_datasets，读路径统一后用此字段过滤
    # V064: 符号约定方向字段
    opening_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    opening_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    closing_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    closing_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sign_convention_version: Mapped[str | None] = mapped_column(String(30), nullable=True)
    sign_anomaly_flags: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "idx_tb_balance_project_year_account",
            "project_id", "year", "account_code",
        ),
        Index(
            "idx_tb_balance_project_year_deleted",
            "project_id", "year", "is_deleted",
        ),
        Index(
            "idx_tb_balance_import_batch",
            "import_batch_id",
        ),
        # F41 / Sprint 7.5: tenant 维度复合索引（未来多租户查询命中）
        Index(
            "idx_tb_balance_tenant_project_year",
            "tenant_id", "project_id", "year",
        ),
    )


class TbLedger(Base):
    """序时账（总账明细）— 按 year 分区"""

    __tablename__ = "tb_ledger"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # F41 / Sprint 7.5: 多租户预留列
    tenant_id: Mapped[str] = mapped_column(
        String(64), server_default=text("'default'"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, primary_key=True, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    voucher_date: Mapped[date] = mapped_column(sa.Date, nullable=False)
    voucher_no: Mapped[str] = mapped_column(String, nullable=False)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    accounting_period: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)  # 会计月份
    voucher_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 凭证类型（记/收/付/转）
    entry_seq: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)  # 分录序号
    debit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    credit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    debit_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)  # 借方数量
    credit_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)  # 贷方数量
    debit_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)  # 借方外币
    credit_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)  # 贷方外币
    counterpart_account: Mapped[str | None] = mapped_column(String, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    preparer: Mapped[str | None] = mapped_column(String, nullable=True)
    currency_code: Mapped[str] = mapped_column(
        String(3), server_default=text("'CNY'"), nullable=False
    )
    raw_extra: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, index=True
    )  # Phase 17: 关联 ledger_datasets
    # V064: 符号约定方向字段
    entry_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    entry_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "idx_tb_ledger_project_year_date_no",
            "project_id", "year", "voucher_date", "voucher_no",
        ),
        Index(
            "idx_tb_ledger_project_year_account",
            "project_id", "year", "account_code",
        ),
        Index(
            "idx_tb_ledger_project_year_deleted",
            "project_id", "year", "is_deleted",
        ),
        Index(
            "idx_tb_ledger_import_batch",
            "import_batch_id",
        ),
        # F41 / Sprint 7.5: tenant 维度复合索引
        Index(
            "idx_tb_ledger_tenant_project_year",
            "tenant_id", "project_id", "year",
        ),
    )


# ---------------------------------------------------------------------------
# TbAuxBalance 模型
# ---------------------------------------------------------------------------


class TbAuxBalance(Base):
    """辅助余额表"""

    __tablename__ = "tb_aux_balance"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # F41 / Sprint 7.5: 多租户预留列
    tenant_id: Mapped[str] = mapped_column(
        String(64), server_default=text("'default'"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    level: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    aux_type: Mapped[str] = mapped_column(String, nullable=False)
    aux_type_name: Mapped[str | None] = mapped_column(String, nullable=True)  # 核算项目类型名称
    aux_code: Mapped[str | None] = mapped_column(String, nullable=True)
    aux_name: Mapped[str | None] = mapped_column(String, nullable=True)
    aux_dimensions_raw: Mapped[str | None] = mapped_column(String, nullable=True)  # 多维核算原始串（金融机构:..;银行账户:..）
    opening_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_debit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_credit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    opening_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)
    opening_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    debit_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    credit_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_balance: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_debit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    closing_credit: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)
    currency_code: Mapped[str] = mapped_column(
        String(3), server_default=text("'CNY'"), nullable=False
    )
    raw_extra: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, index=True
    )  # Phase 17: 关联 ledger_datasets
    # V064: 符号约定方向字段
    opening_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    opening_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    closing_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    closing_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sign_convention_version: Mapped[str | None] = mapped_column(String(30), nullable=True)
    sign_anomaly_flags: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    accounting_period: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    aux_dimensions_raw: Mapped[str | None] = mapped_column(Text, nullable=True)  # 原始维度组合字符串

    __table_args__ = (
        Index(
            "idx_tb_aux_balance_project_year_account_aux",
            "project_id", "year", "account_code", "aux_type",
        ),
        Index(
            "idx_tb_aux_balance_project_year_deleted",
            "project_id", "year", "is_deleted",
        ),
        Index(
            "idx_tb_aux_balance_import_batch",
            "import_batch_id",
        ),
        # S6-8: 三元组精确查询专用索引
        Index(
            "idx_tb_aux_balance_triplet",
            "project_id", "year", "account_code", "aux_type", "aux_code",
            postgresql_where=text("is_deleted = false"),
        ),
        # F41 / Sprint 7.5: tenant 维度复合索引
        Index(
            "idx_tb_aux_balance_tenant_project_year",
            "tenant_id", "project_id", "year",
        ),
    )


# ---------------------------------------------------------------------------
# TbAuxLedger 模型
# ---------------------------------------------------------------------------


class TbAuxLedger(Base):
    """辅助明细账 — 按 year 分区"""

    __tablename__ = "tb_aux_ledger"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # F41 / Sprint 7.5: 多租户预留列
    tenant_id: Mapped[str] = mapped_column(
        String(64), server_default=text("'default'"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, primary_key=True, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    voucher_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    voucher_no: Mapped[str | None] = mapped_column(String, nullable=True)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    aux_type: Mapped[str | None] = mapped_column(String, nullable=True)
    aux_type_name: Mapped[str | None] = mapped_column(String, nullable=True)  # 核算项目类型名称
    aux_code: Mapped[str | None] = mapped_column(String, nullable=True)
    aux_name: Mapped[str | None] = mapped_column(String, nullable=True)
    accounting_period: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)  # 会计月份
    voucher_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 凭证类型
    debit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    credit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    debit_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)  # 借方数量
    credit_qty: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 4), nullable=True)  # 贷方数量
    debit_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)  # 借方外币
    credit_fc: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 2), nullable=True)  # 贷方外币
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    preparer: Mapped[str | None] = mapped_column(String, nullable=True)
    currency_code: Mapped[str] = mapped_column(
        String(3), server_default=text("'CNY'"), nullable=False
    )
    raw_extra: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id"), nullable=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, index=True
    )  # Phase 17: 关联 ledger_datasets
    # V064: 符号约定方向字段
    entry_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    entry_direction_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    aux_dimensions_raw: Mapped[str | None] = mapped_column(Text, nullable=True)  # 原始维度组合字符串

    __table_args__ = (
        Index(
            "idx_tb_aux_ledger_project_year_account_aux",
            "project_id", "year", "account_code", "aux_type",
        ),
        Index(
            "idx_tb_aux_ledger_project_year_deleted",
            "project_id", "year", "is_deleted",
        ),
        Index(
            "idx_tb_aux_ledger_import_batch",
            "import_batch_id",
        ),
        # S6-8: 三元组精确查询专用索引（按 account_code + aux_type + aux_code 定位）
        Index(
            "idx_tb_aux_ledger_triplet",
            "project_id", "year", "account_code", "aux_type", "aux_code",
            postgresql_where=text("is_deleted = false"),
        ),
        # F41 / Sprint 7.5: tenant 维度复合索引
        Index(
            "idx_tb_aux_ledger_tenant_project_year",
            "tenant_id", "project_id", "year",
        ),
    )


# ---------------------------------------------------------------------------
# DirectionOverride 模型 (V064)
# ---------------------------------------------------------------------------


class DirectionOverride(Base):
    """方向覆盖 overlay 表 — 用户确认/修正方向时记录，不改写原始四表导入行。"""

    __tablename__ = "direction_override"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    table_name: Mapped[str] = mapped_column(String(30), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    original_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    override_direction: Mapped[str] = mapped_column(String(10), nullable=False)
    override_reason: Mapped[str] = mapped_column(Text, nullable=False)
    override_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_members.id"), nullable=True
    )
    override_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index("idx_direction_override_project_table", "project_id", "table_name"),
        Index("idx_direction_override_record", "record_id"),
    )


# ---------------------------------------------------------------------------
# Adjustment 模型
# ---------------------------------------------------------------------------


class Adjustment(Base):
    """审计调整分录（AJE / RJE）"""

    __tablename__ = "adjustments"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    adjustment_no: Mapped[str] = mapped_column(String, nullable=False)
    adjustment_type: Mapped[AdjustmentType] = mapped_column(
        sa.Enum(AdjustmentType, name="adjustment_type", create_type=False),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    debit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    credit_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    entry_group_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    # V235：组内全部活跃行共享同一内容修订号；仅内容变化递增，状态变化不递增。
    content_revision: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, default=1, server_default=text("1")
    )
    # 创建时冻结项目当前审计阶段，供客户已入账判定使用。
    audit_phase: Mapped[str] = mapped_column(
        String(16), nullable=False, default="final", server_default=text("'final'")
    )
    # 外部文件编号与耐久导入批次；组内活跃行必须保持一致。
    external_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("adjustment_import_batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    review_status: Mapped[ReviewStatus] = mapped_column(
        sa.Enum(ReviewStatus, name="review_status", create_type=False),
        server_default=text("'draft'"),
        nullable=False,
    )
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # V078: passed（未更正错报）相关
    passed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # DB 列为 TIMESTAMPTZ（V078），service 写入完整 datetime，故 ORM 用 datetime 对齐
    passed_communication_date: Mapped[datetime | None] = mapped_column(nullable=True)
    # V124: 底稿调整汇聚（workpaper-adjustment-centralization）
    #   origin='manual'（手工录入，默认）/ 'workpaper'（底稿汇聚）
    #   source_ref='{wp_id}:{item_id}' 溯源+幂等键（origin='workpaper' 时非空）
    origin: Mapped[str] = mapped_column(
        String(20), server_default=text("'manual'"), nullable=False
    )
    source_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    def soft_delete(self) -> None:
        """标记整组行删除时写真实删除时间。"""
        self.is_deleted = True
        self.deleted_at = datetime.now(timezone.utc)

    __table_args__ = (
        Index(
            "idx_adjustments_project_year_type",
            "project_id", "year", "adjustment_type",
        ),
        Index(
            "idx_adjustments_project_entry_group",
            "project_id", "entry_group_id",
        ),
        Index(
            "idx_adjustments_project_year_account_code",
            "project_id", "year", "account_code",
        ),
    )


# ---------------------------------------------------------------------------
# TrialBalance 模型
# ---------------------------------------------------------------------------


class TrialBalance(Base):
    """试算表（四列结构）"""

    __tablename__ = "trial_balance"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    company_code: Mapped[str] = mapped_column(String, nullable=False)
    standard_account_code: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    account_category: Mapped[AccountCategory] = mapped_column(
        sa.Enum(AccountCategory, name="account_category", create_type=False),
        nullable=False,
    )
    unadjusted_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    rje_adjustment: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), server_default=text("0"), nullable=False
    )
    aje_adjustment: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), server_default=text("0"), nullable=False
    )
    audited_amount: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    # 底稿发布产生的增量分量：重导入/调整重算时保留，避免覆盖发布结果。
    wp_adjustment: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), server_default=text("0"), nullable=False
    )
    wp_publish_base: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    wp_published_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    opening_balance: Mapped[Decimal | None] = mapped_column(
        sa.Numeric(20, 2), nullable=True
    )
    currency_code: Mapped[str] = mapped_column(
        String(3), server_default=text("'CNY'"), nullable=False
    )
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "uq_trial_balance_project_year_company_account",
            "project_id", "year", "company_code", "standard_account_code",
            unique=True,
        ),
        Index(
            "idx_trial_balance_project_year_std_code",
            "project_id", "year", "standard_account_code",
        ),
    )


class TbPublishAck(Base):
    """审定表→试算表"发布"耐久确认/幂等表（对应迁移 V162）。

    ``_on_d_audit_determination_saved`` handler 以本表做耐久幂等 ack：同一发布确认
    （``publish_token`` 唯一）重复投递只回写 TB 一次。``accounts_updated`` 回填实际
    更新行数供审计。
    """

    __tablename__ = "tb_publish_ack"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    wp_code: Mapped[str] = mapped_column(String(32), nullable=False)
    # 幂等键：同一确认重复投递共用同一 token
    publish_token: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    # 发布确认者（服务端可校验其权限）
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    accounts_updated: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("0"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "idx_tb_publish_ack_project_year",
            "project_id", "year",
        ),
    )


# ---------------------------------------------------------------------------
# Materiality 模型
# ---------------------------------------------------------------------------


class Materiality(Base):
    """重要性水平"""

    __tablename__ = "materiality"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    benchmark_type: Mapped[str] = mapped_column(String, nullable=False)
    benchmark_amount: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), nullable=False
    )
    overall_percentage: Mapped[Decimal] = mapped_column(
        sa.Numeric(5, 2), nullable=False
    )
    overall_materiality: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), nullable=False
    )
    performance_ratio: Mapped[Decimal] = mapped_column(
        sa.Numeric(5, 2), nullable=False
    )
    performance_materiality: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), nullable=False
    )
    trivial_ratio: Mapped[Decimal] = mapped_column(
        sa.Numeric(5, 2), nullable=False
    )
    trivial_threshold: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), nullable=False
    )
    is_override: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    calculated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    calculated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "uq_materiality_project_year",
            "project_id", "year",
            unique=True,
        ),
    )


# ---------------------------------------------------------------------------
# ReportLineMapping 模型
# ---------------------------------------------------------------------------


class ReportLineMapping(Base):
    """报表行次映射（标准科目→报表行次）"""

    __tablename__ = "report_line_mapping"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    standard_account_code: Mapped[str] = mapped_column(String, nullable=False)
    report_type: Mapped[ReportType] = mapped_column(
        sa.Enum(ReportType, name="report_type", create_type=False),
        nullable=False,
    )
    report_line_code: Mapped[str] = mapped_column(String, nullable=False)
    report_line_name: Mapped[str] = mapped_column(String, nullable=False)
    report_line_level: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    parent_line_code: Mapped[str | None] = mapped_column(String, nullable=True)
    # 行次聚合方向：'add' 加项 / 'subtract' 减项(备抵科目，如累计折旧/减值/库存股)。
    # v2 符号约定下备抵科目存自然正数，聚合到报表行次时须减去，否则净值虚增。
    mapping_sign: Mapped[str] = mapped_column(
        String, server_default=text("'add'"), nullable=False
    )
    mapping_type: Mapped[ReportLineMappingType] = mapped_column(
        sa.Enum(ReportLineMappingType, name="report_line_mapping_type", create_type=False),
        nullable=False,
    )
    is_confirmed: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index(
            "idx_report_line_mapping_project_type_account",
            "project_id", "report_type", "standard_account_code",
        ),
    )


# ---------------------------------------------------------------------------
# AdjustmentEntry 模型（调整分录明细行）
# ---------------------------------------------------------------------------


class AdjustmentEntry(Base):
    """调整分录明细行（独立于 adjustments 头表）"""

    __tablename__ = "adjustment_entries"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    adjustment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("adjustments.id"), nullable=False
    )
    entry_group_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    line_no: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    standard_account_code: Mapped[str] = mapped_column(String, nullable=False)
    # 明细/二级科目码（V127）：审计师原始选定的明细科目，可空。
    # NULL = 无更细明细，按一级 standard_account_code 处理。仅用于精确推送到底稿明细表，
    # 不参与科目校验/试算表 recalc/报表（recalc 按 adjustments 头表 account_code 聚合）。
    detail_account_code: Mapped[str | None] = mapped_column(String, nullable=True)
    account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    report_line_code: Mapped[str | None] = mapped_column(String, nullable=True)
    debit_amount: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), server_default=text("0"), nullable=False
    )
    credit_amount: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), server_default=text("0"), nullable=False
    )
    # 明细维度（V286）：往来单位 / 账龄段 / 计提方式 / 类别 / 项目（键见 services/adjustment_detail_dims.DIM_KEYS），可空。
    # 只用于把调整精确推到底稿审定表 / 明细表的具体行与账龄段；不参与试算表重算。
    detail_dims: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    def soft_delete(self) -> None:
        """标记明细行删除时写真实删除时间。"""
        self.is_deleted = True
        self.deleted_at = datetime.now(timezone.utc)

    __table_args__ = (
        Index("idx_adjustment_entries_adjustment_id", "adjustment_id"),
        Index("idx_adjustment_entries_entry_group_id", "entry_group_id"),
    )


# ---------------------------------------------------------------------------
# AdjustmentCollaboration 模型（调整分录协作接力，V125）
# ---------------------------------------------------------------------------


class AdjustmentCollaboration(Base):
    """调整分录协作记录（分录组级转派→知晓→补充→确认）。

    spec: adjustment-collaboration-and-propagation
    锚点 = 集中登记分录组 entry_group_id；协作是受控多人编辑通道。
    """

    __tablename__ = "adjustment_collaboration"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    entry_group_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    source_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    initiator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    assignee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    # pending/acknowledged/contributed/confirmed/closed/rejected
    status: Mapped[str] = mapped_column(
        String(20), server_default=text("'pending'"), nullable=False
    )
    round: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("1"), nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    def soft_delete(self) -> None:
        self.is_deleted = True

    __table_args__ = (
        Index("idx_adj_collab_project_group", "project_id", "entry_group_id"),
        Index("idx_adj_collab_assignee_status", "assignee_id", "status"),
        Index("idx_adj_collab_project_status", "project_id", "status"),
    )


class AdjustmentCollaborationEvent(Base):
    """协作历史事件（append-only，仅 INSERT）。"""

    __tablename__ = "adjustment_collaboration_event"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    collaboration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("adjustment_collaboration.id"), nullable=False
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    # assigned/reassigned/acknowledged/contributed/confirmed/rejected/commented/closed
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index("idx_adj_collab_event_collab_time", "collaboration_id", "created_at"),
    )


class AuditCheckSignoff(Base):
    """审计检查复核门禁签认（audit-check-review-gate-hardening / V126）。

    项目概览「审计检查」作为完成复核最后一次检查的签认留痕：
    每次签认记录当时的汇总快照 summary_snapshot 与是否存在未处理阻断项
    blocking_present（只提示不阻断，Req8.3/P14）。
    """

    __tablename__ = "audit_check_signoff"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    signed_by: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    signed_by_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    signed_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # {decided,passed,failed,uncovered,pass_rate,blocking_count}
    summary_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    blocking_present: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )

    def soft_delete(self) -> None:
        self.is_deleted = True

    __table_args__ = (
        Index(
            "idx_audit_check_signoff_proj_year",
            "project_id",
            "year",
            postgresql_where=text("is_deleted = false"),
        ),
    )


# ---------------------------------------------------------------------------
# UnadjustedMisstatement 模型（未更正错报汇总）
# ---------------------------------------------------------------------------


class UnadjustedMisstatement(Base):
    """未更正错报汇总"""

    __tablename__ = "unadjusted_misstatements"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    source_adjustment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("adjustments.id"), nullable=True
    )
    misstatement_description: Mapped[str] = mapped_column(Text, nullable=False)
    affected_account_code: Mapped[str | None] = mapped_column(String, nullable=True)
    affected_account_name: Mapped[str | None] = mapped_column(String, nullable=True)
    misstatement_amount: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 2), nullable=False
    )
    misstatement_type: Mapped[MisstatementType] = mapped_column(
        sa.Enum(MisstatementType, name="misstatement_type", create_type=False),
        nullable=False,
    )
    management_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    management_communication_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True,
    )
    auditor_evaluation: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_carried_forward: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    prior_year_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("unadjusted_misstatements.id"), nullable=True
    )
    # V092: A13 聚合 - 上年结转状态
    prior_year_status: Mapped[str] = mapped_column(
        String(20), server_default=text("'new'"), nullable=False
    )
    # V092: A13 聚合 - 来源底稿编码
    source_wp_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # V164 / B3: durable 幂等键（底稿推送错报来源身份串，同项目唯一，软删除除外）
    source_identity: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(
        server_default=text("false"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # F50 / Sprint 8.16: 下游快照绑定（创建时绑定当前 active dataset）
    bound_dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ledger_datasets.id", ondelete="RESTRICT"),
        nullable=True,
    )
    dataset_bound_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )

    __table_args__ = (
        Index(
            "idx_unadjusted_misstatements_project_year",
            "project_id", "year",
        ),
        Index(
            "idx_unadjusted_misstatements_source_adj",
            "source_adjustment_id",
        ),
        # V164 / B3: durable 幂等 —— 同项目 + 同 source_identity 唯一（软删除/NULL 除外）。
        Index(
            "uq_misstatement_source_identity",
            "project_id", "source_identity",
            unique=True,
            postgresql_where=text("source_identity IS NOT NULL AND is_deleted = false"),
        ),
    )


# ---------------------------------------------------------------------------
# FeatureFlag 模型（zero-downtime-deployment 组件 8）
# ---------------------------------------------------------------------------


class FeatureFlag(Base, TimestampMixin):
    """Feature flag 功能开关（zero-downtime-deployment 组件 8）。"""

    __tablename__ = "feature_flags"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    flag_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=text("false")
    )
    rollout_percentage: Mapped[int] = mapped_column(
        sa.SmallInteger, nullable=False, server_default=text("0")
    )
    whitelist_user_ids: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


# ---------------------------------------------------------------------------
# DeliverableSectionState 模型（deliverable-lineage-and-writeback, V067）
# ---------------------------------------------------------------------------


class DeliverableSectionState(Base, TimestampMixin):
    """出品物章节级状态承载表（V067）。

    身份键 word_export_task_id 绑 task 级（跨版本稳定），
    version_no 仅记录列不入主键/唯一约束。
    字段不绑死附注 doc_type，未来报表/报告正文出品物可复用同表。
    """

    __tablename__ = "deliverable_section_state"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    word_export_task_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    version_no: Mapped[int | None] = mapped_column(
        sa.Integer, nullable=True
    )  # 记录列，不入主键/唯一约束
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    section_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_stale: Mapped[bool] = mapped_column(
        sa.Boolean, default=False, nullable=False
    )
    last_writeback_baseline_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    anchor_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Rendered_Block_Hash（V141）：生成/刷新时写入块内文字的规范化 sha256。
    #: 与 source_snapshot_hash **哈希域不同**（后者是 DB 源数据域）—— 二者不可互换，
    #: 历史缺陷正是拿 source_snapshot_hash 去比块内文字致刷新恒要求确认覆盖。
    #: 计算入口单一真源 = section_anchor_utils.block_text_hash；NULL=存量交付件。
    rendered_block_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    # V191：正文回填基线与正文区外结构指纹。source_snapshot_hash 含 TB 金额，不能再拿它判文字冲突。
    text_baseline: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outside_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    text_render_context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "word_export_task_id", "section_code",
            name="uq_deliverable_section",
        ),
    )


# ---------------------------------------------------------------------------
# WorkpaperExtractionLog 模型（cutoff-test-auto-sampling, V096）
# ---------------------------------------------------------------------------


class WorkpaperExtractionLog(Base):
    """底稿提取日志 — 记录截止测试/抽凭引擎的执行留痕和填充前快照，支持撤销功能。"""

    __tablename__ = "workpaper_extraction_log"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    workpaper_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("working_paper.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    extraction_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    extraction_criteria: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )
    total_matched: Mapped[int] = mapped_column(
        sa.Integer, nullable=False
    )
    filled_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False
    )
    fill_mode: Mapped[str] = mapped_column(
        String(20), nullable=False
    )
    before_data: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    is_undone: Mapped[bool] = mapped_column(
        sa.Boolean, server_default=text("false"), nullable=False
    )
    # ─── 抽样批次治理（V123）─────────────────────────────────────────────
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_version: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("1"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, server_default=text("'filled'"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index(
            "idx_extraction_log_wp_created",
            "workpaper_id", sa.text("created_at DESC"),
        ),
        Index(
            "idx_extraction_log_project",
            "project_id",
        ),
    )


# ---------------------------------------------------------------------------
# WorkpaperSnapshot 模型（workpaper-version-trail, V097）
# ---------------------------------------------------------------------------


class WorkpaperSnapshot(Base):
    """底稿版本快照 — field-level 数据版本历史，支持时间线展示、diff 对比、回滚。"""

    __tablename__ = "workpaper_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    workpaper_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("working_paper.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    snapshot_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    change_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    data_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )
    item_count: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("0"), nullable=False
    )
    data_size_bytes: Mapped[int] = mapped_column(
        sa.Integer, server_default=text("0"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime, server_default=func.now(), nullable=False
    )
    # V033 遗留列 — schema漂移修复
    is_locked: Mapped[bool] = mapped_column(
        sa.Boolean, server_default=text("false"), nullable=False
    )
    bound_dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )

    __table_args__ = (
        Index(
            "idx_wp_snapshots_wp_created",
            "workpaper_id", sa.text("created_at DESC"),
        ),
        Index(
            "idx_wp_snapshots_project",
            "project_id",
        ),
    )
