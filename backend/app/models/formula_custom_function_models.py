"""自定义公式函数 ORM（迁移 V290，tmp_formula_review2/HANDOFF_3TASKS.md 任务 1）。

:class:`FormulaCustomFunctionRow` —— 一行 = 一个已注册的自定义函数。全局能力（无项目维度，
ADR-FMC-06）；``name`` 统一大写、唯一。服务层 :mod:`app.services.formula_custom_functions`
读写本表（进程内 dict 注册表已退役：重启丢失、多 worker 各一份）。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FormulaCustomFunctionRow(Base):
    __tablename__ = "formula_custom_functions"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    #: 函数名（统一大写；唯一约束 uq_formula_custom_function_name）
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: 函数体表达式（注册时已过引擎语法校验）
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=sa.text("''"))
    #: 参数名列表（JSON 数组；handler 按个数校验）。server_default 不带 ::jsonb ——
    #: SQLite 测试 dialect 解析到 ``:`` 即 unrecognized token（平台惯例见 report_generation_models）。
    param_names: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa.text("'[]'")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )