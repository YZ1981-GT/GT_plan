"""调整分录组永久删除时连带清理组级工作流数据（spec trim-review-followup-closure R3）。

回收站永久删除原先只删 ``adjustment_entries`` / ``adjustments``，复核任务（仍显示「已批准」）、处理事件、
客户入账、协作、编辑锁、通知都留下并指向已不存在的分录组（2026-12-30 陕西华氏端到端演练留痕）。

删：属于这个分录组的工作流数据 —— 复核任务（全部状态，含软删）、处理事件、客户入账、协作及其事件、编辑锁、
涉及的分录组都已不存在的通知。
留：试算表变更历史（试算表自己的历史，批准 / 撤回时试算表确实变过）、值来源（按科目记，不属于分录组）、
审计日志（哈希链不可删）、调整分录导入结果（导入任务的历史）；还有别的组在的批量通知（改写会动到别的组的提醒）。

这些表与分录组只靠裸 ``entry_group_id`` 关联、没有外键，数据库不会级联；这里按依赖顺序逐表删。
"""
from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: 处理事件的冲销链最长不会超过这么多层（每轮删掉没被别的事件冲销引用的那一层）
_MAX_EVENT_ROUNDS = 1000


def _uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


async def misstatement_refs(db: AsyncSession, project_id: Any, entry_group_id: Any) -> int:
    """引用本组调整行的未更正错报行数（含已软删：外键仍在，删分录行会失败）。"""
    from app.models.audit_platform_models import Adjustment, UnadjustedMisstatement

    rows = sa.select(Adjustment.id).where(
        Adjustment.project_id == _uuid(project_id), Adjustment.entry_group_id == _uuid(entry_group_id))
    return int((await db.execute(sa.select(sa.func.count()).select_from(UnadjustedMisstatement).where(
        UnadjustedMisstatement.source_adjustment_id.in_(rows)))).scalar() or 0)


async def _delete_treatment_events(db: AsyncSession, project_id: uuid.UUID, gid: uuid.UUID) -> int:
    from app.models.adjustment_review_models import AdjustmentTreatmentEvent as Ev

    other = Ev.__table__.alias("reversing")
    referenced = sa.select(sa.literal(1)).select_from(other).where(
        other.c.reverses_event_id == Ev.__table__.c.id).correlate(Ev.__table__)
    total = 0
    for _ in range(_MAX_EVENT_ROUNDS):
        result = await db.execute(sa.delete(Ev).where(
            Ev.project_id == project_id, Ev.entry_group_id == gid, ~sa.exists(referenced),
        ).execution_options(synchronize_session=False))
        removed = int(result.rowcount or 0)
        total += removed
        if removed == 0:
            break
    left = int((await db.execute(sa.select(sa.func.count()).select_from(Ev).where(
        Ev.project_id == project_id, Ev.entry_group_id == gid))).scalar() or 0)
    if left:
        raise RuntimeError(f"分录组 {gid} 的处理事件有 {left} 条删不掉（仍被其他分录组的事件冲销引用）")
    return total


async def _delete_dead_group_notifications(db: AsyncSession, gid: uuid.UUID) -> int:
    """删涉及本组、且涉及的分录组都已不存在的调整分录通知；还有别的组在的批量通知保留（不改写已发出的提醒）。

    批量通知的 ``related_object_id`` 只是第一组 ⇒ 按 ``metadata.entry_group_ids`` 文本包含本组找候选（PG / SQLite 通用）。
    """
    from app.models.audit_platform_models import Adjustment
    from app.models.core import Notification

    rows = (await db.execute(sa.select(
        Notification.id, Notification.related_object_id, Notification.notification_metadata).where(
        Notification.related_object_type == "adjustment",
        sa.or_(Notification.related_object_id == gid,
               sa.cast(Notification.notification_metadata, sa.Text).contains(str(gid)))))).all()
    ids = []
    for nid, related, meta in rows:
        groups = (meta or {}).get("entry_group_ids") if isinstance(meta, dict) else None
        involved = {str(g) for g in (groups or [])} | ({str(related)} if related else set())
        if str(gid) not in involved:
            continue
        alive = (await db.execute(sa.select(sa.func.count()).select_from(Adjustment).where(
            Adjustment.entry_group_id.in_([_uuid(g) for g in involved])))).scalar()
        if not alive:
            ids.append(nid)
    if not ids:
        return 0
    result = await db.execute(sa.delete(Notification).where(Notification.id.in_(ids))
                              .execution_options(synchronize_session=False))
    return int(result.rowcount or 0)


async def purge_group_records(db: AsyncSession, project_id: Any, entry_group_id: Any) -> dict[str, int]:
    """删除一个分录组的组级工作流数据，返回 ``{表名: 删除行数}``；只 flush 不提交，调用方统一提交。"""
    from app.models.adjustment_review_models import AdjustmentClientBooking, AdjustmentReviewTask
    from app.models.audit_platform_models import AdjustmentCollaboration, AdjustmentCollaborationEvent
    from app.models.enterprise_linkage_models import AdjustmentEditingLock

    pid, gid = _uuid(project_id), _uuid(entry_group_id)
    counts: dict[str, int] = {"adjustment_treatment_events": await _delete_treatment_events(db, pid, gid)}

    async def _delete(name: str, stmt) -> None:
        result = await db.execute(stmt.execution_options(synchronize_session=False))
        counts[name] = int(result.rowcount or 0)

    # 处理事件引用客户入账（RESTRICT）⇒ 事件删完再删入账
    await _delete("adjustment_client_bookings", sa.delete(AdjustmentClientBooking).where(
        AdjustmentClientBooking.project_id == pid, AdjustmentClientBooking.entry_group_id == gid))
    await _delete("adjustment_review_tasks", sa.delete(AdjustmentReviewTask).where(
        AdjustmentReviewTask.project_id == pid, AdjustmentReviewTask.entry_group_id == gid))
    collabs = sa.select(AdjustmentCollaboration.id).where(
        AdjustmentCollaboration.project_id == pid, AdjustmentCollaboration.entry_group_id == gid)
    await _delete("adjustment_collaboration_event", sa.delete(AdjustmentCollaborationEvent).where(
        AdjustmentCollaborationEvent.collaboration_id.in_(collabs)))
    await _delete("adjustment_collaboration", sa.delete(AdjustmentCollaboration).where(
        AdjustmentCollaboration.project_id == pid, AdjustmentCollaboration.entry_group_id == gid))
    await _delete("adjustment_editing_locks", sa.delete(AdjustmentEditingLock).where(
        AdjustmentEditingLock.project_id == pid, AdjustmentEditingLock.entry_group_id == gid))
    counts["notifications"] = await _delete_dead_group_notifications(db, gid)
    await db.flush()
    return counts


async def orphan_groups(db: AsyncSession) -> list[tuple[uuid.UUID | None, uuid.UUID]]:
    """分录组已没有任何 ``adjustments`` 行、却还留着组级工作流数据的 ``(项目, 分录组)``（存量清理用）。

    通知没有项目列：只剩通知的分录组项目记 None，只清通知。
    """
    from app.models.adjustment_review_models import (
        AdjustmentClientBooking, AdjustmentReviewTask, AdjustmentTreatmentEvent,
    )
    from app.models.audit_platform_models import Adjustment, AdjustmentCollaboration
    from app.models.core import Notification
    from app.models.enterprise_linkage_models import AdjustmentEditingLock

    groups: dict[uuid.UUID, uuid.UUID | None] = {}
    for model in (AdjustmentReviewTask, AdjustmentTreatmentEvent, AdjustmentClientBooking,
                  AdjustmentCollaboration, AdjustmentEditingLock):
        rows = (await db.execute(sa.select(model.project_id, model.entry_group_id).where(
            ~sa.exists(sa.select(sa.literal(1)).where(Adjustment.entry_group_id == model.entry_group_id)),
        ).distinct())).all()
        for pid, gid in rows:
            groups[_uuid(gid)] = _uuid(pid)
    for (gid,) in (await db.execute(sa.select(Notification.related_object_id).where(
        Notification.related_object_type == "adjustment", Notification.related_object_id.is_not(None),
        ~sa.exists(sa.select(sa.literal(1)).where(Adjustment.entry_group_id == Notification.related_object_id)),
    ).distinct())).all():
        groups.setdefault(_uuid(gid), None)
    return sorted(((pid, gid) for gid, pid in groups.items()), key=lambda x: (str(x[0]), str(x[1])))


async def purge_orphan_group(db: AsyncSession, project_id: uuid.UUID | None, entry_group_id: uuid.UUID) -> dict[str, int]:
    """清理一个孤立分录组的组级数据；项目未知（只剩通知）只清通知。分录组仍有行时拒绝。"""
    from app.models.audit_platform_models import Adjustment

    gid = _uuid(entry_group_id)
    if (await db.execute(sa.select(sa.func.count()).select_from(Adjustment).where(
            Adjustment.entry_group_id == gid))).scalar():
        raise RuntimeError(f"分录组 {gid} 仍有分录行，不是孤立记录")
    if project_id is None:
        counts = {"notifications": await _delete_dead_group_notifications(db, gid)}
        await db.flush()
        return counts
    return await purge_group_records(db, project_id, gid)
