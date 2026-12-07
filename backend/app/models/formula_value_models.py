"""试算表 / 调整分录 / 底稿格的值来源 ORM（迁移 V285，spec formula-hub-data-chain-closure R2）。

* :class:`FormulaValueRun` —— 一次记录来源的运行（试算表重算、发布、底稿关联）。
* :class:`FormulaValueProvenance` —— 每个值一行，``(project_id, year, domain, value_key)`` 唯一，
  ``provenance`` 为 ``formula_provenance.FinalValueProvenanceV1``。

值键格式（``formula_hub.value_provenance`` 单一来源）：
``tb:{company}:{code}:{unadjusted|wp_adjustment|audited}`` /
``adjustment:{company}:{code}:{aje|rje}`` / ``wp:{wp_id}:{item_id}[:{row_id}:{field}]``。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

#: 值来源域（与 ``formula_provenance.ProvenanceDomain`` 新增的三个域同名）
VALUE_DOMAINS: tuple[str, ...] = ("tb", "adjustment", "wp")


class FormulaValueRun(Base):
    __tablename__ = "formula_value_run"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(64), nullable=False)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="succeeded", server_default=sa.text("'succeeded'")
    )
    started_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("idx_formula_value_run_project_year", "project_id", "year", "domain", "started_at"),
    )


class FormulaValueProvenance(Base):
    __tablename__ = "formula_value_provenance"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    value_key: Mapped[str] = mapped_column(String(512), nullable=False)
    value: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("formula_value_run.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("project_id", "year", "domain", "value_key", name="uq_formula_value_provenance_key"),
        Index("idx_formula_value_provenance_run", "run_id"),
    )
