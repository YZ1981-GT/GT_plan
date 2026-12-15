"""合并附注明细映射规则模板：可见性、所有者权限、内容整理（spec consol-note-mapping-workbench 任务 6 / R5）。"""
from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.base import Base, PermissionLevel, ProjectStatus, ProjectUserRole, UserRole
from app.models.consol_note_workbench_models import ConsolNoteMappingTemplate
from app.models.core import Project, ProjectUser, User
from app.services import consol_note_workbench_template_service as svc
from app.services.consol_note_workbench_service import WorkbenchError

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]
_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [User.__table__, Project.__table__, ProjectUser.__table__, ConsolNoteMappingTemplate.__table__]
PAYLOAD = {"table_mappings": [{"consol_section_id": "五-5-1", "source_table_key": "账龄表"}], "row_mappings": []}


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with _SESSION() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def people(db: AsyncSession) -> dict:
    def user(tag, role=UserRole.auditor):
        return User(id=uuid4(), username=tag, email=f"{tag}@t.test", hashed_password="x", role=role, is_active=True)
    p_owner = Project(id=uuid4(), name="集团_2025", client_name="集团", status=ProjectStatus.execution)
    p_next = Project(id=uuid4(), name="集团_2026", client_name="集团", status=ProjectStatus.execution)
    owner, member, outsider, admin = user("owner"), user("member"), user("outsider"), user("admin", UserRole.admin)
    db.add_all([p_owner, p_next, owner, member, outsider, admin])
    await db.flush()
    for u, p in ((owner, p_owner), (member, p_owner), (member, p_next), (outsider, p_next)):
        db.add(ProjectUser(project_id=p.id, user_id=u.id, role=ProjectUserRole.auditor,
                           permission_level=PermissionLevel.edit))
    await db.flush()
    return {"owner": owner, "member": member, "outsider": outsider, "admin": admin, "p_owner": p_owner, "p_next": p_next}


async def _create(db, people, scope):
    return await svc.create_template(db, user=people["owner"], project_id=people["p_owner"].id, name=f"{scope}模板",
                                     description=None, template_type="soe", consol_parent="应收账款",
                                     share_scope=scope, payload=PAYLOAD)


@pytest.mark.asyncio
@pytest.mark.parametrize(("viewer", "personal", "team"), [
    ("owner", True, True), ("member", False, True), ("outsider", False, False), ("admin", True, True),
])
async def test_visibility_matrix(db, people, viewer, personal, team):
    await _create(db, people, "personal")
    await _create(db, people, "team")
    names = {t["name"] for t in await svc.list_templates(db, people[viewer], consol_parent="应收账款")}
    assert ("personal模板" in names, "team模板" in names) == (personal, team)


@pytest.mark.asyncio
async def test_member_can_reference_team_template_from_another_project(db, people):
    """成员在自己参与的另一个合并项目（下一年度）也能取到本项目组模板；非成员取不到。"""
    from uuid import UUID

    tpl = await _create(db, people, "team")
    got = await svc.get_visible_template(db, people["member"], UUID(tpl["id"]))
    assert got.payload == PAYLOAD
    with pytest.raises(WorkbenchError) as err:
        await svc.get_visible_template(db, people["outsider"], UUID(tpl["id"]))
    assert err.value.status == 404


@pytest.mark.asyncio
async def test_only_owner_or_admin_manage(db, people):
    from uuid import UUID

    tid = UUID((await _create(db, people, "team"))["id"])
    with pytest.raises(WorkbenchError) as err:
        await svc.update_template(db, user=people["member"], template_id=tid, changes={"name": "改名"})
    assert err.value.status == 403
    with pytest.raises(WorkbenchError) as err:
        await svc.delete_template(db, user=people["member"], template_id=tid)
    assert err.value.status == 403
    updated = await svc.update_template(db, user=people["owner"], template_id=tid,
                                        changes={"name": "改名", "share_scope": "personal"})
    assert updated["name"] == "改名" and updated["share_scope_label"] == "仅自己"
    assert await svc.list_templates(db, people["member"]) == [], "改回仅自己后组员看不到"
    await svc.delete_template(db, user=people["admin"], template_id=tid)
    assert await svc.list_templates(db, people["owner"]) == []
    assert (await db.get(ConsolNoteMappingTemplate, tid)).is_deleted is True, "软删除，行保留"


@pytest.mark.asyncio
async def test_create_validation(db, people):
    with pytest.raises(WorkbenchError) as err:
        await svc.create_template(db, user=people["owner"], project_id=people["p_owner"].id, name="空",
                                  description=None, template_type="soe", consol_parent="应收账款",
                                  share_scope="personal", payload={"table_mappings": [], "row_mappings": []})
    assert err.value.code == "EMPTY_TEMPLATE"
    with pytest.raises(WorkbenchError):
        await svc.create_template(db, user=people["owner"], project_id=people["p_owner"].id, name="x",
                                  description=None, template_type="soe", consol_parent="应收账款",
                                  share_scope="firm", payload=PAYLOAD)


def test_build_payload_strips_entities_dedupes_and_uses_server_names():
    targets = {"五-5-1": {"template_rows": [{"target_row_id": "r1", "canonical_name": "1年以内"}]}}
    tables = [{"entity_node_key": "A", "consol_section_id": "五-5-1", "source_table_key": "（1）账龄表"},
              {"entity_node_key": "B", "consol_section_id": "五-5-1", "source_table_key": "账龄表"}]
    rows = [
        {"entity_node_key": "A", "consol_section_id": "五-5-1", "source_table_key": "账龄表", "source_label": "一年以内",
         "source_group": "", "source_group_occurrence": 0, "mapping_action": "map_merge", "target_row_id": "r1",
         "target_canonical_name": "客户乱写的名字"},
        {"entity_node_key": "B", "consol_section_id": "五-5-1", "source_table_key": "账龄表", "source_label": "一年以内",
         "source_group": "", "source_group_occurrence": 0, "mapping_action": "map", "target_row_id": "r1"},
        {"entity_node_key": "B", "consol_section_id": "五-5-1", "source_table_key": "账龄表", "source_label": "小计",
         "mapping_action": "ignore"},
        {"entity_node_key": "B", "consol_section_id": "五-5-1", "source_table_key": "账龄表", "source_label": "未定",
         "mapping_action": None},
    ]
    payload = svc.build_payload(tables, rows, targets)
    assert len(payload["table_mappings"]) == 1 and "entity_node_key" not in payload["table_mappings"][0]
    assert [r["source_label"] for r in payload["row_mappings"]] == ["一年以内", "小计"]
    first = payload["row_mappings"][0]
    assert first["mapping_action"] == "map" and first["target_canonical_name"] == "1年以内"
    assert payload["row_mappings"][1]["ignore_reason"] == "模板规则：忽略"


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["import", "export"])
async def test_excel_endpoint_template_reference_uses_real_visibility(db, people, monkeypatch, endpoint):
    from io import BytesIO
    from uuid import UUID

    from fastapi import HTTPException, UploadFile
    from app.routers.consol_note_mapping_workbench import api_export_workbench, api_import_workbench
    from app.services import consol_note_workbench_service
    from app.services.consol_note_workbench_excel import build_workbook

    tid = UUID((await _create(db, people, "team"))["id"])
    seen = []

    async def load(*args, **kwargs):
        seen.append((kwargs["project_id"], kwargs["template_payload"]))
        return {"template_type": "soe", "consol_parent": "应收账款", "targets": [], "entities": []}

    monkeypatch.setattr(consol_note_workbench_service, "load_workbench", load)
    project = people["p_next"].id
    data = {"project_id": str(project), "year": 2026, "consol_parent": "应收账款", "template_type": "soe"}

    async def call(who):
        kwargs = dict(project_id=project, year=2026, consol_parent="应收账款", node_key=None,
                      template_id=tid, db=db, user=people[who])
        if endpoint == "export":
            return await api_export_workbench(kind="blank", **kwargs)
        file = UploadFile(file=BytesIO(build_workbook(data, kind="blank")), filename="test.xlsx")
        return await api_import_workbench(file=file, **kwargs)

    with pytest.raises(HTTPException) as err:
        await call("outsider")
    assert err.value.status_code == 404 and not seen
    await call("member")
    assert seen == [(project, PAYLOAD)]
