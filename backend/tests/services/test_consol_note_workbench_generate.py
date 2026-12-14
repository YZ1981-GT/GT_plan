"""工作台按来源生成合并表目标行（spec consol-note-mapping-workbench 任务 13 / R1.6）。

真 SQLite + 真 ORM + 真企业树（三码推导）：集团 G ← 子公司 A、B、C。

场景数据（章节映射 / 合并模板骨架都是真实数据文件）：
- 五-1-1「货币资金」：A/B/C 来源行名序列与骨架一致 ⇒ 单组（同构）；
- 五-5-1「按账龄披露应收账款」：A、B 三年段同构，C 五年段 ⇒ 两个结构组，默认组 = 家数最多（A+B）；
- 五-5-10「前五名」：topn 表跳过；五-9-1：企业没有对应来源 ⇒ 无来源跳过。

用户拍板口径（tasks.md 任务 13）：同构 = 仅一个结构组；默认组 = 家数最多（并列取先序第一组）；
命名仿「（自动映射）」；同构也先预览（非阻断）再采用。Service 只 flush 不 commit。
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
from app.models.extension_models import AccountingStandard
from app.models.report_models import DisclosureNote
from app.services import consol_note_workbench_generate as gen
from app.services.consol_note_workbench_service import WorkbenchError

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False, poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [
    User.__table__, Project.__table__, ProjectUser.__table__, DisclosureNote.__table__, ConsolNoteData.__table__,
    ConsolNoteDetailTemplate.__table__, ConsolNoteDetailTemplateVersion.__table__,
    ConsolNoteTemplateBinding.__table__, ConsolNoteMappingRule.__table__, ConsolNoteMappingBinding.__table__,
    ConsolNoteTableMapping.__table__, ConsolNoteWorkbenchDraft.__table__, ConsolNoteMappingTemplate.__table__,
    AccountingStandard.__table__,
]
Y = 2025
SECTION = "五-1-1"          # 货币资金：合并模板有骨架
AGING = "五-5-1"            # 按账龄披露应收账款：多结构组场景
HEADERS = ["项目", "期末余额", "期初余额"]
AGING_HEADERS = ["账  龄", "期末账面余额", "期末坏账准备", "期初账面余额", "期初坏账准备"]
CASH = ["库存现金", "银行存款", "其他货币资金", "合  计"]
THREE_YEARS = ["1年以内（含1年）", "1至2年", "2至3年", "3年以上"]
FIVE_YEARS = THREE_YEARS + ["3至4年", "4至5年"]


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with _SESSION() as session:
        yield session
        await session.rollback()


def _row(label, total=False):
    return {"label": label, "values": [1.0, 1.0], "row_type": "total" if total else "data", "is_total": total}


def _note(project, section, title, tables):
    return DisclosureNote(project_id=project.id, year=Y, note_section=section, section_title=title,
                          status="draft", table_data={"_tables": tables})


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    user = User(id=uuid4(), username="wbg", email="wbg@test.com", hashed_password="x", role="manager")

    def _p(name, code, parent, scope):
        return Project(id=uuid4(), name=f"{name}_{Y}", client_name=name, company_code=code, parent_company_code=parent,
                       ultimate_company_code="G", relation_to_parent="subsidiary" if parent else None,
                       report_scope=scope, audit_year=Y, audit_period_end=date(Y, 12, 31))
    g, a, b, c = (_p("G集团", "G", None, "consolidated"), _p("A公司", "A", "G", "standalone"),
                  _p("B公司", "B", "G", "standalone"), _p("C公司", "C", "G", "standalone"))
    # disclosure_notes 唯一键 =（项目, 年度, 章节号）⇒ 同章节多张表放进同一条附注的 _tables
    db.add_all([user, g, a, b, c,
                # 货币资金：三家同构
                _note(a, "八、1", "货币资金", [{"name": "货币资金", "headers": HEADERS,
                                                "rows": [_row(x) for x in CASH]}]),
                _note(b, "八、1", "货币资金", [{"name": "货币资金", "headers": HEADERS,
                                                "rows": [_row(x) for x in CASH]}]),
                _note(c, "八、1", "货币资金", [{"name": "货币资金", "headers": HEADERS,
                                                "rows": [_row(x) for x in CASH]}]),
                # 账龄表：A、B 三年段（同构），C 五年段 ⇒ 两个结构组
                _note(a, "八、5", "应收账款", [{"name": "（1）按账龄披露应收账款", "headers": AGING_HEADERS,
                                               "rows": [_row(x) for x in THREE_YEARS] + [_row("合  计", total=True)]}]),
                _note(b, "八、5", "应收账款", [{"name": "（1）按账龄披露应收账款", "headers": AGING_HEADERS,
                                               "rows": [_row(x) for x in THREE_YEARS] + [_row("合  计", total=True)]}]),
                _note(c, "八、5", "应收账款", [{"name": "（1）按账龄披露应收账款", "headers": AGING_HEADERS,
                                               "rows": [_row(x) for x in FIVE_YEARS] + [_row("合  计", total=True)]}])])
    await db.flush()
    return {"user": user, "g": g, "a": a, "b": b, "c": c}


async def _tree(db, w):
    from app.services.consol_tree_service import build_tree

    tree = await build_tree(db, w["g"].id)
    assert tree is not None
    return tree


@pytest.mark.asyncio
async def test_preview_skeleton_mode_single_group(db, world):
    """同构（仅一个结构组）⇒ 预览返回建议行、不落库；建议行 = 骨架 + 来源并集。"""
    tree = await _tree(db, world)
    res = await gen.preview_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree)
    assert res["status"] == "ok" and res["mode"] == "skeleton" and res["group_count"] == 1
    assert res["groups"][0]["is_default"] and res["groups"][0]["entity_count"] == 3
    names = [r["canonical_name"] for r in res["suggested_rows"]]
    # 骨架行序保持（数字货币等骨架可选行也在）；来源行全部并进骨架行
    assert names[0] == "库存现金" and "银行存款" in names and "其他货币资金" in names
    total_row = next(r for r in res["suggested_rows"] if r["row_type"] == "total")
    assert total_row["canonical_name"].replace(" ", "") == "合计"
    # 预览不落库：模板、绑定、版本都没建
    assert (await db.execute(sa.select(ConsolNoteDetailTemplate))).scalars().all() == []
    assert (await db.execute(sa.select(ConsolNoteTemplateBinding))).scalars().all() == []


@pytest.mark.asyncio
async def test_apply_creates_template_named_auto_map_and_binds(db, world):
    """采用生成：模板命名仿「（自动映射）」、created_by=操作人、绑定后工作台右栏可读模板行；重复生成 409。"""
    tree = await _tree(db, world)
    res = await gen.apply_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree,
                                   user_id=world["user"].id)
    assert res["status"] == "generated" and res["template_action"] == "created"
    tmpl = (await db.execute(sa.select(ConsolNoteDetailTemplate))).scalar_one()
    assert tmpl.name == f"{SECTION}（自动映射）" and tmpl.created_by == world["user"].id
    binding = (await db.execute(sa.select(ConsolNoteTemplateBinding))).scalar_one()
    assert binding.section_id == SECTION and str(binding.template_version_id) == res["template_version_id"]
    # 绑定后工作台载荷的右栏模板行 = 生成的行（确认链路照常读这条路径）
    from app.services.consol_note_workbench_source import load_workbench_source

    src = await load_workbench_source(db, project_id=world["g"].id, year=Y, consol_parent="货币资金", tree=tree)
    target = next(t for t in src["targets"] if t["consol_section_id"] == SECTION)
    assert target["template_version_id"] == res["template_version_id"]
    tpl_names = [r["canonical_name"] for r in target["template_rows"]]
    assert tpl_names[0] == "库存现金" and "银行存款" in tpl_names and "其他货币资金" in tpl_names
    # 已绑定 ⇒ 重复生成 409；预览也回报 already_bound
    with pytest.raises(WorkbenchError) as err:
        await gen.apply_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree,
                                 user_id=world["user"].id)
    assert err.value.code == "ALREADY_BOUND" and err.value.status == 409
    again = await gen.preview_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree)
    assert again["status"] == "already_bound"


@pytest.mark.asyncio
async def test_multi_group_default_is_largest_and_selection_honored(db, world):
    """多结构组（三年段 vs 五年段）：默认 = 家数最多（A+B）；指定 structure_hash 可选另一组（另表验证）。"""
    tree = await _tree(db, world)
    res = await gen.preview_generate(db, project_id=world["g"].id, section_id=AGING, year=Y, tree=tree)
    assert res.get("status") == "ok", res
    assert res["group_count"] == 2
    default = next(g for g in res["groups"] if g["is_default"])
    assert default["entity_count"] == 2 and set(default["companies"]) == {"A公司", "B公司"}
    assert all("3至4年" not in r["label"] for r in default["rows"]), "默认组不含五年段行"
    other = next(g for g in res["groups"] if not g["is_default"])
    assert any(r["label"] == "3至4年" for r in other["rows"])
    # 采用默认组：模板行 = 骨架档，五年段独有行不在（该表已绑定）
    out = await gen.apply_generate(db, project_id=world["g"].id, section_id=AGING, year=Y, tree=tree,
                                   user_id=world["user"].id)
    assert out["structure_hash"] == default["hash"] and out["entity_count"] == 2
    version = (await db.execute(sa.select(ConsolNoteDetailTemplateVersion).where(
        ConsolNoteDetailTemplateVersion.id == UUID(out["template_version_id"])))).scalar_one()
    names = [str(r["canonical_name"]).replace(" ", "") for r in version.rows]
    assert names == ["1年以内（含1年）", "1至2年", "2至3年", "3年以上", "合计"], "默认组口径不含五年段独有行"
    # 已绑定 ⇒ 再 apply 直接 409（换结构组须先解绑）
    with pytest.raises(WorkbenchError) as err:
        await gen.apply_generate(db, project_id=world["g"].id, section_id=AGING, year=Y, tree=tree,
                                 user_id=world["user"].id, structure_hash=other["hash"])
    assert err.value.code == "ALREADY_BOUND"


@pytest.mark.asyncio
async def test_default_group_largest_wins(db, world):
    """默认组 = 家数最多的组（三年段 A+B 组），采用时不指定 hash 即用它。"""
    tree = await _tree(db, world)
    res = await gen.preview_generate(db, project_id=world["g"].id, section_id=AGING, year=Y, tree=tree)
    default = next(g for g in res["groups"] if g["is_default"])
    out = await gen.apply_generate(db, project_id=world["g"].id, section_id=AGING, year=Y, tree=tree,
                                   user_id=world["user"].id)
    assert out["structure_hash"] == default["hash"] and out["entity_count"] == 2
    version = (await db.execute(sa.select(ConsolNoteDetailTemplateVersion).where(
        ConsolNoteDetailTemplateVersion.id == UUID(out["template_version_id"])))).scalar_one()
    names = [r["canonical_name"] for r in version.rows]
    assert "3年以上" in names and "4至5年" not in names, "默认组口径不含五年段独有行"


@pytest.mark.asyncio
async def test_skip_topn_and_no_source(db, world):
    """前 N 名表跳过；无来源企业 ⇒ 跳过并回报原因（预览 skipped / apply 422）。"""
    tree = await _tree(db, world)
    res = await gen.preview_generate(db, project_id=world["g"].id, section_id="五-5-10", year=Y, tree=tree)
    assert res["status"] == "skipped" and "前 5 名" in res["reason"]
    with pytest.raises(WorkbenchError) as err:
        await gen.apply_generate(db, project_id=world["g"].id, section_id="五-5-10", year=Y, tree=tree,
                                 user_id=world["user"].id)
    assert err.value.code == "GENERATE_SKIPPED" and err.value.status == 422
    # 非 topn 但企业都没有对应来源附注 ⇒ 无来源跳过
    res2 = await gen.preview_generate(db, project_id=world["g"].id, section_id="五-9-1", year=Y, tree=tree)
    assert res2["status"] == "skipped" and "没有读到" in res2["reason"]


@pytest.mark.asyncio
async def test_apply_appends_version_for_same_creator(db, world):
    """同一操作人对同一章节已有模板 ⇒ 追加版本（不新建第二条模板）。"""
    tree = await _tree(db, world)
    first = await gen.apply_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree,
                                     user_id=world["user"].id)
    # 解绑后再生成 ⇒ versioned
    binding = (await db.execute(sa.select(ConsolNoteTemplateBinding))).scalar_one()
    await db.delete(binding)
    await db.flush()
    second = await gen.apply_generate(db, project_id=world["g"].id, section_id=SECTION, year=Y, tree=tree,
                                      user_id=world["user"].id)
    assert second["template_action"] == "versioned"
    assert second["template_version_id"] != first["template_version_id"]
    versions = (await db.execute(sa.select(ConsolNoteDetailTemplateVersion))).scalars().all()
    templates = (await db.execute(sa.select(ConsolNoteDetailTemplate))).scalars().all()
    assert len(templates) == 1 and len(versions) == 2
    assert {v.version_number for v in versions} == {1, 2}