"""自动任务授权主体解析（ADR-CAFC-006 §身份）。

事件触发的 durable job 需要一个真实用户身份来跑 headless 刷新（令牌、鉴权门禁）。
解析顺序：
  1. ``EventPayload.actor_id``（操作人自己填的，优先级最高）
  2. ``project.created_by``（项目创建者，仍在册且具 edit 权限）
  3. 当前项目活跃 partner / manager 中第一个具 edit 权限的

找不到时返回 None；**绝不使用全局 admin**。
"""
from __future__ import annotations

import logging
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project, User

logger = logging.getLogger(__name__)


async def resolve_task_actor(
    db: AsyncSession,
    project_id: UUID,
    *,
    event_actor_id: UUID | None = None,
) -> UUID | None:
    """返回一个仍在册、未停用、具项目 edit 权限的用户 ID；找不到返回 None。"""
    if event_actor_id is not None:
        if await _can_edit(db, event_actor_id, project_id):
            return event_actor_id
        logger.info("事件 actor_id %s 不具 edit 权限，退回查找项目创建者", event_actor_id)

    project = await db.get(Project, project_id)
    if project is None or project.is_deleted:
        return None

    created_by = getattr(project, "created_by", None)
    if created_by is not None and await _can_edit(db, created_by, project_id):
        return created_by

    # 按项目成员中 partner / manager 角色查找（角色数值越小越高级）
    from app.models.staff_models import ProjectAssignment

    rows = (await db.execute(
        sa.select(ProjectAssignment.staff_id)
        .where(
            ProjectAssignment.project_id == project_id,
            ProjectAssignment.is_deleted == sa.false(),
            ProjectAssignment.role.in_(["partner", "manager", "signing_partner"]),
        )
        .order_by(ProjectAssignment.role, ProjectAssignment.created_at)
    )).scalars().all()
    for staff_id in rows:
        user_id = await _staff_to_user(db, staff_id)
        if user_id is not None and await _can_edit(db, user_id, project_id):
            return user_id

    return None


async def _can_edit(db: AsyncSession, user_id: UUID, project_id: UUID) -> bool:
    """快速检查：用户存在、未停用、在项目成员表或是 admin。"""
    user = (await db.execute(
        sa.select(User.id, User.is_active, User.role).where(User.id == user_id)
    )).first()
    if user is None or not user.is_active:
        return False
    if user.role == "admin":
        return True
    from app.models.staff_models import ProjectAssignment

    member = (await db.execute(
        sa.select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == project_id,
            ProjectAssignment.is_deleted == sa.false(),
            sa.or_(
                ProjectAssignment.staff_id == user_id,
                # staff_members.account_id = user_id 的关联
            ),
        ).limit(1)
    )).scalar_one_or_none()
    return member is not None


async def _staff_to_user(db: AsyncSession, staff_id: UUID) -> UUID | None:
    """staff_members.account_id → user_id。"""
    try:
        row = (await db.execute(
            sa.text("SELECT account_id FROM staff_members WHERE id = :sid AND is_deleted = false"),
            {"sid": str(staff_id)},
        )).first()
        return UUID(str(row[0])) if row and row[0] else None
    except Exception:  # noqa: BLE001
        return None
