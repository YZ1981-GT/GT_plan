"""合并附注明细模板写端点鉴权（DFIX 八-8）。

原状：4 个写端点（追加版本 / 改可见范围 / 软删除 / 检测删除行）只挂 get_current_user，
任何登录用户都能给别的项目在用的模板追加版本、改可见范围、删除模板。
现行：端点经 _gate_template_write 反查绑定项目后走生产 assert_project_permission；
未被任何项目绑定的模板只许创建者本人或 admin 改。

做法同 test_adjustment_review_permission（memory 铁律：鉴权测试必须测「该放行的角色真能用」）：
不替换门禁，override 内层 get_current_user / get_db，让真实判定跑起来；
身份是权限世界里的真实用户 + 真实成员行。
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.deps import get_current_user
from app.models.base import Base, PermissionLevel, ProjectStatus, ProjectUserRole, UserRole
from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplate,
    ConsolNoteDetailTemplateVersion,
    ConsolNoteTemplateBinding,
)
from app.models.core import Project, ProjectUser, User
from app.routers.consol_note_detail_templates import router as cndt_router

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_PROJECT_ID = uuid.UUID("5a1d0c3e-7b2f-4e61-9c84-2f0d6b9a1e11")
_SECTION = "五-5-1"


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    eng = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(eng.sync_engine, "connect")
    def _enable_fk(dbapi_conn, _rec):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await eng.dispose()


async def _seed_project(db: AsyncSession, *, status: ProjectStatus = ProjectStatus.execution) -> Project:
    project = Project(
        id=_PROJECT_ID,
        name="模板门禁测试_2025",
        client_name="门禁测试",
        audit_year=2025,
        audit_period_end=date(2025, 12, 31),
        status=status,
    )
    db.add(project)
    await db.flush()
    return project


async def _seed_user(db: AsyncSession, *, username: str, role: UserRole) -> User:
    user = User(
        id=uuid.uuid4(),
        username=username,
        email=f"{username}@test.com",
        hashed_password="x",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


async def _seed_member(db: AsyncSession, user: User, project: Project, level: PermissionLevel) -> None:
    db.add(ProjectUser(
        id=uuid.uuid4(),
        project_id=project.id,
        user_id=user.id,
        role=ProjectUserRole.auditor,
        permission_level=level,
    ))
    await db.flush()


async def _seed_template(db: AsyncSession, *, created_by: User | None) -> tuple[ConsolNoteDetailTemplate, ConsolNoteDetailTemplateVersion]:
    """种一个模板 + v1，返回 (template, version)。"""
    tmpl = ConsolNoteDetailTemplate(
        id=uuid.uuid4(),
        template_type="soe",
        section_id=_SECTION,
        name="测试模板",
        visibility="project",
        created_by=created_by.id if created_by else None,
    )
    db.add(tmpl)
    await db.flush()
    version = ConsolNoteDetailTemplateVersion(
        id=uuid.uuid4(),
        template_id=tmpl.id,
        version_number=1,
        rows=[{"target_row_id": str(uuid.uuid4()), "canonical_name": "合计", "row_type": "total"}],
        change_note="初始版本",
        created_by=created_by.id if created_by else None,
    )
    db.add(version)
    await db.flush()
    return tmpl, version


async def _seed_binding(db: AsyncSession, project: Project, version: ConsolNoteDetailTemplateVersion) -> None:
    db.add(ConsolNoteTemplateBinding(
        id=uuid.uuid4(),
        project_id=project.id,
        section_id=_SECTION,
        template_version_id=version.id,
    ))
    await db.flush()


def _make_app(db: AsyncSession, user: User) -> FastAPI:
    app = FastAPI()
    app.include_router(cndt_router)

    async def _override_db():
        yield db

    async def _override_user():
        return user

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    return app


def _versions_url(template_id: uuid.UUID) -> str:
    return f"/api/consol-note-templates/{template_id}/versions"


_ADD_VERSION_BODY = {"rows": [{"canonical_name": "合计", "row_type": "total"}]}


# ══════════════════════════════════════════════════════════════════════════
# 写端点 × 身份（追加版本为代表；删除/可见范围/检测同门禁，抽测一条）
# ══════════════════════════════════════════════════════════════════════════


class TestAddVersionGate:
    @pytest.mark.asyncio
    async def test_edit_member_can_add_version(self, db: AsyncSession):
        """edit 级成员（经理）→ 放行，版本真的追加成功。"""
        project = await _seed_project(db)
        user = await _seed_user(db, username="mgr", role=UserRole.auditor)
        await _seed_member(db, user, project, PermissionLevel.edit)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 200, f"edit 成员应放行，实得 {resp.status_code}: {resp.text[:300]}"
        assert resp.json()["version_number"] == 2

    @pytest.mark.asyncio
    async def test_review_member_cannot_add_version(self, db: AsyncSession):
        """review 级成员（质控）→ 403，版本不追加。"""
        project = await _seed_project(db)
        user = await _seed_user(db, username="qc", role=UserRole.qc)
        await _seed_member(db, user, project, PermissionLevel.review)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 403, f"review 成员应 403，实得 {resp.status_code}"

    @pytest.mark.asyncio
    async def test_non_member_cannot_add_version(self, db: AsyncSession):
        """非成员（无成员行）→ 403。"""
        project = await _seed_project(db)
        user = await _seed_user(db, username="outsider", role=UserRole.auditor)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 403, f"非成员应 403，实得 {resp.status_code}"

    @pytest.mark.asyncio
    async def test_admin_can_add_version(self, db: AsyncSession):
        """admin → 放行（跳过项目级判定）。"""
        project = await _seed_project(db)
        admin = await _seed_user(db, username="admin", role=UserRole.admin)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, admin)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 200, f"admin 应放行，实得 {resp.status_code}: {resp.text[:300]}"


class TestUnboundTemplateGate:
    @pytest.mark.asyncio
    async def test_creator_can_modify_unbound_template(self, db: AsyncSession):
        """未绑定项目的模板：创建者本人 → 放行。"""
        creator = await _seed_user(db, username="creator", role=UserRole.auditor)
        tmpl, _version = await _seed_template(db, created_by=creator)
        await db.commit()

        app = _make_app(db, creator)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 200, f"创建者应放行，实得 {resp.status_code}: {resp.text[:300]}"

    @pytest.mark.asyncio
    async def test_other_member_cannot_modify_unbound_template(self, db: AsyncSession):
        """未绑定项目的模板：其他项目成员（非创建者）→ 403。"""
        project = await _seed_project(db)
        outsider = await _seed_user(db, username="outsider", role=UserRole.auditor)
        await _seed_member(db, outsider, project, PermissionLevel.edit)
        creator = await _seed_user(db, username="creator", role=UserRole.auditor)
        tmpl, _version = await _seed_template(db, created_by=creator)
        await db.commit()

        app = _make_app(db, outsider)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 403, f"非创建者应 403，实得 {resp.status_code}"

    @pytest.mark.asyncio
    async def test_admin_can_modify_unbound_template(self, db: AsyncSession):
        """未绑定项目的模板：admin → 放行。"""
        creator = await _seed_user(db, username="creator", role=UserRole.auditor)
        admin = await _seed_user(db, username="admin", role=UserRole.admin)
        tmpl, _version = await _seed_template(db, created_by=creator)
        await db.commit()

        app = _make_app(db, admin)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(_versions_url(tmpl.id), json=_ADD_VERSION_BODY)
        assert resp.status_code == 200, f"admin 应放行，实得 {resp.status_code}: {resp.text[:300]}"


class TestDeleteAndVisibilityGate:
    """删除与可见范围端点同门禁，各抽一条确认接线一致。"""

    @pytest.mark.asyncio
    async def test_review_member_cannot_delete(self, db: AsyncSession):
        project = await _seed_project(db)
        user = await _seed_user(db, username="qc", role=UserRole.qc)
        await _seed_member(db, user, project, PermissionLevel.review)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.delete(f"/api/consol-note-templates/{tmpl.id}")
        assert resp.status_code == 403, f"review 成员删除应 403，实得 {resp.status_code}"

    @pytest.mark.asyncio
    async def test_edit_member_can_change_visibility(self, db: AsyncSession):
        project = await _seed_project(db)
        user = await _seed_user(db, username="mgr", role=UserRole.auditor)
        await _seed_member(db, user, project, PermissionLevel.edit)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.put(
                f"/api/consol-note-templates/{tmpl.id}/visibility",
                json={"visibility": "firm"},
            )
        assert resp.status_code == 200, f"edit 成员改可见范围应放行，实得 {resp.status_code}: {resp.text[:300]}"


class TestCheckRowDeletionGate:
    """检测删除行影响是只读级门禁（readonly 成员可用）。"""

    @pytest.mark.asyncio
    async def test_readonly_member_can_check(self, db: AsyncSession):
        project = await _seed_project(db)
        user = await _seed_user(db, username="reader", role=UserRole.readonly)
        await _seed_member(db, user, project, PermissionLevel.readonly)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                f"/api/consol-note-templates/{tmpl.id}/check-row-deletion",
                json={"target_row_ids": [version.rows[0]["target_row_id"]]},
            )
        assert resp.status_code == 200, f"readonly 成员检测应放行，实得 {resp.status_code}: {resp.text[:300]}"

    @pytest.mark.asyncio
    async def test_non_member_cannot_check(self, db: AsyncSession):
        project = await _seed_project(db)
        user = await _seed_user(db, username="outsider", role=UserRole.auditor)
        tmpl, version = await _seed_template(db, created_by=None)
        await _seed_binding(db, project, version)
        await db.commit()

        app = _make_app(db, user)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                f"/api/consol-note-templates/{tmpl.id}/check-row-deletion",
                json={"target_row_ids": [version.rows[0]["target_row_id"]]},
            )
        assert resp.status_code == 403, f"非成员检测应 403，实得 {resp.status_code}"