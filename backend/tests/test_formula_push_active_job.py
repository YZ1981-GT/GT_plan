"""「本人进行中的公式推送任务」查询：页面刷新后据此恢复进度条。

口径与按 id 取任务（get_job_snapshot）一致：只看本人发起的；只看未结束的；只看公式推送这一类；
同时有多个时取最近排队的。端点走项目级鉴权（readonly）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.base import Base
from app.models.core import Project, User  # noqa: F401 - 注册 FK 目标
from app.models.platform_job_models import PlatformJob, PlatformJobAttempt
from app.services import platform_job_service as jobs
from app.services.formula_push.durable_job_executor import OPERATION

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
if hasattr(SQLiteTypeCompiler, "visit_uuid"):
    SQLiteTypeCompiler.visit_UUID = SQLiteTypeCompiler.visit_uuid


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: Base.metadata.create_all(
            sync, tables=[PlatformJob.__table__, PlatformJobAttempt.__table__]))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _job(db, *, project, actor, key, operation=OPERATION, status=None, queued_offset=0):
    job, _ = await jobs.create_or_get_job(
        db, operation=operation, project_id=project, actor_id=actor,
        idempotency_key=key, payload_ref={"year": 2025, "wp_codes": None}, progress_total=1,
    )
    values = {"queued_at": datetime.now(timezone.utc) + timedelta(seconds=queued_offset)}
    if status:
        values["status"] = status
        if status in jobs.TERMINAL_STATUSES:
            values["finished_at"] = datetime.now(timezone.utc)
    await db.execute(sa.update(PlatformJob).where(PlatformJob.id == job.id).values(**values))
    await db.commit()
    return job


@pytest.mark.asyncio
async def test_returns_latest_unfinished_push_job_of_this_actor(factory):
    project, actor, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        await _job(db, project=project, actor=actor, key="done", status="succeeded", queued_offset=30)
        await _job(db, project=project, actor=actor, key="older", status="queued", queued_offset=-60)
        newest = await _job(db, project=project, actor=actor, key="newest", status="running", queued_offset=10)
        await _job(db, project=project, actor=other, key="someone-else", status="running", queued_offset=50)
        await _job(db, project=project, actor=actor, key="export", operation="workpaper_pack_export",
                   status="running", queued_offset=40)
        await _job(db, project=uuid.uuid4(), actor=actor, key="other-project", status="running", queued_offset=60)

        snap = await jobs.get_active_job_snapshot(db, project_id=project, actor_id=actor, operation=OPERATION)
    assert snap is not None
    assert snap["job_id"] == str(newest.id)
    assert snap["status"] == "running"


@pytest.mark.asyncio
async def test_retry_wait_counts_as_active_and_terminal_does_not(factory):
    project, actor = uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        for i, status in enumerate(("succeeded", "failed", "cancelled")):
            await _job(db, project=project, actor=actor, key=f"t{i}", status=status)
        assert await jobs.get_active_job_snapshot(db, project_id=project, actor_id=actor, operation=OPERATION) is None
        waiting = await _job(db, project=project, actor=actor, key="wait", status="retry_wait")
        snap = await jobs.get_active_job_snapshot(db, project_id=project, actor_id=actor, operation=OPERATION)
    assert snap["job_id"] == str(waiting.id)


@pytest.mark.asyncio
async def test_endpoint_uses_current_user_and_project_scope(factory, monkeypatch):
    """端点真发请求：取当前用户的任务；没有时 job 为 null；鉴权依赖是项目级 readonly。"""
    from app.core.database import get_db
    from app.deps import get_current_user
    from app.routers import formula_push as route

    project, actor = uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        job = await _job(db, project=project, actor=actor, key="mine", status="queued")

    user = SimpleNamespace(id=actor, role="admin", is_active=True, is_deleted=False)
    seen: list[str] = []

    async def fake_access(db_, current_user, project_id, level):  # 替身：记录被校验的项目与级别（真实签名）
        seen.append(f"{project_id}:{level}")
        return current_user

    monkeypatch.setattr("app.deps.assert_project_permission", fake_access, raising=False)
    app = FastAPI()
    app.include_router(route.router)

    async def _db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        hit = await client.get(f"/api/projects/{project}/formula-push/active-job")
        empty = await client.get(f"/api/projects/{uuid.uuid4()}/formula-push/active-job")
    assert hit.status_code == 200, hit.text
    assert hit.json()["job"]["job_id"] == str(job.id)
    assert empty.status_code == 200 and empty.json() == {"job": None}
    assert seen and all(s.endswith(":readonly") for s in seen) and seen[0].startswith(str(project))
