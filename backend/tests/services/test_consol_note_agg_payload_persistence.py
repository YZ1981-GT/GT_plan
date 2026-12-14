"""合并附注汇总三档规则 — 载荷与持久化（spec consol-note-agg-rules-three-tiers 任务 3）。

真 SQLite + 真 ORM（仿 test_consol_note_workbench_service 世界夹具）：集团 G ← 子公司 A、B。
模板骨架 =「库存现金 / 银行存款 / 合计」；来源多出「专项奖金」⇒ 混合表。

覆盖（tasks.md 任务 3 / R1.2 / R6）：
1. load_workbench targets 带 agg_kind（混合 / 固定判定）；
2. 草稿保存/加载回环原样带回 agg_options（含部分表条目，不校验过严）；
3. confirm 把 agg_options 落到该表新建规则的 agg_options JSONB 列；
4. confirm 不带 agg_options 时规则落库与现状一致（agg_options 为 NULL）；
5. 升版不清空已存 agg_options（规则没给新值时沿用旧规则的）；
6. 缺省回归：老载荷形状（无 agg_kind 也不炸）、草稿 {a:1} 照常回带。
"""
from __future__ import annotations

from datetime import date
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.base import Base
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
from app.services.consol_note_detail_template_service import bind_template_version, create_template

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False, poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [
    User.__table__, Project.__table__, ProjectUser.__table__, DisclosureNote.__table__,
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


def _row(label, end, prior):
    return {"label": label, "values": [end, prior], "row_type": "data", "is_total": False}


def _note(project, rows):
    return DisclosureNote(project_id=project.id, year=Y, note_section="八、1", section_title="货币资金",
                          table_data={"_tables": [{"name": "货币资金", "headers": ["项目", "期末余额", "期初余额"],
                                                   "rows": rows}]}, status="draft")


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    user = User(id=uuid4(), username="aggw", email="aggw@test.com", hashed_password="x", role="manager")

    def _p(name, code, parent, scope):
        return Project(id=uuid4(), name=f"{name}_{Y}", client_name=name, company_code=code, parent_company_code=parent,
                       ultimate_company_code="G", relation_to_parent="subsidiary" if parent else None,
                       report_scope=scope, audit_year=Y, audit_period_end=date(Y, 12, 31))
    g, a, b = _p("G集团", "G", None, "consolidated"), _p("A公司", "A", "G", "standalone"), \
        _p("B公司", "B", "G", "standalone")
    # A 的来源多出骨架没有的「专项奖金」⇒ 混合表；B 来源全部在骨架内
    db.add_all([user, g, a, b,
                _note(a, [_row("库存现金", 10, 1), _row("银行存款", 20, 2),
                          _row("专项奖金", 5, 4), {"label": "合计", "values": [35, 7], "row_type": "total",
                                                   "is_total": True}]),
                _note(b, [_row("库存现金", 8, 3), _row("银行存款", 12, 6),
                          {"label": "合计", "values": [20, 9], "row_type": "total", "is_total": True}])])
    await db.flush()
    tmpl = await create_template(db, template_type="soe", section_id=SECTION, created_by=user.id, rows=[
        {"canonical_name": "库存现金", "aliases": [], "row_type": "data"},
        {"canonical_name": "银行存款", "aliases": [], "row_type": "data"},
        {"canonical_name": "合计", "aliases": [], "row_type": "total"},
    ])
    await bind_template_version(db, project_id=g.id, section_id=SECTION,
                                template_version_id=UUID(tmpl["latest_version"]["id"]), bound_by=user.id)
    await db.flush()
    return {"user": user, "g": g, "a": a}


async def _load(db, w) -> dict:
    return await wb.load_workbench(db, project_id=w["g"].id, year=Y, consol_parent=SUBJECT)


# ── 1. load_workbench：targets 带 agg_kind（R1.2） ────────────────────────────


@pytest.mark.asyncio
async def test_load_workbench_targets_carry_agg_kind(db, world):
    data = await _load(db, world)
    kinds = {t["consol_section_id"]: t.get("agg_kind") for t in data["targets"]}
    assert kinds[SECTION] == "mixed", "A 来源多出「专项奖金」⇒ 混合表"
    assert all(k in ("fixed", "floating", "mixed") for k in kinds.values())


@pytest.mark.asyncio
async def test_agg_kind_defaults_fixed_when_no_source(db, world):
    """没有任何可用来源企业时判定缺省 fixed（不抛错、不缺字段）。"""
    from app.services.consol_note_agg_rules import classify_table_kind

    rows = [{"canonical_name": "库存现金"}, {"canonical_name": "合计", "row_type": "total"}]
    assert classify_table_kind(rows, [])["kind"] == "fixed"
    data = await _load(db, world)
    assert all(t.get("agg_kind") for t in data["targets"])


# ── 2. 草稿保存/加载回环带回 agg_options（R6.1 / D8） ─────────────────────────


@pytest.mark.asyncio
async def test_draft_roundtrip_carries_agg_options(db, world):
    kw = dict(project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None, user_id=world["user"].id)
    agg = {SECTION: {"scope": {"kind": "direct"}, "floating_mode": "by_column",
                     "merge_column": {"header": "单位", "index": 1}, "merge_column_auto": True}}
    await wb.save_draft(db, payload={"table_mappings": [], "row_mappings": [], "agg_options": agg},
                        expected_version=None, **kw)
    data = await _load(db, world)
    assert data["draft"]["payload"]["agg_options"] == agg, "草稿回带原样（部分表条目也不校验）"


@pytest.mark.asyncio
async def test_draft_roundtrip_without_agg_options_unchanged(db, world):
    """老草稿形状（无 agg_options）照常保存 / 回带（R6.2 零迁移）。"""
    kw = dict(project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None, user_id=world["user"].id)
    assert (await wb.save_draft(db, payload={"a": 1}, expected_version=None, **kw))["version"] == 1
    assert (await _load(db, world))["draft"]["payload"] == {"a": 1}


# ── 3. confirm 落库到规则 agg_options 列（D8） ────────────────────────────────


async def _confirm_tables(db, w, tables, rows, agg_options=None):
    return await wb.confirm_workbench(db, project_id=w["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                      table_mappings=tables, row_mappings=rows, user_id=w["user"].id,
                                      agg_options=agg_options)


@pytest.mark.asyncio
async def test_confirm_stores_agg_options_on_rule(db, world):
    data = await _load(db, world)
    tables = [m for m in data["table_mappings"] if m["consol_section_id"] == SECTION]
    rows = await wb.suggest_rows(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                 table_mappings=tables)
    for r in rows:
        if not r.get("mapping_action"):  # 专项奖金 ⇒ 浮动行映射（骨架外的伪 target id）
            r["mapping_action"], r["target_row_id"] = "map", "floating-agg-1"
    agg = {SECTION: {"scope": {"kind": "all"}, "floating_mode": "flatten"}}
    result = await _confirm_tables(db, world, tables, rows, agg_options=agg)
    assert result["sections"] == [SECTION]
    # 汇总选项是表粒度（D8）⇒ 该表全部活跃规则（A/B 两个结构组）都带同一份选项
    rules = (await db.execute(sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.section_id == SECTION, ConsolNoteMappingRule.is_active))).scalars().all()
    # 规则上存的是**该表粒度条目**（表内只存自己那份 {scope, floating_mode, ...}，不再套 section id）
    expected = agg[SECTION]
    assert rules and all(r.agg_options == expected for r in rules), \
        "该表全部活跃规则（A/B 两个结构组）都落了确认时给的选项"


@pytest.mark.asyncio
async def test_confirm_without_agg_options_leaves_null(db, world):
    """不带 agg_options 确认 ⇒ 规则 agg_options 全部 NULL（现状行为，R6.2）。"""
    data = await _load(db, world)
    tables = [m for m in data["table_mappings"] if m["consol_section_id"] == SECTION]
    rows = await wb.suggest_rows(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                 table_mappings=tables)
    for r in rows:
        if not r.get("mapping_action"):
            r["mapping_action"], r["target_row_id"] = "map", "floating-agg-2"
    await _confirm_tables(db, world, tables, rows)
    rules = (await db.execute(sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.section_id == SECTION, ConsolNoteMappingRule.is_active))).scalars().all()
    assert rules and all(r.agg_options is None for r in rules)


@pytest.mark.asyncio
async def test_reconfirm_without_agg_options_preserves_existing(db, world):
    """升版不清空：第二次确认不给 agg_options ⇒ A 表的新版规则沿用已存设置。"""
    data = await _load(db, world)
    tables = [m for m in data["table_mappings"] if m["consol_section_id"] == SECTION]
    rows = await wb.suggest_rows(db, project_id=world["g"].id, year=Y, consol_parent=SUBJECT, node_key=None,
                                 table_mappings=tables)
    for r in rows:
        if not r.get("mapping_action"):
            r["mapping_action"], r["target_row_id"] = "map", "floating-agg-3"
    agg = {SECTION: {"scope": {"kind": "picked", "node_keys": ["A:subsidiary"]}, "floating_mode": "flatten"}}
    await _confirm_tables(db, world, tables, rows, agg_options=agg)
    # 草稿确认后会删草稿，直接再确认一次（同输入 = 升版路径）
    await _confirm_tables(db, world, tables, rows)
    rules = (await db.execute(sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.section_id == SECTION, ConsolNoteMappingRule.is_active))).scalars().all()
    upgraded = [r for r in rules if r.version_number >= 2]
    # A、B 两个结构组各升一版；都没给新选项 ⇒ 新版规则沿用已存 agg_options（表粒度条目）
    assert len(upgraded) == 2, "A/B 两个结构组各升一版"
    assert all(r.agg_options == agg[SECTION] for r in upgraded), "升版规则沿用旧 agg_options"