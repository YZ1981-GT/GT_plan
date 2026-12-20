"""公式片段库 ORM（迁移 V291，公式管理体检 #2，2026-12-20）。

:class:`FormulaSnippetRow` —— 一行 = 某项目某用户存的一个公式片段。
与自定义函数（V290，全局 admin-only）不同：片段是普通审计员的**项目级个人数据**，
门控走项目访问权限。同项目同用户同名覆盖（唯一约束 uq_formula_snippet_project_user_name，
对应原前端 localStorage 同名覆盖语义）。服务层 :mod:`app.services.formula_snippets` 读写本表。
"""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FormulaSnippetRow(Base):
    __tablename__ = "formula_snippets"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    #: 所属项目（级联删除：项目删则片段删）
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    #: 所属用户（级联删除：用户删则其片段删；片段是个人数据）
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    #: 片段名（同项目同用户内唯一，覆盖语义）
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    #: 公式表达式
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )