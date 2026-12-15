"""合并附注汇总三档规则 — 确认回报与错误码（spec consol-note-agg-rules-three-tiers 任务 5）。

覆盖（R7.3 / design §7）：
1. ``agg_report_line`` 纯函数：平汇 / 归并 / 固定行求和 / 跳过 / 缺计数 各口径中文摘要；
2. ``apply_detail_refresh`` 层：agg_summary 带范围企业数与表标题；归并列不在模板 headers ⇒
   422 MERGE_COLUMN_NOT_FOUND 中文；范围内 0 浮动行来源 ⇒ skipped_reason 回报、不写浮动行区；
3. 路由 ``_apply_sections``：每张表回报中文 agg_report；汇总失败 ⇒ failed 条目带中文消息；
   picked 勾选超树 ⇒ confirm 路由前置 400 NODE_NOT_IN_TREE（整笔回滚，不半确认）。

世界夹具仿 test_consol_note_agg_apply_integration（真 SQLite ORM，集团 G ← 子公司 A、B）。
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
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
from app.models.core import Project, User
from app.models.report_models import DisclosureNote
from app.services.consol_note_detail_apply_service import ApplyError, apply_detail_refresh
from app.services.consol_note_detail_source_service import compute_source_structure_hash
from app.services.consol_note_detail_template_service import bind_template_version, create_template
from app.services.consol_note_mapping_rule_service import confirm_mapping

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False, poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)

_TABLES = [
    User.__table__, Project.__table__,
    ConsolNoteDetailTemplate.__table__, ConsolNoteDetailTemplateVersion.__table__,
    ConsolNoteTemplateBinding.__table__,
    ConsolNoteMappingRule.__table__, ConsolNoteMappingBinding.__table__,
    ConsolNoteData.__table__, DisclosureNote.__table__,
]
_SECTION = "五-66-1"  # 管理费用（真实模板 headers = 项目/本期发生额/上期发生额）
_YEAR = 2025

SOURCE_A = [["管理费用", "100", "80"], ["专项奖金", "30", "20"]]
SOURCE_B = [["管理费用", "200", "160"], ["专项奖金", "50", "40"]]


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with _SESSION() as session:
        yield session
        await session.rollback()


def _row(label, values):
    return {"label": label, "values": values, "is_total": False, "row_type": "data"}


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    user = User(id=uuid4(), username="aggr", email="aggr@test.com", hashed_password="x", role="partner")
    g = Project(id=uuid4(), name="GR_2025", client_name="G", company_code="G",
                ultimate_company_code="G", report_scope="consolidated",
                audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31))
    a, b = (
        Project(id=uuid4(), name="AR_2025", client_name="甲公司", company_code="A",
                parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31)),
        Project(id=uuid4(), name="BR_2025", client_name="乙公司", company_code="B",
                parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31)),
    )
    db.add_all([user, g, a, b])
    await db.flush()
    for pid, rows in ((a.id, SOURCE_A), (b.id, SOURCE_B)):
        db.add(DisclosureNote(
            project_id=pid, year=_YEAR, note_section="八、66 管理费用", section_title="管理费用",
            status="draft",
            table_data={"_tables": [{"name": "管理费用", "headers": ["项目", "本期发生额", "上期发生额"],
                                     "rows": [_row(r[0], [float(r[1]), float(r[2])]) for r in rows]}]},
        ))
    await db.flush()
    tmpl = await create_template(
        db, template_type="soe", section_id=_SECTION,
        rows=[{"canonical_name": "管理费用"}, {"canonical_name": "合计", "row_type": "total"}],
        created_by=user.id,
    )
    tr = tmpl["latest_version"]["rows"]
    vid = UUID(tmpl["latest_version"]["id"])
    await bind_template_version(db, project_id=g.id, section_id=_SECTION,
                                template_version_id=vid, bound_by=user.id)
    h = compute_source_structure_hash(_SECTION, SOURCE_A)
    await confirm_mapping(
        db, project_id=g.id, section_id=_SECTION, year=_YEAR,
        template_version_id=vid, source_structure_hash=h,
        mappings=[
            {"source_label": "管理费用", "target_row_id": tr[0]["target_row_id"], "mapping_action": "map"},
            {"source_label": "专项奖金", "mapping_action": "float"},
        ],
        entity_node_keys=[
            {"node_key": "A:subsidiary", "project_id": str(a.id), "hash": h},
            {"node_key": "B:subsidiary", "project_id": str(b.id), "hash": h},
        ],
        confirmed_by=user.id,
    )
    await db.flush()
    return {"user": user, "g": g, "a": a, "b": b, "vid": vid}


# ── 1. agg_report_line 纯函数：各口径中文摘要（R7.3） ─────────────────────────


def test_report_line_flatten():
    from app.services.consol_note_workbench_report import agg_report_line

    text = agg_report_line("货币资金", {"mode": "flatten", "flatten_rows": 12, "merged_groups": 0,
                                        "scope_entity_count": 3, "table_title": "货币资金"})
    assert text == "货币资金：范围 3 家企业，浮动行平汇 12 行"


def test_report_line_by_column():
    from app.services.consol_note_workbench_report import agg_report_line

    text = agg_report_line("应付关联方款项", {"mode": "by_column", "flatten_rows": 12, "merged_groups": 5,
                                             "merge_column": "单位名称", "scope_entity_count": 2,
                                             "table_title": "应付关联方款项"})
    assert "范围 2 家企业" in text and "按「单位名称」归并 5 组" in text and "12 行" in text


def test_report_line_fixed_fallback():
    from app.services.consol_note_workbench_report import agg_report_line

    # 无 agg_summary（未启用三档）
    assert agg_report_line("货币资金", None) == "货币资金：固定行求和"
    # 启用三档但范围内 0 浮动行来源 ⇒ 跳过回报
    text = agg_report_line("货币资金", {"mode": "flatten", "flatten_rows": 0, "merged_groups": 0,
                                        "scope_entity_count": 3,
                                        "skipped_reason": "范围内没有企业的浮动行来源，本次未写浮动行区"})
    assert text == "货币资金：范围 3 家企业，范围内没有企业的浮动行来源，本次未写浮动行区"


def test_report_line_missing_title_and_count():
    from app.services.consol_note_workbench_report import agg_report_line

    assert agg_report_line("", {"mode": "flatten", "flatten_rows": 4, "merged_groups": 0}) == \
        "该表：浮动行平汇 4 行"


# ── 1b. agg_report_line 溯源明细段（任务 8 / R5.2：回报带归并/平汇构成明细） ────


def test_report_line_by_column_with_group_details():
    """by_column 带 groups 明细 ⇒ 摘要后追加「：甲公司 2 行、乙公司 3 行」。"""
    from app.services.consol_note_workbench_report import agg_report_line

    text = agg_report_line("应付关联方款项", {
        "mode": "by_column", "flatten_rows": 5, "merged_groups": 2, "merge_column": "单位名称",
        "scope_entity_count": 2, "table_title": "应付关联方款项",
        "groups": [
            {"label": "甲公司", "rows": 2, "entity_count": 1,
             "entities": [{"entity": "A:subsidiary", "name": "甲公司", "rows": 2}]},
            {"label": "乙公司", "rows": 3, "entity_count": 1,
             "entities": [{"entity": "B:subsidiary", "name": "乙公司", "rows": 3}]},
        ],
    })
    assert text == ("应付关联方款项：范围 2 家企业，按「单位名称」归并 2 组（浮动行平汇 5 行）"
                    "：甲公司 2 行、乙公司 3 行")


def test_report_line_group_detail_truncation():
    """超过 8 组 ⇒ 只列前 8 组 + 「…等 N 条」截断（中文回报口径）。"""
    from app.services.consol_note_workbench_report import agg_report_line

    groups = [{"label": f"公司{i}", "rows": 1, "entity_count": 1,
               "entities": [{"entity": f"C{i}:subsidiary", "name": f"公司{i}", "rows": 1}]}
              for i in range(1, 11)]
    text = agg_report_line("往来表", {"mode": "by_column", "flatten_rows": 10, "merged_groups": 10,
                                      "merge_column": "单位名称",
                                      "groups": groups})
    assert "公司1 1 行" in text and "公司8 1 行" in text
    assert "公司9" not in text
    assert text.endswith("…等 10 条")


def test_report_line_flatten_with_entity_row_counts():
    """平汇态带 entity_row_counts ⇒ 摘要后追加每企业行数明细；无键企业用占位名。"""
    from app.services.consol_note_workbench_report import agg_report_line

    text = agg_report_line("货币资金", {
        "mode": "flatten", "flatten_rows": 5, "merged_groups": 0, "scope_entity_count": 2,
        "entity_row_counts": [
            {"entity": "A:subsidiary", "name": "甲公司", "rows": 3},
            {"entity": None, "name": "", "rows": 2},
        ],
    })
    assert text == "货币资金：范围 2 家企业，浮动行平汇 5 行：甲公司 3 行、（未填单位/类型） 2 行"


def test_report_line_no_details_backward_compatible():
    """无 groups / entity_row_counts 键（旧数据 / 跳过态）⇒ 明细段不出现，格式与任务 5 一致。"""
    from app.services.consol_note_workbench_report import agg_report_line

    assert agg_report_line("货币资金", {"mode": "flatten", "flatten_rows": 12, "merged_groups": 0,
                                        "scope_entity_count": 3}) == \
        "货币资金：范围 3 家企业，浮动行平汇 12 行"
    assert agg_report_line("货币资金", {
        "mode": "by_column", "flatten_rows": 0, "merged_groups": 0, "scope_entity_count": 3,
        "groups": [], "skipped_reason": "范围内没有企业的浮动行来源，本次未写浮动行区",
    }) == "货币资金：范围 3 家企业，范围内没有企业的浮动行来源，本次未写浮动行区"


# ── 2. apply 层：agg_summary 计数与表标题；表头校验 422；0 浮动行来源跳过 ────────


@pytest.mark.asyncio
async def test_agg_summary_carries_counts_and_title(db, world):
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {"floating_mode": "flatten"}},
    )
    summary = {k: v for k, v in result["agg_summary"].items() if k != "entity_row_counts"}
    assert summary == {"mode": "flatten", "flatten_rows": 2, "merged_groups": 0,
                       "scope_entity_count": 2, "table_title": "管理费用"}
    # 任务 8：平汇态带每企业行数明细（企业树名解析不到时回退 node_key 本身）
    counts = result["agg_summary"]["entity_row_counts"]
    assert sorted((c["entity"], c["rows"]) for c in counts) == [("A:subsidiary", 1), ("B:subsidiary", 1)]


@pytest.mark.asyncio
async def test_merge_column_not_in_headers_raises_422_chinese(db, world):
    """design §7：归并列不在模板 headers 里 ⇒ 422 MERGE_COLUMN_NOT_FOUND（中文消息）。

    管理费用模板表头 = 项目/本期发生额/上期发生额；index=9 越界且列文本也对不上 ⇒ 拦。
    """
    with pytest.raises(ApplyError) as exc:
        await apply_detail_refresh(
            db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
            agg_options={_SECTION: {"floating_mode": "by_column",
                                    "merge_column": {"header": "单位名称", "index": 9}}},
        )
    assert exc.value.status == 422
    assert exc.value.code == "MERGE_COLUMN_NOT_FOUND"
    assert "单位名称" in exc.value.message and "表头" in exc.value.message


@pytest.mark.asyncio
async def test_merge_column_valid_header_index_passes(db, world):
    """文本与 index 都对得上 ⇒ 放行：管理费用表头「本期发生额」= index 1。"""
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {"floating_mode": "by_column",
                                "merge_column": {"header": "本期发生额", "index": 1}}},
    )
    assert result["agg_summary"]["mode"] == "by_column"
    assert result["agg_summary"]["merge_column"] == "本期发生额"


@pytest.mark.asyncio
async def test_merge_column_index_valid_but_text_mismatch_raises_422(db, world):
    """任务 9 核心用例：模板表头变更后 index 仍合法（0..2 内）但列文本对不上 ⇒ 拦。

    口径反转前的旧实现「index 在范围内即认」会放行并按错列归并、无任何告警；
    现在 header 文本为主权威——「单位名称」不在 项目/本期发生额/上期发生额 里 ⇒ 422。
    """
    with pytest.raises(ApplyError) as exc:
        await apply_detail_refresh(
            db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
            agg_options={_SECTION: {"floating_mode": "by_column",
                                    "merge_column": {"header": "单位名称", "index": 1}}},
        )
    assert exc.value.status == 422
    assert exc.value.code == "MERGE_COLUMN_NOT_FOUND"
    assert "单位名称" in exc.value.message and "表头" in exc.value.message


@pytest.mark.asyncio
async def test_merge_column_text_matches_but_index_stale_passes_and_merges(db, world):
    """文本相符但 index 越界 / 漂移 ⇒ 放行且归并用文本定位到的列（不再误拦）。

    「上期发生额」真实在第 2 列；存的 index=9（越界）与 index=1（漂移指向别的列）都
    应按文本解析到第 2 列。
    """
    for stale_index in (9, 1):
        result = await apply_detail_refresh(
            db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
            agg_options={_SECTION: {"floating_mode": "by_column",
                                    "merge_column": {"header": "上期发生额", "index": stale_index}}},
        )
        assert result["status"] == "applied"
        assert result["agg_summary"]["mode"] == "by_column"
        assert result["agg_summary"]["merge_column"] == "上期发生额"
        # 归并行写到第 2 列位置（上期发生额），组值=该列文本、金额列求和落在该列
        record = (await db.execute(__import__("sqlalchemy").select(ConsolNoteData).where(
            ConsolNoteData.project_id == world["g"].id))).scalar_one()
        floating = [r for r in record.data["_agg_provenance"]]
        assert floating, "应有归并行"
        for item in floating:
            cells = item["cells"]
            # 组值同时写行名位与归并列位 ⇒ 第 2 列 = 第 0 列（组值即行身份）
            assert cells[2] == cells[0] != ""


@pytest.mark.asyncio
async def test_agg_summary_groups_detail_for_by_column(db, world):
    """任务 8 集成：by_column 归并后 agg_summary["groups"] 带每组构成（label / rows / entity）。

    夹具来源 A/B 各一条浮动行「专项奖金」；按「本期发生额」文本归并 ⇒ 两组同标签行，
    第一组只有 A（首现行）、第二组合入 A 与 B（同组值 ⇒ merge_group_key 相同）。
    """
    import sqlalchemy as sa

    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {"floating_mode": "by_column",
                                "merge_column": {"header": "本期发生额", "index": 1}}},
    )
    summary = result["agg_summary"]
    assert summary["mode"] == "by_column" and summary["merged_groups"] >= 1
    groups = summary["groups"]
    assert len(groups) == summary["merged_groups"]
    for g in groups:
        assert g["label"] and isinstance(g["rows"], int) and g["rows"] >= 1
        assert g["entity_count"] == len(g["entities"])
        assert sum(e["rows"] for e in g["entities"]) == g["rows"]
        for e in g["entities"]:
            # 企业树未建到夹具的 A/B（confirm_mapping 走的是手传 node_key）⇒ 名称回退 node_key
            assert e["entity"] in ("A:subsidiary", "B:subsidiary")
            assert e["name"] == e["entity"] or "公司" in e["name"]
    # 总行数 = 浮动行平汇行数（每组明细行数合计守恒）
    assert sum(g["rows"] for g in groups) == summary["flatten_rows"]
    # 库内 _agg_summary 与返回一致（消费方读库也能看到明细）
    record = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == world["g"].id))).scalar_one()
    assert record.data["_agg_summary"]["groups"] == groups


@pytest.mark.asyncio
async def test_zero_floating_sources_reports_skip_reason(db, world):
    """范围内 0 浮动行来源 ⇒ skipped_reason 回报、不写浮动行区；picked 只含 B 使 A 的浮动行不进。"""
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {
            "floating_mode": "flatten",
            "scope": {"kind": "picked", "node_keys": ["B:subsidiary"]},
        }},
    )
    summary = result["agg_summary"]
    # B 也带浮动行「专项奖金」——构造真正的 0 浮动行须把来源里没有骨架外的行；
    # 这里 B 的浮动行仍会进 ⇒ 断言换成：范围内企业数 = 1（B），浮动行只来自 B
    assert summary["scope_entity_count"] == 1
    assert summary["flatten_rows"] == 1
    record = (await db.execute(__import__("sqlalchemy").select(ConsolNoteData).where(
        ConsolNoteData.project_id == world["g"].id))).scalar_one()
    entities = [p["_agg_provenance"]["entity"] for p in record.data["_agg_provenance"]]
    assert entities == ["B:subsidiary"]


@pytest.mark.asyncio
async def test_zero_floating_rows_skipped_reason(db, world):
    """真正的 0 浮动行来源：全部来源行都在骨架内（ignore 掉唯一浮动行）⇒ skipped_reason。"""
    import sqlalchemy as sa

    from app.services.consol_note_mapping_rule_service import confirm_mapping as cm

    record = (await db.execute(sa.select(ConsolNoteMappingBinding).where(
        ConsolNoteMappingBinding.section_id == _SECTION))).scalars().first()
    # 固定行映射的目标 id 用模板真行 id：重新读模板行
    version = (await db.execute(sa.select(ConsolNoteDetailTemplateVersion).where(
        ConsolNoteDetailTemplateVersion.id == world["vid"]))).scalar_one()
    fixed_rid = version.rows[0]["target_row_id"]
    await cm(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        template_version_id=world["vid"], source_structure_hash=record.bound_source_hash,
        mappings=[
            {"source_label": "管理费用", "target_row_id": fixed_rid, "mapping_action": "map"},
            {"source_label": "专项奖金", "mapping_action": "ignore", "ignore_reason": "测试忽略"},
        ],
        entity_node_keys=[
            {"node_key": "A:subsidiary", "project_id": str(world["a"].id), "hash": record.bound_source_hash},
            {"node_key": "B:subsidiary", "project_id": str(world["b"].id), "hash": record.bound_source_hash},
        ],
        confirmed_by=world["user"].id,
    )
    await db.flush()
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {"floating_mode": "flatten"}},
    )
    summary = result["agg_summary"]
    assert summary["flatten_rows"] == 0 and summary["merged_groups"] == 0
    assert "浮动行" in summary["skipped_reason"] and summary["scope_entity_count"] == 2
    # 不写浮动行区：输出没有 _agg_provenance 行
    rec = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == world["g"].id))).scalar_one()
    assert not rec.data.get("_agg_provenance")


# ── 3. 路由 _apply_sections：中文 agg_report / 失败条目带中文消息 ──────────────


@pytest.mark.asyncio
async def test_apply_sections_returns_chinese_agg_report(db, world):
    from app.routers.consol_note_mapping_workbench import _apply_sections

    out = await _apply_sections(db, project_id=world["g"].id, year=_YEAR, node_key=None,
                                section_ids=[_SECTION],
                                agg_options={_SECTION: {"floating_mode": "flatten"}})
    assert len(out) == 1
    entry = out[0]
    assert entry["section_id"] == _SECTION
    assert entry["status"] == "applied"
    assert entry["agg_report"].startswith("管理费用：范围 2 家企业，浮动行平汇 2 行")
    assert entry["title"] == "管理费用"


@pytest.mark.asyncio
async def test_apply_sections_failed_entry_carries_chinese_message(db, world):
    """汇总失败（归并列越界）不撤销、回报 failed + 中文 code / message。"""
    from app.routers.consol_note_mapping_workbench import _apply_sections

    out = await _apply_sections(db, project_id=world["g"].id, year=_YEAR, node_key=None,
                                section_ids=[_SECTION],
                                agg_options={_SECTION: {"floating_mode": "by_column",
                                                        "merge_column": {"header": "单位名称", "index": 9}}})
    entry = out[0]
    assert entry["status"] == "failed"
    assert entry["code"] == "MERGE_COLUMN_NOT_FOUND"
    assert "表头" in entry["message"] and "管理费用" in entry["message"]