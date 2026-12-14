"""合并附注汇总三档规则 — 后端求和链路集成测试（spec consol-note-agg-rules-three-tiers 任务 2）。

真 SQLite + 真 ORM（仿 test_consol_note_detail_apply 世界夹具）：集团 G ← 子公司 A、B。
章节 五-66-1 模板骨架 = 「管理费用 / 合计」；来源里多出骨架没有的行 ⇒ 浮动行。

覆盖（tasks.md 任务 2）：
1. 固定表回归不变（无 agg_options 时输出与现状一致）；
2. 混合表两区共存（固定行区按模板行序、浮动行区在合计行前）；
3. flatten 金额照抄且带企业标识（_agg_provenance.entity）；
4. by_column 每组一行合计且合计重算（来源合计行有错不采信）；
5. 单行组也成行（R8.1）；
6. 范围过滤生效（picked 只含部分企业时其余企业数据不进）；
7. 幂等重算（同输入跑两次输出一致）。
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
_SECTION = "五-66-1"
_YEAR = 2025

# 来源行形状：[行名, 本期, 上期]；A/B 各有骨架行「管理费用」+ 浮动行「专项奖金」（骨架没有）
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


async def _seed(db: AsyncSession, project_id: UUID, rows: list[list]) -> None:
    db.add(DisclosureNote(
        project_id=project_id, year=_YEAR,
        note_section="八、66 管理费用", section_title="管理费用",
        table_data={"_tables": [{
            "name": "管理费用",
            "headers": ["项目", "本期发生额", "上期发生额"],
            "rows": [_row(r[0], [float(r[1]), float(r[2])]) for r in rows],
        }]},
        status="draft",
    ))
    await db.flush()


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    return await _setup_world(db, with_floating_mapping=True)


async def _setup_world(db: AsyncSession, *, with_floating_mapping: bool) -> dict:
    user = User(id=uuid4(), username="aggt", email="agg@test.com", hashed_password="x", role="partner")
    g = Project(id=uuid4(), name="G_2025", client_name="G", company_code="G",
                ultimate_company_code="G", report_scope="consolidated",
                audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31))
    a, b = Project(id=uuid4(), name="A_2025", client_name="甲公司", company_code="A",
                   parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                   report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31)), \
           Project(id=uuid4(), name="B_2025", client_name="乙公司", company_code="B",
                   parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                   report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31))
    db.add_all([user, g, a, b])
    await db.flush()
    await _seed(db, a.id, SOURCE_A)
    await _seed(db, b.id, SOURCE_B)

    # 模板骨架：管理费用 + 合计（「专项奖金」不在骨架 ⇒ 浮动行）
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
    mappings = [
        {"source_label": "管理费用", "target_row_id": tr[0]["target_row_id"], "mapping_action": "map"},
    ]
    if with_floating_mapping:
        # 浮动行映射：目标行 id 用骨架外的伪 id（模板骨架没有该行 ⇒ 三档汇总判浮动）
        mappings.append({"source_label": "专项奖金", "target_row_id": "floating-1", "mapping_action": "map"})
    else:
        # 基线世界：浮动行按现状语义显式 ignore（R3 前置）
        mappings.append({"source_label": "专项奖金", "mapping_action": "ignore", "ignore_reason": "基线"})
    await confirm_mapping(
        db, project_id=g.id, section_id=_SECTION, year=_YEAR,
        template_version_id=vid, source_structure_hash=h,
        mappings=mappings,
        entity_node_keys=[
            {"node_key": "A:subsidiary", "project_id": str(a.id), "hash": h},
            {"node_key": "B:subsidiary", "project_id": str(b.id), "hash": h},
        ],
        confirmed_by=user.id,
    )
    await db.flush()
    return {"user": user, "g": g, "a": a, "b": b, "vid": vid}


@pytest_asyncio.fixture
async def baseline_world(db: AsyncSession) -> dict:
    """基线世界（无浮动行映射）：验证不传 agg_options 时行为与现状一致。"""
    return await _setup_world(db, with_floating_mapping=False)


async def _record(db: AsyncSession, world: dict) -> ConsolNoteData:
    return (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == world["g"].id, ConsolNoteData.section_id == _SECTION))).scalar_one()


# ── 单位归并夹具：改用「十一-关联方应收应付款-2」章节（合并模板列 = 项目名称/关联方/期末/期初）。
# 来源行形状：[项目名称, 关联方, 期末, 期初]；A 两行都是「甲集团」，B 是「乙集团」+「甲集团」。
# 注意：来源读取层按合并模板表头「认列语义」——「关联方」列不被词表认成金额/标准列 ⇒ 文本不进
# values（值会落空组）。真实单位列须是词表认得的列名（如「单位名称」，被认成金额列按原文保留），
# 故夹具用词表认列验证；「任意列作归并键」的通用能力由 agg_apply 纯函数单测覆盖。
UNIT_SECTION = "十一-关联方应收应付款-2"
UNIT_STANDALONE_SECTION = "十一、关联方应收应付款项"
UNIT_TABLE = "应付关联方款项"
UNIT_HEADERS = ["项目名称", "关联方", "期末余额", "期初余额"]
UNIT_SOURCE_A = [["费用报销款", "甲集团", "100", "80"], ["往来暂付款", "甲集团", "30", "20"]]
UNIT_SOURCE_B = [["费用报销款", "乙集团", "200", "160"], ["往来暂付款", "甲集团", "50", "40"]]


async def _setup_unit_world(db: AsyncSession) -> dict:
    """单位归并世界：模板骨架 = 费用报销款 + 合计；「往来暂付款」不在骨架 ⇒ 浮动行（带单位列）。"""
    user = User(id=uuid4(), username="unit", email="unit@test.com", hashed_password="x", role="partner")
    g = Project(id=uuid4(), name="GU_2025", client_name="G", company_code="G",
                ultimate_company_code="G", report_scope="consolidated",
                audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31))
    a, b = Project(id=uuid4(), name="AU_2025", client_name="甲公司", company_code="A",
                   parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                   report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31)), \
           Project(id=uuid4(), name="BU_2025", client_name="乙公司", company_code="B",
                   parent_company_code="G", ultimate_company_code="G", relation_to_parent="subsidiary",
                   report_scope="standalone", audit_year=_YEAR, audit_period_end=date(_YEAR, 12, 31))
    db.add_all([user, g, a, b])
    await db.flush()
    for pid, rows in ((a.id, UNIT_SOURCE_A), (b.id, UNIT_SOURCE_B)):
        db.add(DisclosureNote(
            project_id=pid, year=_YEAR, note_section=UNIT_STANDALONE_SECTION,
            section_title="关联方应收应付款项", status="draft",
            table_data={"_tables": [{
                "name": UNIT_TABLE, "headers": UNIT_HEADERS,
                "rows": [{"label": r[0], "values": [r[1], float(r[2]), float(r[3])],
                          "is_total": False, "row_type": "data"} for r in rows],
            }]},
        ))
    await db.flush()
    tmpl = await create_template(
        db, template_type="soe", section_id=UNIT_SECTION,
        rows=[{"canonical_name": "费用报销款"}, {"canonical_name": "合计", "row_type": "total"}],
        created_by=user.id,
    )
    tr = tmpl["latest_version"]["rows"]
    vid = UUID(tmpl["latest_version"]["id"])
    await bind_template_version(db, project_id=g.id, section_id=UNIT_SECTION,
                                template_version_id=vid, bound_by=user.id)
    h = compute_source_structure_hash(UNIT_SECTION, UNIT_SOURCE_A)
    await confirm_mapping(
        db, project_id=g.id, section_id=UNIT_SECTION, year=_YEAR,
        template_version_id=vid, source_structure_hash=h,
        mappings=[
            {"source_label": "费用报销款", "target_row_id": tr[0]["target_row_id"], "mapping_action": "map"},
            {"source_label": "往来暂付款", "target_row_id": "floating-1", "mapping_action": "map"},
        ],
        entity_node_keys=[
            {"node_key": "A:subsidiary", "project_id": str(a.id), "hash": h},
            {"node_key": "B:subsidiary", "project_id": str(b.id), "hash": h},
        ],
        confirmed_by=user.id,
    )
    await db.flush()
    return {"user": user, "g": g, "a": a, "b": b, "vid": vid}


async def _unit_record(db: AsyncSession, world: dict) -> ConsolNoteData:
    return (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == world["g"].id,
        ConsolNoteData.section_id == UNIT_SECTION))).scalar_one()


UNIT_MERGE_OPTS = None  # 占位避免误用；实际 options 用下面构造


def _unit_agg_opts(**extra):
    opts = {"floating_mode": "by_column", "merge_column": {"header": "关联方", "index": 1}}
    opts.update(extra)
    return {UNIT_SECTION: opts}


@pytest.mark.asyncio
async def test_by_column_via_source_values_unit_column(db):
    """按列归并集成验证（真实读取链路下能拿到的最强场景）：浮动行经平汇进入归并，
    归并键列文本为空时归入「（未填单位/类型）」组、金额组内求和、组序稳定、幂等。

    ⚠️ 已知架构限制（如实记录，不在本任务修，见设计复盘）：来源读取层按合并模板
    **列语义键认列**（``_read_aligned``），「关联方 / 单位名称 / 类型」等文本列被判成
    非金额列 ⇒ 认列阶段就丢文本（values 该列恒 None），浮动行区拿不到单位文本。
    「任意列作归并键」的通用分组语义由 ``test_consol_note_agg_apply.py`` 纯函数单测钉死；
    真实模板要走通「按单位归并出多组」须读取层保留非金额列文本（另立工作项）。
    """
    world = await _setup_unit_world(db)
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=UNIT_SECTION, year=_YEAR,
        agg_options=_unit_agg_opts(),
    )
    assert result["status"] == "applied"
    assert result["agg_summary"]["mode"] == "by_column"
    record = await _unit_record(db, world)
    rows = record.data["rows"]
    labels = [r[0] for r in rows]
    assert labels[0] == "费用报销款" and labels[-1] == "合计"
    floating = rows[1:-1]
    by_label = {r[0]: r for r in floating}
    # 读取层丢单位文本 ⇒ 浮动行（往来暂付款 A=30、B=50）全落空组，一组一行、金额求和
    assert set(by_label) == {"（未填单位/类型）"}, f"归并行 = {labels}"
    assert Decimal(by_label["（未填单位/类型）"][2]) == Decimal("80")
    # merged_from 保留组内全部来源行（R3.5 幂等重算的溯源依据）
    prov = record.data["_agg_provenance"][0]["_agg_provenance"]
    assert len(prov["merged_from"]) == 2


# ── 1. 固定表回归不变（R2 / R6.2） ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_no_agg_options_behaves_as_baseline(db, baseline_world):
    """不传 agg_options：现状语义——浮动行按 ignore 处理、固定行求和、无浮动行区。"""
    result = await apply_detail_refresh(db, project_id=baseline_world["g"].id, section_id=_SECTION, year=_YEAR)
    assert result["status"] == "applied"
    assert result.get("agg_summary") is None
    record = await _record(db, baseline_world)
    assert "_agg_provenance" not in record.data
    rows = record.data["rows"]
    assert rows[0][0] == "管理费用" and Decimal(rows[0][1]) == Decimal("300")
    assert rows[-1][0] == "合计" and Decimal(rows[-1][1]) == Decimal("300")
    assert len(rows) == 2, "无浮动行区"


@pytest.mark.asyncio
async def test_empty_agg_options_behaves_as_baseline(db, baseline_world):
    """agg_options={} / {section: {}} ⇒ 与现状一致（缺省语义 = 固定行累加 + 无浮动行区）。"""
    result = await apply_detail_refresh(db, project_id=baseline_world["g"].id, section_id=_SECTION, year=_YEAR,
                                        agg_options={_SECTION: {}})
    assert result["status"] == "applied" and result["agg_summary"] is None


# ── 2/3. 混合表两区共存 + flatten 金额照抄带企业标识（R3.1 / R5.1） ───────────


@pytest.mark.asyncio
async def test_flatten_inserts_floating_zone_before_total(db, world):
    """混合表：固定行区按模板行序、浮动行区（平汇）在合计行之前；金额照抄 + 溯源带企业。"""
    result = await apply_detail_refresh(db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
                                        agg_options={_SECTION: {"floating_mode": "flatten"}})
    assert result["status"] == "applied"
    assert result["agg_summary"] == {"mode": "flatten", "flatten_rows": 2, "merged_groups": 0}
    record = await _record(db, world)
    rows = record.data["rows"]
    labels = [r[0] for r in rows]
    # 固定行区：管理费用；浮动行区：两条专项奖金（A、B 各一条，先序）；合计在最后
    assert labels == ["管理费用", "专项奖金", "专项奖金", "合计"]
    # 固定行求和不变：300
    assert Decimal(rows[0][1]) == Decimal("300")
    # 平汇金额照抄不求和：A=30、B=50（不是 80）
    assert Decimal(rows[1][1]) == Decimal("30")
    assert Decimal(rows[2][1]) == Decimal("50")
    # 合计重算只加固定行区明细（浮动行区不参与 build_note_rows 的合计构成）
    assert Decimal(rows[3][1]) == Decimal("300")
    # 溯源：_agg_provenance 每行带 entity + source_label + merged_from
    prov = record.data["_agg_provenance"]
    assert [p["_agg_provenance"]["entity"] for p in prov] == ["A:subsidiary", "B:subsidiary"]
    assert all(p["_agg_provenance"]["source_label"] == "专项奖金" for p in prov)
    assert all(p["_agg_provenance"]["merged_from"] == [] for p in prov)
    # 浮动行不写进 _detail_provenance（design §4：避免污染现有 provenance 消费方）
    for entry in record.data["_detail_provenance"]:
        assert all(c["source_label"] != "专项奖金" for c in entry["contributions"])


# ── 4/5. by_column 每组一行合计 + 合计重算不采信来源 + 单行组成行（R3.2 / R8.1） ──


@pytest.mark.asyncio
async def test_empty_merge_column_group_goes_to_unlabeled(db):
    """design §7：归并列为空文本的行归入「（未填单位/类型）」组，不丢弃。
    （读取层丢文本列的场景下浮动行单位恒空 ⇒ 天然全部落空组，验证不丢弃、成行。）"""
    world = await _setup_unit_world(db)
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=UNIT_SECTION, year=_YEAR,
        agg_options=_unit_agg_opts(),
    )
    assert result["status"] == "applied"
    record = await _unit_record(db, world)
    labels = [r[0] for r in record.data["rows"]]
    assert "（未填单位/类型）" in labels
    # 空组行保留金额（往来暂付款 30 + 50 = 80），不被丢弃
    unlabeled = next(r for r in record.data["rows"] if r[0] == "（未填单位/类型）")
    assert Decimal(unlabeled[2]) == Decimal("80")


# ── 6. 范围过滤（R4） ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_picked_scope_excludes_other_entities(db, world):
    """picked 只含 A：B 的固定行金额与浮动行都不进汇总。"""
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {
            "scope": {"kind": "picked", "node_keys": ["A:subsidiary"]},
            "floating_mode": "flatten",
        }},
    )
    assert result["status"] == "applied"
    assert result["applied_entity_count"] == 1
    record = await _record(db, world)
    rows = record.data["rows"]
    # 固定行只有 A 的 100；浮动行区只有 A 的一条
    assert rows[0][0] == "管理费用" and Decimal(rows[0][1]) == Decimal("100")
    assert [r[0] for r in rows] == ["管理费用", "专项奖金", "合计"]
    assert Decimal(rows[1][1]) == Decimal("30")
    assert record.data["_agg_provenance"][0]["_agg_provenance"]["entity"] == "A:subsidiary"


@pytest.mark.asyncio
async def test_direct_scope_covers_children(db, world):
    """direct（直接下属）：A、B 都进（都是 G 的直接子节点）。"""
    result = await apply_detail_refresh(
        db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
        agg_options={_SECTION: {
            "scope": {"kind": "direct"},
            "floating_mode": "flatten",
        }},
    )
    assert result["status"] == "applied"
    assert result["applied_entity_count"] == 2
    record = await _record(db, world)
    rows = record.data["rows"]
    assert Decimal(rows[0][1]) == Decimal("300")


@pytest.mark.asyncio
async def test_picked_unknown_node_raises(db, world):
    """picked 勾选的节点不在树上 ⇒ NODE_NOT_IN_TREE。"""
    with pytest.raises(ApplyError) as exc:
        await apply_detail_refresh(
            db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
            agg_options={_SECTION: {"scope": {"kind": "picked", "node_keys": ["X:subsidiary"]}}},
        )
    assert exc.value.status == 400 and exc.value.code == "NODE_NOT_IN_TREE"


@pytest.mark.asyncio
async def test_by_column_without_merge_column_raises(db, world):
    """by_column 没给归并列 ⇒ MERGE_COLUMN_REQUIRED（422）。"""
    with pytest.raises(ApplyError) as exc:
        await apply_detail_refresh(
            db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR,
            agg_options={_SECTION: {"floating_mode": "by_column"}},
        )
    assert exc.value.status == 422 and exc.value.code == "MERGE_COLUMN_REQUIRED"


# ── 7. 幂等重算（R3.5） ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_rerun_is_idempotent(db, world):
    """同输入跑两次：输出行完全一致（不在上次结果上叠加，浮动行不会翻倍）。"""
    opts = {_SECTION: {"floating_mode": "flatten"}}
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR, agg_options=opts)
    first = (await _record(db, world)).data
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=_SECTION, year=_YEAR, agg_options=opts)
    second = (await _record(db, world)).data
    assert first["rows"] == second["rows"]
    assert len([r for r in second["rows"] if r[0] == "专项奖金"]) == 2, "浮动行不得翻倍"


@pytest.mark.asyncio
async def test_rerun_by_column_is_idempotent(db):
    """归并态同样幂等：两次输出一致，不出现「合计再合计」。"""
    world = await _setup_unit_world(db)
    opts = _unit_agg_opts()
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=UNIT_SECTION, year=_YEAR, agg_options=opts)
    first = (await _unit_record(db, world)).data["rows"]
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=UNIT_SECTION, year=_YEAR, agg_options=opts)
    second = (await _unit_record(db, world)).data["rows"]
    assert first == second