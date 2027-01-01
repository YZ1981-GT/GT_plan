"""一键抽凭快照（spec voucher-sampling-batch-hardening R3）。

- 同一确认任务同一底稿只建一份写前快照；某张表回滚后同底稿下一张表照样补建；不同任务各建一份。
- 超过份数时先删自动类快照，手工 / 签字版本留下。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import voucher_sampling_batch_plan as bp
from app.services.version_trail_service import VersionTrailService
from app.services.voucher_sampling_plan import batch_job_id

WP = uuid.uuid4()
PID = uuid.uuid4()
USER = uuid.uuid4()


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.execute(sa.text(
            "CREATE TABLE workpaper_snapshots (id TEXT PRIMARY KEY, workpaper_id TEXT, snapshot_type TEXT, "
            "description TEXT, created_at TIMESTAMP)"))
    async with sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _insert(db, kind, when, description=None):
    await db.execute(sa.text("INSERT INTO workpaper_snapshots VALUES (:id, :wp, :k, :d, :t)"),
                     {"id": str(uuid.uuid4()), "wp": str(WP), "k": kind, "d": description, "t": when})


async def _kinds(db):
    rows = await db.execute(sa.text("SELECT snapshot_type FROM workpaper_snapshots ORDER BY created_at"))
    return [r[0] for r in rows]


@pytest.fixture
def fake_create(monkeypatch, db):
    """create_snapshot 本身另有测试；这里只记录建了几份、按说明落一行，供去重查询读到。"""
    calls = []

    async def create(*, db, project_id, workpaper_id, user_id, snapshot_type, description=None):
        calls.append(description)
        await _insert(db, snapshot_type, datetime(2027, 1, 1) + timedelta(seconds=len(calls)), description)

    monkeypatch.setattr(VersionTrailService, "create_snapshot_fire_and_forget", staticmethod(create))
    return calls


@pytest.mark.asyncio
async def test_one_snapshot_per_workpaper_per_job(db, fake_create):
    token = batch_job_id.set("job-1")
    try:
        for _table in range(3):  # 同一底稿三张抽凭表
            await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
    finally:
        batch_job_id.reset(token)
    assert len(fake_create) == 1 and "job-1" in fake_create[0]


@pytest.mark.asyncio
async def test_rolled_back_table_does_not_suppress_next_snapshot(db, fake_create):
    token = batch_job_id.set("job-2")
    try:
        nested = await db.begin_nested()
        await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
        await nested.rollback()  # 这张表失败，它建的快照一起回滚
        await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
    finally:
        batch_job_id.reset(token)
    assert len(fake_create) == 2
    assert (await db.scalar(sa.text("SELECT COUNT(*) FROM workpaper_snapshots"))) == 1


@pytest.mark.asyncio
async def test_each_job_and_outside_jobs_snapshot(db, fake_create):
    for job in ("job-a", "job-b"):
        token = batch_job_id.set(job)
        try:
            await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
        finally:
            batch_job_id.reset(token)
    await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
    await bp.snapshot_before_write(db, project_id=PID, wp_id=WP, user_id=USER)
    assert len(fake_create) == 4


@pytest.mark.asyncio
async def test_lifecycle_trims_automatic_snapshots_before_manual(db):
    base = datetime(2026, 12, 1)
    for i, kind in enumerate(["manual", "review_sign", "auto_sampling", "auto", "auto_import"]):
        await _insert(db, kind, base + timedelta(days=i))
    removed = await VersionTrailService.enforce_lifecycle(db, str(WP), max_snapshots=5)
    assert removed == 1
    # 最旧的是手工快照，但先删的是最旧的自动类
    assert await _kinds(db) == ["manual", "review_sign", "auto", "auto_import"]


@pytest.mark.asyncio
async def test_lifecycle_falls_back_to_oldest_when_no_automatic_left(db):
    base = datetime(2026, 12, 1)
    for i, kind in enumerate(["manual", "review_sign", "manual", "status_change", "manual", "manual"]):
        await _insert(db, kind, base + timedelta(days=i))
    removed = await VersionTrailService.enforce_lifecycle(db, str(WP), max_snapshots=5)
    assert removed == 2
    assert await _kinds(db) == ["manual", "status_change", "manual", "manual"]
