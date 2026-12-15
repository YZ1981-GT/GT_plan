"""合并附注汇总三档规则 — 载荷与持久化（spec consol-note-agg-rules-three-tiers 任务 3）。

真 SQLite + 真 ORM（仿 test_consol_note_workbench_service 世界夹具）：集团 G ← 子公司 A、B。
模板骨架 =「库存现金 / 银行存款 / 合计」；来源多出「专项奖金」⇒ 混合表。

覆盖（tasks.md 任务 3 / R1.2 / R6）：
1. load_workbench targets 带 agg_kind（混合 / 固定判定）与 suggested_merge_columns（复盘①，值=rules 单一实现按 headers 现算；无候选两档 None）；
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
    assert next(t for t in data["targets"] if t["consol_section_id"] == SECTION)["agg_kind_degraded"] is False


@pytest.mark.asyncio
async def test_agg_kind_defaults_fixed_when_no_source(db, world):
    """没有任何可用来源企业时判定缺省 fixed（不抛错、不缺字段）；全局无来源不算降级（复盘④判据）。"""
    from app.services.consol_note_agg_rules import classify_table_kind

    rows = [{"canonical_name": "库存现金"}, {"canonical_name": "合计", "row_type": "total"}]
    assert classify_table_kind(rows, [])["kind"] == "fixed"
    data = await _load(db, world)
    assert all(t.get("agg_kind") for t in data["targets"])


@pytest.mark.asyncio
async def test_agg_kind_degraded_when_section_key_mismatch(db, world, monkeypatch):
    """复盘④：来源侧有行、但该 target 的章节键匹配 0 行 ⇒ agg_kind_degraded=True，
    档位仍给保守缺省 fixed（不打挂页面），聚合设置照常可用。"""
    from app.services import consol_note_workbench_source as wsrc

    _orig = wsrc.load_workbench_source

    async def _mismatched_key(*args, **kwargs):
        data = await _orig(*args, **kwargs)
        for t in data["targets"]:
            t["standalone_note_section"] = "九、9（对不上的章节键）"
        return data

    monkeypatch.setattr(wsrc, "load_workbench_source", _mismatched_key)
    data = await _load(db, world)
    assert data["targets"], "该世界应有至少一张合并表"
    for t in data["targets"]:
        assert t["agg_kind"] == "fixed", "匹配不到来源行 ⇒ 保守缺省固定"
        assert t["agg_kind_degraded"] is True, "来源侧有行但章节键对不上 ⇒ 必须标降级"


@pytest.mark.asyncio
async def test_agg_kind_degraded_when_classification_raises(db, world, monkeypatch):
    """复盘④：判定抛异常 ⇒ 缺省 fixed 且标降级（异常路径同样可见，不静默）。"""
    from app.services import consol_note_agg_rules as rules

    def _boom(*args, **kwargs):
        raise RuntimeError("模拟判定异常")

    monkeypatch.setattr(rules, "classify_table_kind", _boom)
    data = await _load(db, world)
    for t in data["targets"]:
        assert t["agg_kind"] == "fixed"
        assert t["agg_kind_degraded"] is True


@pytest.mark.asyncio
async def test_agg_kind_not_degraded_when_global_source_empty(db, world, monkeypatch):
    """全局来源并集为空（该表本来就没有单体附注来源数据）⇒ 不标降级（现状语义，无可判定）。"""
    from app.services import consol_note_workbench_source as wsrc

    _orig = wsrc.load_workbench_source

    async def _no_source_rows(*args, **kwargs):
        data = await _orig(*args, **kwargs)
        for e in data.get("entities") or []:
            for section in e.get("sections") or []:
                for table in section.get("tables") or []:
                    table["rows"] = []
        return data

    monkeypatch.setattr(wsrc, "load_workbench_source", _no_source_rows)
    data = await _load(db, world)
    assert data["targets"]
    for t in data["targets"]:
        assert t["agg_kind"] == "fixed"
        assert t.get("agg_kind_degraded") is False, "全局没来源 ≠ 降级（判据见 _agg_kinds docstring）"


# ── 1b. load_workbench：targets 带 suggested_merge_columns（复盘①，R3.4） ──────


@pytest.mark.asyncio
async def test_load_workbench_targets_carry_suggested_merge_columns(db, world):
    """每表 target 带两档归并列建议，值与 headers（模板表头）对应；无候选两档 None。"""
    from app.services.consol_note_agg_rules import suggest_merge_columns

    data = await _load(db, world)
    assert data["targets"], "该世界应有至少一张合并表"
    for t in data["targets"]:
        suggested = t["suggested_merge_columns"]
        assert suggested == suggest_merge_columns(t.get("headers") or []), \
            "建议值必须由 rules 单一实现按该表 headers 现算"


@pytest.mark.asyncio
async def test_suggested_merge_columns_hit_for_unit_header(db, world, monkeypatch):
    """headers 含「单位名称」列 ⇒ unit 档命中且值对应；无类型关键词 ⇒ type 档 None。"""
    from app.services import consol_note_workbench_source as wsrc

    _orig = wsrc.load_workbench_source

    async def _with_unit_header(*args, **kwargs):
        data = await _orig(*args, **kwargs)
        for t in data["targets"]:
            t["headers"] = ["项目", "单位名称", "期末余额"]
        return data

    monkeypatch.setattr(wsrc, "load_workbench_source", _with_unit_header)
    data = await _load(db, world)
    for t in data["targets"]:
        assert t["suggested_merge_columns"] == {
            "unit": {"header": "单位名称", "index": 1}, "type": None}


@pytest.mark.asyncio
async def test_suggested_merge_columns_none_when_headers_have_no_candidates(db, world, monkeypatch):
    """headers 无「单位/类型/性质/种类」候选 ⇒ 两档都 None（前端按「只能平汇」降级），不 500。"""
    from app.services import consol_note_workbench_source as wsrc

    async def _empty_headers(*args, **kwargs):
        data = await _orig(*args, **kwargs)
        for t in data["targets"]:
            t["headers"] = ["项目", "期末余额"]
        return data

    _orig = wsrc.load_workbench_source
    monkeypatch.setattr(wsrc, "load_workbench_source", _empty_headers)
    data = await _load(db, world)
    assert all(t["suggested_merge_columns"] == {"unit": None, "type": None} for t in data["targets"])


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
        if not r.get("mapping_action"):  # 专项奖金显式保留为浮动行
            r["mapping_action"], r["target_row_id"] = "float", None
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
            r["mapping_action"], r["target_row_id"] = "float", None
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
            r["mapping_action"], r["target_row_id"] = "float", None
    agg = {SECTION: {"scope": {"kind": "picked", "node_keys": ["A:subsidiary"]}, "floating_mode": "flatten"}}
    await _confirm_tables(db, world, tables, rows, agg_options=agg)
    reopened = await _load(db, world)
    assert reopened["draft"] is None
    assert reopened["confirmed_agg_options"] == agg
    assert reopened["agg_option_conflicts"] == {}
    # 草稿确认后会删草稿，直接再确认一次（同输入 = 升版路径）
    await _confirm_tables(db, world, tables, rows)
    rules = (await db.execute(sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.section_id == SECTION, ConsolNoteMappingRule.is_active))).scalars().all()
    upgraded = [r for r in rules if r.version_number >= 2]
    # A、B 两个结构组各升一版；都没给新选项 ⇒ 新版规则沿用已存 agg_options（表粒度条目）
    assert len(upgraded) == 2, "A/B 两个结构组各升一版"
    assert all(r.agg_options == agg[SECTION] for r in upgraded), "升版规则沿用旧 agg_options"


@pytest.mark.asyncio
@pytest.mark.parametrize('apply', [False, True])
@pytest.mark.parametrize(('option', 'code'), [
    ({'scope': {'kind': 'picked', 'node_keys': []}}, 'EMPTY_AGG_SCOPE'),
    ({'scope': {'kind': 'picked', 'node_keys': ['A:subsidiary', 'gone:subsidiary']}}, 'NODE_NOT_IN_TREE'),
    ({'floating_mode': 'by_column', 'merge_column': {'header': '已移除列', 'index': 1}}, 'MERGE_COLUMN_NOT_FOUND'),
])
async def test_confirm_validates_before_writes_in_both_modes(db, world, apply, option, code):
    from fastapi import HTTPException

    from app.routers.consol_note_mapping_workbench import ConfirmRequest, api_confirm_workbench

    pid = world['g'].id
    await wb.save_draft(db, project_id=pid, year=Y, consol_parent=SUBJECT, node_key=None,
                        payload={'agg_options': {SECTION: option}}, expected_version=None, user_id=world['user'].id)
    await db.commit()
    data = await _load(db, world)
    body = ConfirmRequest(year=Y, consol_parent=SUBJECT, agg_options={SECTION: option}, apply=apply,
                          table_mappings=[m for m in data['table_mappings'] if m['consol_section_id'] == SECTION])
    with pytest.raises(HTTPException) as error:
        await api_confirm_workbench(pid, body, db=db, user=world['user'])
    assert error.value.detail['error_code'] == code
    for model in (ConsolNoteMappingRule, ConsolNoteTableMapping):
        assert await db.scalar(sa.select(sa.func.count()).select_from(model)) == 0
    assert await db.scalar(sa.select(sa.func.count()).select_from(ConsolNoteWorkbenchDraft)) == 1


@pytest.mark.asyncio
async def test_confirmed_scope_survives_legacy_rule_upgrade(db, world):
    from app.services.consol_note_mapping_rule_service import upgrade_version

    data = await _load(db, world)
    tables = [m for m in data['table_mappings'] if m['consol_section_id'] == SECTION]
    rows = await wb.suggest_rows(db, project_id=world['g'].id, year=Y, consol_parent=SUBJECT,
                                 node_key=None, table_mappings=tables)
    for row in rows:
        if not row.get('mapping_action'):
            row['mapping_action'], row['target_row_id'] = 'float', None
    option = {'scope': {'kind': 'picked', 'node_keys': ['A:subsidiary']}}
    await _confirm_tables(db, world, tables, rows, agg_options={SECTION: option})
    rules = (await db.scalars(sa.select(ConsolNoteMappingRule).where(ConsolNoteMappingRule.is_active))).all()
    assert len(rules) == 2
    await upgrade_version(db, rules[0].id, mappings=rules[0].mappings, confirmed_by=world['user'].id)
    reopened = await _load(db, world)
    assert reopened['confirmed_agg_options'] == {SECTION: option}
    assert reopened['agg_option_conflicts'] == {}
    rules[1].agg_options = {'scope': {'kind': 'all'}}
    await db.flush()
    reopened = await _load(db, world)
    assert reopened['confirmed_agg_options'] == {}
    assert reopened['agg_option_conflicts'] == {SECTION: ['A:subsidiary', 'B:subsidiary']}
