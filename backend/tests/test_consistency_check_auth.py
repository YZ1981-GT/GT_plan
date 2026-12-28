"""一致性校验路由的鉴权与只读契约（spec dashboard-consistency-gate-source 任务 3 / R5）。

- 非项目成员 GET / POST 都 403（原先只校验登录，任何登录用户可查别的项目的一致性结果）；
- POST 不再 commit（检查只读：门禁用保存点，服务层只 flush/读）；
- 成员（readonly）200。

sqlite 内存世界只建最小表集；权限走真实 ``require_project_access`` →
``assert_project_permission``（非 admin 按成员行判定，无成员行 ⇒ 403）。
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.base import Base

_PID = uuid.uuid4()
_YEAR = 2025

# 门禁在 sqlite 世界会跑到的部分表：项目 / 用户 / 成员行 + 门禁会查的核心表（缺失表按异常落成 error 状态，不挡鉴权断言）
_TABLES = None  # 全量建（Base.metadata），sqlite 建表快


class _Member:
    id = uuid.uuid4()
    username = "member_t"
    role = type("R", (), {"value": "auditor"})()
    is_active = True
    is_deleted = False


class _Outsider:
    id = uuid.uuid4()
    username = "outsider_t"
    role = type("R", (), {"value": "auditor"})()
    is_active = True
    is_deleted = False


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        from app.models.base import ProjectStatus
        from app.models.core import Project, ProjectUser, User

        from app.models.base import UserRole
        admin = User(id=uuid.uuid4(), username="admin_t", email="admin_t@test.local", hashed_password="x",
                     role=UserRole.admin, is_active=True, is_deleted=False)
        member = User(id=_Member.id, username=_Member.username, email="member_t@test.local", hashed_password="x",
                      role=UserRole.auditor, is_active=True, is_deleted=False)
        outsider = User(id=_Outsider.id, username=_Outsider.username, email="outsider_t@test.local", hashed_password="x",
                        role=UserRole.auditor, is_active=True, is_deleted=False)
        project = Project(
            id=_PID, name="【测试】一致性鉴权", client_name="【测试】一致性鉴权",
            status=ProjectStatus.execution, template_type="soe", report_scope="standalone",
            audit_year=_YEAR,
        )
        db.add_all([admin, member, outsider, project])
        await db.flush()
        db.add(ProjectUser(project_id=_PID, user_id=_Member.id, role="auditor",
                           permission_level="readonly", is_deleted=False))
        await db.flush()
        yield db
    await engine.dispose()


def _build_app(db: AsyncSession, current_user) -> FastAPI:
    from app.core.database import get_db
    from app.deps import get_current_user
    from app.routers.consistency import router

    app = FastAPI()
    app.include_router(router)

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: current_user
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", [
    ("GET", f"/api/projects/{_PID}/consistency-check"),
    ("POST", f"/api/projects/{_PID}/consistency-check/run"),
])
async def test_outsider_is_403(world, method, path):
    """非项目成员（只登录）访问 GET / POST 一致性校验 ⇒ 403（R5.1）。"""
    from app.models.core import User

    user = await world.get(User, _Outsider.id)
    app = _build_app(world, user)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.request(method, path, params={"year": _YEAR})
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_member_can_read(world):
    """项目成员（readonly）GET 200，返回门禁形状（counts / total / checks 带 status）。"""
    from app.models.core import User

    user = await world.get(User, _Member.id)
    app = _build_app(world, user)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get(f"/api/projects/{_PID}/consistency-check", params={"year": _YEAR})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["project_id"] == str(_PID)
    assert {"passed", "failed", "not_executed", "not_applicable", "error"} <= set(body["counts"].keys())
    assert body["total"] == len(body["checks"])
    assert all("status" in c for c in body["checks"])


@pytest.mark.asyncio
async def test_post_does_not_commit(world):
    """POST 只读：不 commit（门禁用保存点；服务层无写库动作），200 正常返回。"""
    from app.models.core import User

    user = await world.get(User, _Member.id)
    app = _build_app(world, user)

    committed = []

    async def _spy_commit():
        committed.append(True)

    world.commit = _spy_commit  # type: ignore[method-assign]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.post(f"/api/projects/{_PID}/consistency-check/run", params={"year": _YEAR})
    assert resp.status_code == 200, resp.text
    assert committed == [], "POST 一致性校验不应 commit（检查只读）"
