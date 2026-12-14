"""合并附注明细映射工作台服务端到端（spec consol-note-mapping-workbench 任务 5）。

真 SQLite + 真 ORM + 真企业树（三码推导）：集团 G 合并 ← 子公司 A、B 单体。
B 的单体「八、1」有两张表：名为「货币资金」的一张是错数（自动认表会选它），「货币资金（本部口径）」才是对的。
工作台确认表对应（B 改选本部口径表）+ 行对应 ⇒ 汇总取到 A + B 本部口径的数；校验失败整体回滚。
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.base import Base
from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplate,
    ConsolNoteDetailTemplateVersion,
    ConsolNoteMappingBinding,
    ConsolNoteMappingRule,
    ConsolNoteTemplateBinding,
)
from app.models.consol_note_workbench_models import (
    ConsolNoteMappingTemplate,
    ConsolNoteTableMapping,
    ConsolNoteWorkbenchDraft,
)
from app.models.core import Project, ProjectUser, User
from app.models.report_models import DisclosureNote
from app.services import consol_note_workbench_service as wb
from app.services.consol_note_detail_apply_service import apply_detail_refresh
from app.services.consol_note_detail_template_service import bind_template_version, create_template
from app.services.consol_note_workbench_source import normalize_table_key

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False, poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [
    User.__table__, Project.__table__, ProjectUser.__table__, DisclosureNote.__table__, ConsolNoteData.__table__,
    ConsolNoteDetailTemplate.__table__, ConsolNoteDetailTemplateVersion.__table__,
    ConsolNoteTemplateBinding.__table__, ConsolNoteMappingRule.__table__, ConsolNoteMappingBinding.__table__,
    ConsolNoteTableMapping.__table__, ConsolNoteWorkbenchDraft.__table__, ConsolNoteMappingTemplate.__table__,
]
Y = 2025
SECTION = "五-1-1"
SUBJECT = "货币资金"


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with _SESSION() as session:
        yield session
        await session.rollback()


def _row(label, end, prior, total=False):
    return {"label": label, "values": [end, prior], "row_type": "total" if total else "data", "is_total": total}


def _note(project, tables):
    return DisclosureNote(project_id=project.id, year=Y, note_section="八、1", section_title="货币资金",
                          table_data={"_tables": tables}, status="draft")


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    user = User(id=uuid4(), username="wb", email="wb@test.com", hashed_password="x", role="manager")

    def _p(name, code, parent, scope):
        return Project(id=uuid4(), name=f"{name}_{Y}", client_name=name, company_code=code, parent_company_code=parent,
                       ultimate_company_code="G", relation_to_parent="subsidiary" if parent else None,
                       report_scope=scope, audit_year=Y, audit_period_end=date(Y, 12, 31))
    g, a, b = _p("G集团", "G", None, "consolidated"), _p("A公司", "A", "G", "standalone"), _p("B公司", "B", "G", "standalone")
    headers = ["项目", "期末余额", "期初余额"]
    db.add_all([user, g, a, b,
                _note(a, [{"name": "货币资金", "headers": headers, "rows": [
                    _row("库存现金", 10, 1), _row("银行存款", 20, 2), _row("合计", 30, 3, True)]}]),
                _note(b, [{"name": "货币资金", "headers": headers, "rows": [
                    _row("库存现金", 999, 999), _row("合计", 999, 999, True)]},
                          {"name": "货币资金（本部口径）", "headers": headers, "rows": [
                    _row("现金", 5, 4), _row("银行存款", 7, 6), _row("合计", 12, 10, True)]}])])
    await db.flush()
    tmpl = await create_template(db, template_type="soe", section_id=SECTION, created_by=user.id, rows=[
        {"canonical_name": "库存现金", "aliases": ["现金"], "row_type": "data"},
        {"canonical_name": "银行存款", "aliases": [], "row_type": "data"},
        {"canonical_name": "合计", "aliases": [], "row_type": "total"},
    ])
    await bind_template_version(db, project_id=g.id, section_id=SECTION,
                                template_version_id=UUID(tmpl["latest_version"]["id"]), bound_by=user.id)
    await db.flush()
    return {"user": user, "g": g, "a": a, "b": b}


async def _load(db, w):
    return await wb.load_workbench(db, project_id=w["g"].id, year=Y, consol_parent=SUBJECT)


@pytest.mark.asyncio
async def test_load_presets_auto_pick_wrong_table_for_b(db, world):
    data = await _load(db, world)
    assert [t["consol_section_id"] for t in data["targets"]] == ["五-1-1", "五-1-2"]
    assert {e["node_key"]: e["status"] for e in data["entities"]} == {"A:subsidiary": "found", "B:subsidiary": "found"}
    picks = {(m["entity_node_key"], m["consol_section_id"]): m for m in data["table_mappings"]}
    assert picks[("B:subsidiary", SECTION)]["source_table_name"] == "货币资金", "自动认表选的是同名的错数表"
    assert picks[("A:subsidiary", SECTION)]["match_type"] == "static_map"
    assert data["stats"]["usable_entity_count"] == 2 and data["draft"] is None
    a_rows = {r["source_label"]: r for r in data["row_mappings"] if r["entity_node_key"] == "A:subsidiary"}
    assert a_rows["库存现金"]["target_row_id"] and a_rows["库存现金"]["auto"]


def _override_b(table_mappings):
    """用户在工作台把 B 的「货币资金」拖成本部口径表（只保留 五-1-1）。"""
    out = []
    for m in table_mappings:
        if m["consol_section_id"] != SECTION:
            continue
        if m["entity_node_key"] == "B:subsidiary":
            m = {**m, "source_table_key": normalize_table_key("货币资金（本部口径）"), "source_table_ordinal": 0,
                 "match_type": "manual"}
        out.append(m)
    return out


async def _rows_for(db, w, tables):
    return await wb.suggest_rows(db, project_id=w["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                 table_mappings=tables)


@pytest.mark.asyncio
async def test_confirm_then_apply_reads_forced_table(db, world):
    data = await _load(db, world)
    tables = _override_b(data["table_mappings"])
    rows = await _rows_for(db, world, tables)
    b_rows = {r["source_label"]: r for r in rows if r["entity_node_key"] == "B:subsidiary"}
    assert b_rows["现金"]["match_type"] == "alias", "改表后重算的行建议来自新表"
    result = await wb.confirm_workbench(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                        table_mappings=tables, row_mappings=rows, user_id=world["user"].id)
    assert result["sections"] == [SECTION] and result["bound_count"] == 2 and result["table_mapping_count"] == 2
    stored = (await db.execute(sa.select(ConsolNoteTableMapping).where(ConsolNoteTableMapping.is_active))).scalars().all()
    assert {(r.entity_node_key, r.source_table_name) for r in stored} == {
        ("A:subsidiary", "货币资金"), ("B:subsidiary", "货币资金（本部口径）")}

    applied = await apply_detail_refresh(db, project_id=world["g"].id, section_id=SECTION, year=Y, node_key="G:consol")
    assert applied["status"] == "applied" and applied["applied_entity_count"] == 2
    record = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.section_id == SECTION, ConsolNoteData.node_key == "G:consol"))).scalar_one()
    got = {r[0]: Decimal(str(r[1])) for r in record.data["rows"] if r[1] not in ("", None)}
    assert got["库存现金"] == Decimal("15") and got["银行存款"] == Decimal("27"), "B 取本部口径表，不是 999"
    assert "999" not in str(record.data["rows"])


@pytest.mark.asyncio
async def test_confirm_rejects_undecided_rows_and_bad_tables(db, world):
    data = await _load(db, world)
    tables = _override_b(data["table_mappings"])
    rows = await _rows_for(db, world, tables)
    for r in rows:
        if r["entity_node_key"] == "B:subsidiary" and r["source_label"] == "银行存款":
            r["mapping_action"], r["target_row_id"] = None, None
    with pytest.raises(wb.WorkbenchError) as err:
        await wb.confirm_workbench(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                   table_mappings=tables, row_mappings=rows, user_id=world["user"].id)
    assert err.value.code == "WORKBENCH_CONFIRM_FAILED"
    assert "银行存款" in err.value.detail["problems"][0]["reason"]

    bad = [*tables, {**tables[0], "source_table_key": "不存在的表"}]
    with pytest.raises(wb.WorkbenchError) as err:
        await wb.confirm_workbench(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                   table_mappings=bad, row_mappings=rows, user_id=world["user"].id)
    assert err.value.code == "INVALID_TABLE_MAPPINGS"
    dup = [*tables, dict(tables[0])]
    with pytest.raises(wb.WorkbenchError) as err:
        await wb.confirm_workbench(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                   table_mappings=dup, row_mappings=rows, user_id=world["user"].id)
    assert "只能对应一张" in err.value.detail["problems"][0]["reason"]


@pytest.mark.asyncio
async def test_draft_cas(db, world):
    kw = dict(project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None, user_id=world["user"].id)
    assert (await wb.save_draft(db, payload={"a": 1}, expected_version=None, **kw))["version"] == 1
    assert (await wb.save_draft(db, payload={"a": 2}, expected_version=1, **kw))["version"] == 2
    with pytest.raises(wb.WorkbenchError) as err:
        await wb.save_draft(db, payload={"a": 3}, expected_version=1, **kw)
    assert err.value.status == 409 and err.value.detail == {"current_version": 2}
    assert (await _load(db, world))["draft"]["payload"] == {"a": 2}
