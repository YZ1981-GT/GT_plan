"""合并附注明细映射工作台 ORM（对应迁移 V287，spec consol-note-mapping-workbench 任务 1）。

* :class:`ConsolNoteTableMapping`     — 表对应：单体某张表 → 合并某张表（项目级人工确认）
* :class:`ConsolNoteWorkbenchDraft`   — 工作台草稿（项目 + 年度 + 节点 + 科目，CAS 版本号）
* :class:`ConsolNoteMappingTemplate`  — 规则模板（按科目打包表对应 + 行对应；仅自己 / 本项目组）

取值集合与 V287 的 CHECK 同源。行对应确认后仍落 V186 的规则 + 企业绑定（不另建存储）。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.consol_note_mapping_models import TEMPLATE_TYPES, _in_list

#: 规则模板共享范围：仅自己 / 本项目组（所属合并项目成员可见，可在自己其他合并项目引用）
MAPPING_TEMPLATE_SHARE_SCOPES: tuple[str, ...] = ("personal", "team")
SHARE_SCOPE_LABELS: dict[str, str] = {"personal": "仅自己", "team": "本项目组"}


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _user_fk(nullable: bool = True) -> Mapped[uuid.UUID | None]:
    return mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=nullable)


def _now_col() -> Mapped[datetime]:
    return mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=func.now())


class ConsolNoteTableMapping(Base):
    """表对应：某企业单体章节里的一张表（按表名归一化 + 同名第几张定位）→ 合并某张表。

    一张单体表可出现在多张合并表下（单体合表、合并拆表）。汇总读单体表时有确认的表对应就按它选表。
    """

    __tablename__ = "consol_note_table_mapping"

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    consol_section_id: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_node_key: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_project_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    standalone_note_section: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=text("''"))
    source_table_key: Mapped[str] = mapped_column(String(255), nullable=False)
    source_table_name: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=text("''"))
    source_table_ordinal: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, default=0, server_default=text("0"))
    match_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual", server_default=text("'manual'"))
    confirmed_by: Mapped[uuid.UUID | None] = _user_fk()
    confirmed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = _now_col()

    __table_args__ = (
        CheckConstraint("source_table_ordinal >= 0", name="ck_cntm_ordinal"),
        Index(
            "ux_cntm_active",
            "project_id", "year", "consol_section_id", "entity_node_key",
            "source_table_key", "source_table_ordinal",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
        Index(
            "idx_cntm_project_entity", "project_id", "year", "entity_node_key",
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
    )


class ConsolNoteWorkbenchDraft(Base):
    """工作台草稿。payload = ``{table_mappings: [...], row_mappings: [...]}``；version 做 CAS。"""

    __tablename__ = "consol_note_workbench_draft"

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
    )
    year: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    node_key: Mapped[str] = mapped_column(String(128), nullable=False)
    consol_parent: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'"))
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1, server_default=text("1"))
    updated_by: Mapped[uuid.UUID | None] = _user_fk()
    updated_at: Mapped[datetime] = _now_col()

    __table_args__ = (
        CheckConstraint("version > 0", name="ck_cnwd_version_positive"),
        Index("ux_cnwd_scope", "project_id", "year", "node_key", "consol_parent", unique=True),
    )


class ConsolNoteMappingTemplate(Base):
    """规则模板：按科目（``consol_parent``）打包表对应 + 行对应，不绑具体企业。

    payload = ``{table_mappings: [{standalone_section_title, source_table_key, consol_section_id}],
    row_mappings: [{consol_section_id, source_table_key, source_label, source_group,
    source_group_occurrence, target_row_id, target_canonical_name, mapping_action, ignore_reason}]}``。
    """

    __tablename__ = "consol_note_mapping_template"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    template_type: Mapped[str] = mapped_column(String(20), nullable=False)
    consol_parent: Mapped[str] = mapped_column(String(128), nullable=False)
    share_scope: Mapped[str] = mapped_column(
        String(20), nullable=False, default="personal", server_default=text("'personal'"))
    owner_user_id: Mapped[uuid.UUID | None] = _user_fk()
    owner_project_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'"))
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1, server_default=text("1"))
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    updated_by: Mapped[uuid.UUID | None] = _user_fk()
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col()
    is_deleted: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False, server_default=text("false"))

    __table_args__ = (
        CheckConstraint(_in_list("template_type", TEMPLATE_TYPES), name="ck_cnmt_template_type"),
        CheckConstraint(_in_list("share_scope", MAPPING_TEMPLATE_SHARE_SCOPES), name="ck_cnmt_share_scope"),
        CheckConstraint("share_scope <> 'team' OR owner_project_id IS NOT NULL", name="ck_cnmt_team_owner"),
        CheckConstraint("version > 0", name="ck_cnmt_version_positive"),
        Index("idx_cnmt_parent", "template_type", "consol_parent",
              postgresql_where=text("is_deleted = false"), sqlite_where=text("is_deleted = 0")),
        Index("idx_cnmt_owner_project", "owner_project_id",
              postgresql_where=text("is_deleted = false"), sqlite_where=text("is_deleted = 0")),
    )
