"""创建者可见本项目底稿（spec batch-project-authorization-and-lock-hardening R8）。

被测：``effective_scope.resolve_member_scope``——创建者只要有成员行就按主管待遇，
被移出团队后不再放行。
"""
from __future__ import annotations

import uuid

import pytest

from app.models.base import PermissionLevel, ProjectUserRole, UserRole
from app.models.core import Project, ProjectUser, User
from app.models.staff_models import ProjectAssignment, StaffMember

pytest_plugins = ("tests._batch_project_fixtures",)


def _user(name: str, role: UserRole = UserRole.manager) -> User:
    return User(username=name, email=f"{name}@t.example", hashed_password="x", role=role, is_active=True)


def _project(name: str, *, created_by: uuid.UUID | None = None) -> Project:
    return Project(
        name=f"【测试】{name}", client_name=f"【测试】{name}", short_name=name,
        audit_year=2090, report_scope="standalone", created_by=created_by,
    )


@pytest.mark.asyncio
async def test_creator_without_assignments_is_supervisor(db):
    """创建者没有人员档案和委派，只有 manager/edit 成员行 → 主管看全部循环。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    user = _user("creator_mgr")
    db.add(user)
    await db.flush()
    project = _project("创建者可见", created_by=user.id)
    db.add(project)
    await db.flush()
    db.add(ProjectUser(project_id=project.id, user_id=user.id,
                       role=ProjectUserRole.manager, permission_level=PermissionLevel.edit))
    await db.commit()

    scope = await resolve_member_scope(db, project.id, user.id)
    assert scope.is_supervisor is True
    assert scope.is_member is True
    assert "A" in scope.cycles and "N" in scope.cycles


@pytest.mark.asyncio
async def test_creator_removed_from_team_loses_supervisor(db):
    """创建者被移出团队（成员行全部软删）⇒ 不再按创建者放行。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    user = _user("creator_gone")
    db.add(user)
    await db.flush()
    project = _project("被移出团队", created_by=user.id)
    db.add(project)
    await db.flush()
    member = ProjectUser(project_id=project.id, user_id=user.id,
                         role=ProjectUserRole.manager, permission_level=PermissionLevel.edit)
    db.add(member)
    await db.commit()
    member.is_deleted = True
    await db.commit()

    scope = await resolve_member_scope(db, project.id, user.id)
    assert scope.is_supervisor is False
    assert scope.is_member is False


@pytest.mark.asyncio
@pytest.mark.parametrize("member_role", [ProjectUserRole.manager, ProjectUserRole.partner,
                                         ProjectUserRole.qc, ProjectUserRole.eqcr])
async def test_non_creator_supervisor_member_without_assignments_is_supervisor(db, member_role):
    """非创建者、只有一行主管角色成员行、没有委派 → 主管（2026-12-22 用户裁定，原先判受限）。

    真库实测：重药安徽 role_manager 只有成员行，试算表 0 行、附注 0 节、调整分录 0 笔，却能批准调整分录。
    """
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    creator, other = _user("actual_creator"), _user(f"member_{member_role.value}")
    db.add_all([creator, other])
    await db.flush()
    project = _project(f"他人创建_{member_role.value}", created_by=creator.id)
    db.add(project)
    await db.flush()
    db.add(ProjectUser(project_id=project.id, user_id=other.id,
                       role=member_role, permission_level=PermissionLevel.edit))
    await db.commit()

    scope = await resolve_member_scope(db, project.id, other.id)
    assert scope.is_supervisor is True
    assert scope.is_member is True
    assert "A" in scope.cycles and "N" in scope.cycles


@pytest.mark.asyncio
async def test_non_creator_auditor_member_without_assignments_stays_restricted(db):
    """成员行是审计员、没有委派 → 仍受限，范围 = 成员行扩大的循环。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    creator, other = _user("creator_a"), _user("auditor_member", UserRole.auditor)
    db.add_all([creator, other])
    await db.flush()
    project = _project("审计员成员", created_by=creator.id)
    db.add(project)
    await db.flush()
    db.add(ProjectUser(project_id=project.id, user_id=other.id, role=ProjectUserRole.auditor,
                       permission_level=PermissionLevel.edit, scope_cycles="D,E"))
    await db.commit()

    scope = await resolve_member_scope(db, project.id, other.id)
    assert scope.is_supervisor is False
    assert scope.cycles == frozenset({"D", "E"})


@pytest.mark.asyncio
async def test_manager_member_with_auditor_assignment_follows_assignment(db):
    """成员行写经理、委派写审计员 → 委派说了算，受限。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    creator, other = _user("creator_b"), _user("mixed_member")
    staff = StaffMember(name="审计员档案", employee_no="CV-2")
    db.add_all([creator, other, staff])
    await db.flush()
    staff.user_id = other.id
    project = _project("委派优先", created_by=creator.id)
    db.add(project)
    await db.flush()
    db.add_all([
        ProjectUser(project_id=project.id, user_id=other.id,
                    role=ProjectUserRole.manager, permission_level=PermissionLevel.edit),
        ProjectAssignment(project_id=project.id, staff_id=staff.id, role="auditor", assigned_cycles=["D"]),
    ])
    await db.commit()

    scope = await resolve_member_scope(db, project.id, other.id)
    assert scope.is_supervisor is False
    assert scope.cycles == frozenset({"D"})


@pytest.mark.asyncio
async def test_creator_who_is_also_supervisor_via_assignment_still_works(db):
    """创建者同时有委派（有档案的经理建项）→ 走原来的唯一链路主管判定，不冲突。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    user = _user("creator_with_staff")
    staff = StaffMember(name="经理档案", employee_no="CV-1")
    db.add_all([user, staff])
    await db.flush()
    staff.user_id = user.id
    project = _project("有委派创建者", created_by=user.id)
    db.add(project)
    await db.flush()
    db.add_all([
        ProjectUser(project_id=project.id, user_id=user.id,
                    role=ProjectUserRole.manager, permission_level=PermissionLevel.edit),
        ProjectAssignment(project_id=project.id, staff_id=staff.id, role="manager"),
    ])
    await db.commit()

    scope = await resolve_member_scope(db, project.id, user.id)
    assert scope.is_supervisor is True
    assert "manager" in scope.roles


@pytest.mark.asyncio
async def test_partner_creator_is_supervisor(db):
    """合伙人建项只写 partner/edit 成员行 → 创建者按主管放行。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    user = _user("partner_creator", UserRole.partner)
    db.add(user)
    await db.flush()
    project = _project("合伙人创建", created_by=user.id)
    db.add(project)
    await db.flush()
    db.add(ProjectUser(project_id=project.id, user_id=user.id,
                       role=ProjectUserRole.partner, permission_level=PermissionLevel.edit))
    await db.commit()

    scope = await resolve_member_scope(db, project.id, user.id)
    assert scope.is_supervisor is True
    assert scope.is_member is True


@pytest.mark.asyncio
async def test_removed_from_team_manager_member_row_does_not_regain_supervisor(db):
    """委派已软删（移出团队）但成员行没撤销、角色仍是经理 → 不能按成员行重新放行，受限。"""
    from app.services.wp_visibility.effective_scope import resolve_member_scope

    creator, other = _user("creator_c"), _user("removed_manager")
    staff = StaffMember(name="被移出经理档案", employee_no="CV-3")
    db.add_all([creator, other, staff])
    await db.flush()
    staff.user_id = other.id
    project = _project("移出团队残留成员行", created_by=creator.id)
    db.add(project)
    await db.flush()
    assignment = ProjectAssignment(project_id=project.id, staff_id=staff.id, role="manager")
    db.add_all([
        ProjectUser(project_id=project.id, user_id=other.id,
                    role=ProjectUserRole.manager, permission_level=PermissionLevel.edit),
        assignment,
    ])
    await db.commit()
    assignment.is_deleted = True
    await db.commit()

    scope = await resolve_member_scope(db, project.id, other.id)
    assert scope.is_supervisor is False
    assert scope.cycles == frozenset()
