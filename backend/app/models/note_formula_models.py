"""附注公式计算运行记录（S5 / V238）。"""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class NoteFormulaRun(Base):
    """一个章节一次附注公式执行的可查询运行记录。"""

    __tablename__ = "note_formula_run"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    note_section: Mapped[str] = mapped_column(String(100), nullable=False)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False, default="manual", server_default=text("'manual'"))
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running", server_default=text("'running'"))
    executed_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default=text("0"))
    updated_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default=text("0"))
    failed_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default=text("0"))
    # V293 / spec note-formula-disclosure-chain-closure R2：设计性跳过计数（投影空行 / 行超界 /
    # 循环引用 / 空行不算比例 / 审核类不回填等），与 failed_count（真缺陷）口径分离。
    skipped_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default=text("0"))
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # V294 / spec formula-push-note-lock-and-diagnosability R2：逐格失败明细。
    # error_summary 只在执行体抛异常时写（那条记录 status 恒 failed）；status='partial' 时执行体正常返回、
    # 没有异常对象 ⇒ error_summary 结构性恒 NULL，failed_count=8 无从回溯是哪 8 格。两者语义不同不复用。
    # 形状 {"items": [{"cell","status","reason"}], "total", "listed"[, "truncated"]}；设计性跳过不进。
    failed_details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_note_formula_run_status",
        ),
        Index("idx_note_formula_run_project_year_section", "project_id", "year", "note_section", "started_at"),
    )
