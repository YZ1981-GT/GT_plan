"""附注模板口径单一读取入口。

生成、底稿披露拉取和合并单体来源都读取向导 ``basic_info.template_type``；
``projects.template_type`` 不再参与这些链路的运行时判定。
"""
from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project
from app.services.standard_unification_service import wizard_basic_info_data


def normalize_active_note_template_type(value: object) -> str:
    return value if isinstance(value, str) and value else "soe"


def _template_type(wizard_state: dict | None) -> str:
    return normalize_active_note_template_type(wizard_basic_info_data(wizard_state).get("template_type"))


async def resolve_active_note_template_types(
    db: AsyncSession,
    project_ids: Iterable[UUID],
) -> dict[UUID, str]:
    """批量只读解析项目附注口径；本函数不回填或 flush 子项目。"""
    ids = list(dict.fromkeys(project_ids))
    if not ids:
        return {}
    rows = (await db.execute(
        sa.select(Project.id, Project.wizard_state).where(
            Project.id.in_(ids), Project.is_deleted == sa.false(),
        )
    )).all()
    return {row.id: _template_type(row.wizard_state) for row in rows}


async def resolve_active_note_template_type(db: AsyncSession, project_id: UUID) -> str:
    """解析单个项目附注口径；项目不存在时保持历史默认 ``soe``。"""
    return (await resolve_active_note_template_types(db, [project_id])).get(project_id, "soe")


__all__ = [
    "normalize_active_note_template_type",
    "resolve_active_note_template_type",
    "resolve_active_note_template_types",
]
