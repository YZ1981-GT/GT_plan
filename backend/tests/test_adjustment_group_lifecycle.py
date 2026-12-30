"""调整分录删除、回收站展示、恢复与永久删除均以分录组为单位。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.pagination import PaginationParams
from app.models.audit_platform_models import (
    AccountCategory,
    AccountChart,
    AccountDirection,
    AccountSource,
    Adjustment,
    AdjustmentEntry,
    AdjustmentType,
    TrialBalance,
)
from app.models.adjustment_review_models import (
    AdjustmentClientBooking,
    AdjustmentReviewTask,
    AdjustmentTreatmentEvent,
)
from app.models.audit_log_models import AuditChainHead, AuditLogEntry
from app.models.audit_platform_models import (
    AdjustmentCollaboration,
    AdjustmentCollaborationEvent,
    MisstatementType,
    UnadjustedMisstatement,
)
from app.models.base import Base, UserRole
from app.models.core import Notification, Project, ProjectStatus, ProjectType, User
from app.models.enterprise_linkage_models import AdjustmentEditingLock
from app.models.audit_platform_schemas import AdjustmentCreate, AdjustmentLineItem
from app.routers.recycle_bin import (
    batch_permanently_delete,
    list_recycle_bin,
    permanently_delete,
    restore_item,
)
from app.services.adjustment_service import AdjustmentService

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    # 永久删除连带清理组级工作流数据并写审计日志（spec trim-review-followup-closure R3）⇒ 这些表都要建
    tables = [
        User.__table__, Project.__table__, AccountChart.__table__,
        Adjustment.__table__, AdjustmentEntry.__table__, TrialBalance.__table__,
        AdjustmentReviewTask.__table__, AdjustmentClientBooking.__table__, AdjustmentTreatmentEvent.__table__,
        AdjustmentCollaboration.__table__, AdjustmentCollaborationEvent.__table__, AdjustmentEditingLock.__table__,
        Notification.__table__, UnadjustedMisstatement.__table__, AuditLogEntry.__table__, AuditChainHead.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        user = User(
            id=uuid.uuid4(), username="adj_lifecycle_admin", email="adj_lifecycle@test.local",
            hashed_password="x", role=UserRole.admin,
        )
        project = Project(
            id=uuid.uuid4(), name="【测试】调整组生命周期", client_name="【测试】调整组生命周期",
            project_type=ProjectType.annual, status=ProjectStatus.execution,
            company_code="913500001234567890", created_by=user.id,
        )
        db.add_all([user, project])
        await db.flush()
        for code, name, direction, category in [
            ("1001", "库存现金", AccountDirection.debit, AccountCategory.asset),
            ("6001", "主营业务收入", AccountDirection.credit, AccountCategory.revenue),
        ]:
            db.add(AccountChart(
                project_id=project.id, account_code=code, account_name=name,
                direction=direction, category=category, level=1, source=AccountSource.standard,
            ))
        await db.commit()
        yield db, user, project
    await engine.dispose()


async def _create_group(db: AsyncSession, user: User, project: Project):
    result = await AdjustmentService(db).create_entry(
        project.id,
        AdjustmentCreate(
            adjustment_type=AdjustmentType.aje,
            year=2025,
            description="组级删除恢复",
            line_items=[
                AdjustmentLineItem(standard_account_code="1001", debit_amount=Decimal("100")),
                AdjustmentLineItem(standard_account_code="6001", credit_amount=Decimal("100")),
            ],
        ),
        user.id,
    )
    await db.commit()
    return result


@pytest.mark.asyncio
async def test_delete_list_and_restore_operate_on_whole_group(world):
    db, user, project = world
    created = await _create_group(db, user, project)
    await AdjustmentService(db).delete_entry(
        project.id, created.entry_group_id, expected_revision=1, user_id=user.id,
    )
    await db.commit()

    rows = list((await db.execute(sa.select(Adjustment).where(
        Adjustment.entry_group_id == created.entry_group_id,
    ))).scalars().all())
    entries = list((await db.execute(sa.select(AdjustmentEntry).where(
        AdjustmentEntry.entry_group_id == created.entry_group_id,
    ))).scalars().all())
    assert len(rows) == len(entries) == 2
    assert all(row.is_deleted and row.deleted_at and row.updated_by == user.id for row in rows)
    assert all(row.is_deleted and row.deleted_at for row in entries)

    listing = await list_recycle_bin(
        item_type="adjustment", pagination=PaginationParams(page=1, page_size=20), db=db, user=user,
    )
    assert listing["total"] == 1
    assert len(listing["items"]) == 1
    assert listing["items"][0]["entry_group_id"] == str(created.entry_group_id)

    restored = await restore_item("adjustment", uuid.UUID(listing["items"][0]["id"]), db=db, user=user)
    assert restored["entry_group_id"] == str(created.entry_group_id)
    assert not any((await db.execute(sa.select(Adjustment.is_deleted).where(
        Adjustment.entry_group_id == created.entry_group_id,
    ))).scalars().all())
    assert not any((await db.execute(sa.select(AdjustmentEntry.is_deleted).where(
        AdjustmentEntry.entry_group_id == created.entry_group_id,
    ))).scalars().all())


@pytest.mark.asyncio
async def test_permanent_delete_removes_group_and_entries(world):
    db, user, project = world
    created = await _create_group(db, user, project)
    await AdjustmentService(db).delete_entry(project.id, created.entry_group_id, user_id=user.id)
    await db.commit()
    anchor = (await db.execute(sa.select(Adjustment).where(
        Adjustment.entry_group_id == created.entry_group_id,
    ))).scalars().first()

    result = await permanently_delete("adjustment", anchor.id, db=db, user=user)
    assert result["entry_group_id"] == str(created.entry_group_id)
    assert (await db.execute(sa.select(sa.func.count()).select_from(Adjustment).where(
        Adjustment.entry_group_id == created.entry_group_id,
    ))).scalar_one() == 0
    assert (await db.execute(sa.select(sa.func.count()).select_from(AdjustmentEntry).where(
        AdjustmentEntry.entry_group_id == created.entry_group_id,
    ))).scalar_one() == 0


# ── 永久删除连带清理组级工作流数据（spec trim-review-followup-closure R3）──────────────────


async def _seed_workflow(db: AsyncSession, user: User, project: Project, gid: uuid.UUID) -> dict[str, uuid.UUID]:
    """给分录组挂上复核任务、处理事件（含冲销链与客户入账）、协作、编辑锁、四类通知。

    通知：只涉及本组（删）；本组 + 一个还在的组的批量通知（保留）；本组 + 一个已不存在的组的批量通知（删）；
    别的已不存在的组的通知（本组永久删除时不动）。
    """
    other_gid = uuid.uuid4()
    live_gid = (await _create_group(db, user, project)).entry_group_id
    db.add(AdjustmentReviewTask(project_id=project.id, year=2025, entry_group_id=gid, status="approved",
                                submitted_by=user.id, decided_by=user.id))
    booking = AdjustmentClientBooking(project_id=project.id, year=2025, entry_group_id=gid, action="book",
                                      sequence=1, created_by=user.id)
    db.add(booking)
    await db.flush()
    first = AdjustmentTreatmentEvent(project_id=project.id, year=2025, entry_group_id=gid, sequence=1,
                                     action="include_in_working_tb", created_by=user.id)
    db.add(first)
    await db.flush()
    db.add(AdjustmentTreatmentEvent(project_id=project.id, year=2025, entry_group_id=gid, sequence=2,
                                    action="withdraw", reverses_event_id=first.id, created_by=user.id))
    db.add(AdjustmentTreatmentEvent(project_id=project.id, year=2025, entry_group_id=gid, sequence=3,
                                    action="client_booked", client_booking_id=booking.id, created_by=user.id))
    collab = AdjustmentCollaboration(project_id=project.id, year=2025, entry_group_id=gid,
                                     initiator_id=user.id, assignee_id=user.id)
    db.add(collab)
    await db.flush()
    db.add(AdjustmentCollaborationEvent(collaboration_id=collab.id, actor_id=user.id, event_type="assigned"))
    now = datetime.now(timezone.utc)  # 编辑锁的库默认值是 now()，SQLite 没有这个函数
    db.add(AdjustmentEditingLock(project_id=project.id, entry_group_id=gid, locked_by=user.id,
                                 acquired_at=now, heartbeat_at=now))
    single = Notification(recipient_id=user.id, message_type="adjustment.review_approved", title="已批准",
                          related_object_type="adjustment", related_object_id=gid,
                          notification_metadata={"entry_group_ids": [str(gid)]})
    multi = Notification(recipient_id=user.id, message_type="adjustment.review_submitted", title="两笔待复核",
                         related_object_type="adjustment", related_object_id=gid,
                         notification_metadata={"entry_group_ids": [str(gid), str(live_gid)]})
    # 批量通知的 related_object_id 只是第一组：本组排第二、两组都不在 ⇒ 也要删
    dead_multi = Notification(recipient_id=user.id, message_type="adjustment.review_submitted", title="两笔都删了",
                              related_object_type="adjustment", related_object_id=other_gid,
                              notification_metadata={"entry_group_ids": [str(other_gid), str(gid)]})
    unrelated = Notification(recipient_id=user.id, message_type="adjustment.review_approved", title="别的组",
                             related_object_type="adjustment", related_object_id=other_gid,
                             notification_metadata={"entry_group_ids": [str(other_gid)]})
    db.add_all([single, multi, dead_multi, unrelated])
    await db.commit()
    return {"multi": multi.id, "unrelated": unrelated.id, "live_gid": live_gid}


async def _count(db: AsyncSession, model, *where) -> int:
    return int((await db.execute(sa.select(sa.func.count()).select_from(model).where(*where))).scalar_one())


async def _soft_deleted_anchor(db: AsyncSession, user: User, project: Project):
    created = await _create_group(db, user, project)
    await AdjustmentService(db).delete_entry(project.id, created.entry_group_id, user_id=user.id)
    await db.commit()
    anchor = (await db.execute(sa.select(Adjustment).where(
        Adjustment.entry_group_id == created.entry_group_id,
    ))).scalars().first()
    return created.entry_group_id, anchor


async def _assert_group_records_cleared(db: AsyncSession, gid: uuid.UUID, kept: dict[str, uuid.UUID]) -> None:
    for model in (AdjustmentReviewTask, AdjustmentTreatmentEvent, AdjustmentClientBooking,
                  AdjustmentCollaboration, AdjustmentEditingLock):
        assert await _count(db, model, model.entry_group_id == gid) == 0, model.__tablename__
    assert await _count(db, AdjustmentCollaborationEvent) == 0
    left = set((await db.execute(sa.select(Notification.id))).scalars())
    assert left == {kept["multi"], kept["unrelated"]}, \
        "涉及的组都已不存在的通知删除；还有组在的批量通知、与本组无关的通知保留"


@pytest.mark.asyncio
async def test_permanent_delete_clears_group_workflow_records_and_audits(world):
    db, user, project = world
    gid, anchor = await _soft_deleted_anchor(db, user, project)
    kept = await _seed_workflow(db, user, project, gid)

    await permanently_delete("adjustment", anchor.id, db=db, user=user)

    await _assert_group_records_cleared(db, gid, kept)
    audit = (await db.execute(sa.select(AuditLogEntry).where(
        AuditLogEntry.action_type == "adjustment_group_purged"))).scalars().all()
    assert len(audit) == 1
    assert audit[0].object_type == "adjustment_group" and audit[0].object_id == gid
    assert audit[0].user_id == user.id
    assert audit[0].payload["adjustment_rows"] == 2
    cleared = audit[0].payload["cleared"]
    assert cleared == {"adjustment_treatment_events": 3, "adjustment_client_bookings": 1,
                       "adjustment_review_tasks": 1, "adjustment_collaboration_event": 1,
                       "adjustment_collaboration": 1, "adjustment_editing_locks": 1, "notifications": 2}


@pytest.mark.asyncio
async def test_batch_permanent_delete_clears_group_workflow_records(world):
    db, user, project = world
    gid, anchor = await _soft_deleted_anchor(db, user, project)
    kept = await _seed_workflow(db, user, project, gid)

    from app.routers.recycle_bin import BulkRequest

    result = await batch_permanently_delete(BulkRequest(ids=[anchor.id]), item_type="adjustment", db=db, user=user)
    assert result["success_count"] == 1, result
    await _assert_group_records_cleared(db, gid, kept)


@pytest.mark.asyncio
async def test_permanent_delete_refuses_group_turned_into_misstatement(world):
    """已转为未更正错报（错报行外键引用分录行）⇒ 409，分录与复核任务原样保留，不留半删状态。"""
    db, user, project = world
    gid, anchor = await _soft_deleted_anchor(db, user, project)
    await _seed_workflow(db, user, project, gid)
    db.add(UnadjustedMisstatement(project_id=project.id, year=2025, source_adjustment_id=anchor.id,
                                  misstatement_description="转错报", misstatement_amount=Decimal("100"),
                                  misstatement_type=list(MisstatementType)[0]))
    await db.commit()

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await permanently_delete("adjustment", anchor.id, db=db, user=user)
    assert exc.value.status_code == 409 and "未更正错报" in str(exc.value.detail)
    await db.rollback()
    assert await _count(db, Adjustment, Adjustment.entry_group_id == gid) == 2
    assert await _count(db, AdjustmentReviewTask, AdjustmentReviewTask.entry_group_id == gid) == 1


@pytest.mark.asyncio
async def test_orphan_records_found_and_purged(world):
    """存量清理：分录组行已被旧版永久删除（只删了分录行），复核任务 / 处理事件 / 通知还在 ⇒ 找出并按同一规则清理。

    只剩通知的分录组（通知没有项目列）只清通知（涉及的组都已不存在才删）；仍有分录行的组不算孤立、清理时拒绝。
    """
    from app.services.adjustment_group_purge import orphan_groups, purge_orphan_group

    db, user, project = world
    gid = uuid.uuid4()
    kept = await _seed_workflow(db, user, project, gid)
    notice_only = uuid.uuid4()
    db.add(Notification(recipient_id=user.id, message_type="adjustment.review_submitted", title="只剩通知",
                        related_object_type="adjustment", related_object_id=notice_only,
                        notification_metadata={"entry_group_ids": [str(notice_only)]}))
    live = await _create_group(db, user, project)  # 正常分录组：有复核任务也不算孤立
    db.add(AdjustmentReviewTask(project_id=project.id, year=2025, entry_group_id=live.entry_group_id,
                                status="pending", submitted_by=user.id))
    await db.commit()

    found = await orphan_groups(db)
    other_gid = (await db.execute(sa.select(Notification.related_object_id).where(
        Notification.id == kept["unrelated"]))).scalar_one()
    assert set(found) == {(project.id, gid), (None, notice_only), (None, other_gid)}

    for pid, g in found:
        await purge_orphan_group(db, pid, g)
    await db.commit()
    # 只剩「本组 + 还在的组」那条批量通知；别的组都已不存在的通知全部清掉
    await _assert_group_records_cleared(db, gid, {"multi": kept["multi"], "unrelated": kept["multi"]})
    assert await _count(db, AdjustmentReviewTask, AdjustmentReviewTask.entry_group_id == live.entry_group_id) == 1
    with pytest.raises(RuntimeError, match="仍有分录行"):
        await purge_orphan_group(db, project.id, live.entry_group_id)
