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
from app.models.consol_push_models import ConsolNoteFormula
from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplate,
    ConsolNoteDetailTemplateVersion,
    ConsolNoteMappingBinding,
    ConsolNoteMappingRule,
    ConsolNoteTemplateBinding,
)
from app.models.core import Project, User
from app.models.consol_note_workbench_models import ConsolNoteTableMapping
from app.models.report_models import DisclosureNote, ReportConfig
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
    ConsolNoteData.__table__, DisclosureNote.__table__, ConsolNoteFormula.__table__,
    ReportConfig.__table__, ConsolNoteTableMapping.__table__,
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
        mappings.append({"source_label": "专项奖金", "mapping_action": "float"})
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
# 单位列需保留原文；同主体的正向证据来自原表独立的统一社会信用代码列。
UNIT_SECTION = "十一-关联方应收应付款-2"
UNIT_STANDALONE_SECTION = "十一、关联方应收应付款项"
UNIT_TABLE = "应付关联方款项"
UNIT_HEADERS = ["项目名称", "关联方", "期末余额", "期初余额"]
UNIT_SOURCE_A = [["费用报销款", "甲集团", "100", "80"], ["往来暂付款", "甲集团", "30", "20"]]
UNIT_SOURCE_B = [["费用报销款", "乙集团", "200", "160"], ["往来暂付款", "甲集团", "50", "40"]]


def _test_uscc(prefix: str) -> str:
    from app.services.uscc_validator import USCC_CHARSET, validate_uscc

    return next(prefix + digit for digit in USCC_CHARSET if validate_uscc(prefix + digit)[0])


async def _setup_unit_world(db: AsyncSession, *, names=("甲集团", "甲集团"), codes=(None, None), missing=False) -> dict:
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
    for pid, rows, name, code in zip((a.id, b.id), (UNIT_SOURCE_A, UNIT_SOURCE_B), names, codes):
        headers = [UNIT_HEADERS[0], *(UNIT_HEADERS[1:2] if not missing else []), *UNIT_HEADERS[2:], "统一社会信用代码"]
        db.add(DisclosureNote(
            project_id=pid, year=_YEAR, note_section=UNIT_STANDALONE_SECTION,
            section_title="关联方应收应付款项", status="draft",
            table_data={"_tables": [{
                "name": UNIT_TABLE, "headers": headers,
                "rows": [{"label": r[0], "values": ([name if i else r[1]] if not missing else [])
                          + [float(r[2]), float(r[3]), code if i else None],
                          "is_total": False, "row_type": "data"} for i, r in enumerate(rows)],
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
            {"source_label": "往来暂付款", "mapping_action": "float"},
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
@pytest.mark.parametrize('case, expected, labels', [
    ('same', ['80.00'], ['甲集团']),
    ('different', ['30.00', '50.00'], ['甲集团', '甲集团']),
    ('unknown', ['30.00', '50.00'], ['甲集团', '甲集团']),
    ('blank', ['30.00', '50.00'], ['（未填单位/类型）', '（未填单位/类型）']),
    ('two_names', ['30.00', '50.00'], ['甲集团', '乙集团']),
])
async def test_by_column_via_source_values_unit_column(db, case, expected, labels):
    from app.services.consol_note_subtree_reaggregate import reaggregate_subtree

    code_a = _test_uscc('91310000000000001')
    code_b = _test_uscc('91310000000000002')
    codes = {'same': (code_a, code_a), 'different': (code_a, code_b), 'two_names': (code_a, code_b)}.get(case, (None, None))
    names = {'blank': (None, ''), 'two_names': ('甲集团', '乙集团')}.get(case, ('甲集团', '甲集团'))
    world = await _setup_unit_world(db, names=names, codes=codes)
    rule = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    rule.agg_options = _unit_agg_opts()[UNIT_SECTION]
    pid = world['g'].id
    await db.commit()
    async with _SESSION() as fresh:
        for step in ('single', 'single', 'subtree', 'subtree'):
            if step == 'single':
                result = await apply_detail_refresh(fresh, project_id=pid, section_id=UNIT_SECTION,
                                                    year=_YEAR, node_key='G:consol')
                assert result['status'] == 'applied', result
                if case in ('unknown', 'blank'):
                    assert result['agg_summary']['unverified_subject_rows'] == 2
            else:
                result = await reaggregate_subtree(fresh, pid, _YEAR, node_key='G:consol', section_ids=[UNIT_SECTION])
                assert result['status'] == 'persisted', result
            root = (await fresh.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == 'G:consol'))).one()
            rows = root.data['rows']
            assert rows[0][2:] == ['300.00', '240.00']
            assert rows[-1] == ['合计', '', '380.00', '300.00']
            actual = [(r[0], r[1], r[2]) for r in rows[1:-1]]
            assert sorted(actual) == sorted(zip(labels, ['', ''] if case == 'blank' else labels, expected))
            if step == 'single':
                ordered = actual
            else:
                assert actual == ordered
            entries = root.data['_agg_provenance']
            assert sum(len(p['_agg_provenance']['merged_from']) for p in entries) == 2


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
    # agg_summary 带范围企业数与表标题（任务 5 确认回报用）；口径键与任务 2 一致
    # （任务 8 起另带 entity_row_counts 溯源明细，主干键断言不变）
    summary = {k: v for k, v in result["agg_summary"].items() if k != "entity_row_counts"}
    assert summary == {"mode": "flatten", "flatten_rows": 2, "merged_groups": 0,
                       "scope_entity_count": 2, "table_title": "管理费用"}
    # 任务 8：每企业行数明细带树解析出的中文企业名
    assert sorted(result["agg_summary"]["entity_row_counts"], key=lambda entry: entry['entity']) == [
        {"entity": "A:subsidiary", "name": "甲公司", "rows": 1},
        {"entity": "B:subsidiary", "name": "乙公司", "rows": 1},
    ]
    record = await _record(db, world)
    rows = record.data["rows"]
    labels = [r[0] for r in rows]
    # 固定行区：管理费用；浮动行区：两条专项奖金（A、B 各一条，先序）；合计在最后
    assert labels == ["管理费用", "专项奖金", "专项奖金", "合计"]
    # 固定行求和不变：300
    assert Decimal(rows[0][1]) == Decimal("300")
    # 平汇金额照抄不求和：A=30、B=50（不是 80）
    assert sorted(Decimal(r[1]) for r in rows[1:3]) == [Decimal('30'), Decimal('50')]
    # 混合合计在最终行序上重算，固定与浮动明细各计一次。
    assert Decimal(rows[3][1]) == Decimal("380")
    # 溯源：_agg_provenance 每行带 entity + source_label + merged_from
    prov = record.data["_agg_provenance"]
    assert sorted(p["_agg_provenance"]["entity"] for p in prov) == ["A:subsidiary", "B:subsidiary"]
    assert all(p["_agg_provenance"]["source_label"] == "专项奖金" for p in prov)
    assert all(p["_agg_provenance"]["merged_from"] == [] for p in prov)
    # 浮动行不写进 _detail_provenance（design §4：避免污染现有 provenance 消费方）
    for entry in record.data["_detail_provenance"]:
        assert all(c["source_label"] != "专项奖金" for c in entry["contributions"])


# ── 4/5. by_column 每组一行合计 + 合计重算不采信来源 + 单行组成行（R3.2 / R8.1） ──


@pytest.mark.asyncio
async def test_missing_source_merge_column_is_not_mistaken_for_empty_cell(db):
    world = await _setup_unit_world(db, missing=True)
    with pytest.raises(ApplyError) as error:
        await apply_detail_refresh(db, project_id=world['g'].id, section_id=UNIT_SECTION, year=_YEAR,
                                   agg_options=_unit_agg_opts())
    assert error.value.code == 'MERGE_SOURCE_COLUMN_UNRESOLVED'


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


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['flatten', 'by_column'])
async def test_confirmed_scope_single_and_subtree_twice(db, world, mode):
    from app.services.consol_note_subtree_reaggregate import reaggregate_subtree

    pid = world['g'].id
    kw = dict(project_id=pid, year=_YEAR)
    second = await apply_detail_refresh(db, **kw, section_id=_SECTION, node_key='B:subsidiary')
    assert second['applied_entity_count'] == 1  # 乙的旧记录仍可被子树读取
    rule = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    rule.agg_options = {'scope': {'kind': 'picked', 'node_keys': ['A:subsidiary']}, 'floating_mode': mode}
    if mode == 'by_column':
        rule.agg_options = {**rule.agg_options, 'merge_column': {'header': '项  目', 'index': 2}}
    await db.commit()
    async with _SESSION() as fresh:
        expected = [['管理费用', '100.00', '80.00'], ['专项奖金', '30.00', '20.00'], ['合计', '130.00', '100.00']]
        for _ in range(2):
            result = await apply_detail_refresh(fresh, **kw, section_id=_SECTION, node_key='G:consol')
            assert result['applied_entity_count'] == result['out_of_scope_count'] == 1
            root = (await fresh.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == 'G:consol'))).one()
            assert root.data['rows'] == expected
        for _ in range(2):
            result = await reaggregate_subtree(fresh, pid, _YEAR, node_key='G:consol', section_ids=[_SECTION])
            assert result['status'] == 'persisted', result
            assert root.data['rows'] == expected
            children = {c['node_key']: c for c in root.data['_subtree_provenance']['children']}
            assert children['B:subsidiary']['reason'] == '不在该表汇总范围内'
            assert not children['B:subsidiary']['included']


@pytest.mark.asyncio
@pytest.mark.parametrize(('keys', 'node_key', 'code'), [
    ([], 'G:consol', 'EMPTY_AGG_SCOPE'),
    (['A:subsidiary', 'removed:subsidiary'], 'G:consol', 'NODE_NOT_IN_TREE'),
    (['A:subsidiary'], 'B:subsidiary', 'EMPTY_AGG_SCOPE'),
])
async def test_invalid_confirmed_scope_preserves_rows(db, world, keys, node_key, code):
    from app.services.consol_note_subtree_reaggregate import reaggregate_subtree

    pid = world['g'].id
    await apply_detail_refresh(db, project_id=pid, year=_YEAR, section_id=_SECTION)
    before = (await _record(db, world)).data
    rule = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    rule.agg_options = {'scope': {'kind': 'picked', 'node_keys': keys}}
    await db.flush()
    with pytest.raises(ApplyError) as exc:
        await apply_detail_refresh(db, project_id=pid, year=_YEAR, section_id=_SECTION, node_key=node_key)
    assert exc.value.code == code
    result = await reaggregate_subtree(db, pid, _YEAR, node_key=node_key, section_ids=[_SECTION])
    assert result['status'] == 'failed', result
    assert (await _record(db, world)).data == before


@pytest.mark.asyncio
async def test_mixed_protection_follows_source_then_ambiguity_rolls_back_chapter(db, world):
    from copy import deepcopy

    from app.services.consol_note_subtree_reaggregate import reaggregate_subtree

    pid = world['g'].id
    kwargs = dict(project_id=pid, year=_YEAR, section_id=_SECTION)
    root_key = 'G:consol'
    key_a = 'A:subsidiary'
    rule = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    rule.agg_options = {'scope': {'kind': 'all'}, 'floating_mode': 'flatten'}
    await apply_detail_refresh(db, **kwargs, node_key=root_key)
    root = (await db.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == root_key))).one()
    start = root.data['_agg_floating_start']
    index_a = next(i for i, item in enumerate(root.data['_agg_provenance'], start)
                   if item['_agg_provenance']['entity'] == key_a)
    old = deepcopy(root.data)
    old['rows'][index_a][1] = '35.00'
    old['manual_cells'] = [{'row': 0, 'col': 2}]
    root.data = old
    root.locked_cells = [{'row_index': index_a, 'col_index': 1}]
    # 让原锁定行在已保存表中移动，但保留其实际来源身份。
    swapped = deepcopy(old)
    swapped['rows'][start:start+2] = list(reversed(swapped['rows'][start:start+2]))
    swapped['_agg_provenance'].reverse()
    moved = start + 1 - (index_a - start)
    swapped['manual_cells'] = [{'row': 0, 'col': 2}]
    root.data = swapped
    root.locked_cells = [{'row_index': moved, 'col_index': 1}]
    for step in ('single', 'subtree'):
        if step == 'single':
            result = await apply_detail_refresh(db, **kwargs, node_key=root_key)
            assert result['status'] == 'applied'
        else:
            result = await reaggregate_subtree(db, pid, _YEAR, node_key=root_key, section_ids=[_SECTION])
            assert result['status'] == 'persisted', result
        assert root.data['rows'][index_a][1] == '35.00'
        assert root.data['rows'][-1][1] == '385.00'
        assert root.locked_cells == [{'row_index': index_a, 'col_index': 1}]
        assert root.data['manual_cells'] == [{'row': 0, 'col': 2}]

    # 同名旧行即使仍有旁注，若所有可区分的列都被保护，也不能靠下标猜。
    ambiguous = deepcopy(root.data)
    ambiguous['manual_cells'].append({'row': index_a, 'col': 2})
    root.data = ambiguous
    await db.flush()
    with pytest.raises(ApplyError) as err:
        await apply_detail_refresh(db, **kwargs, node_key=root_key)
    assert err.value.code == 'PROTECTED_ROW_UNRESOLVED'
    leaves_filter = sa.select(ConsolNoteData).where(ConsolNoteData.node_key == key_a)
    leaf = (await db.scalars(leaves_filter)).one()
    before_leaf = deepcopy(leaf.data)
    result = await reaggregate_subtree(db, pid, _YEAR, node_key=root_key, section_ids=[_SECTION])
    assert result['status'] == 'failed' and '无法唯一定位' in str(result), result
    await db.refresh(root)
    await db.refresh(leaf)
    assert root.data == ambiguous
    assert root.locked_cells == [{'row_index': index_a, 'col_index': 1}]
    assert leaf.data == before_leaf


@pytest.mark.asyncio
@pytest.mark.parametrize('ambiguous_total', [False, True])
async def test_mixed_subtotal_ratio_negative_and_empty_in_both_services(db, world, monkeypatch, ambiguous_total):
    from app.services import consol_note_formula_service, consol_note_subtree_reaggregate
    from app.services.consol_note_detail_template_service import add_version

    # 仅替换该章节的样本模板配置；认表、读单体、映射、写库均走真实服务。
    table = {'title': '管理费用', 'headers': ['项目', '本期发生额', '比例', '备注', '上期发生额'],
             'header_rows': [[{'text': '项目', 'rowspan': 2}, {'text': '本期金额', 'colspan': 2},
                              {'text': '备注', 'rowspan': 2}, {'text': '上期发生额', 'rowspan': 2}],
                             [{'text': '本期发生额'}, {'text': '比例'}]]}
    original = consol_note_formula_service.find_table
    def find(standard, sid):
        return table if sid == _SECTION else original(standard, sid)
    monkeypatch.setattr(consol_note_formula_service, 'find_table', find)
    monkeypatch.setattr(consol_note_subtree_reaggregate, 'find_table', find)
    pid = world['g'].id
    rules = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    old_version = await db.get(ConsolNoteDetailTemplateVersion, world['vid'])
    fixed = old_version.rows[0]
    skeleton = [{'canonical_name': '固定部分：', 'row_type': 'header'}, fixed,
                {'canonical_name': '固定小计', 'row_type': 'subtotal'}, old_version.rows[1]]
    if ambiguous_total:
        skeleton.insert(3, {'canonical_name': '分区合计', 'row_type': 'total'})
    version = await add_version(db, old_version.template_id, created_by=world['user'].id, rows=skeleton)
    vid = UUID(version['id'])
    await bind_template_version(db, project_id=pid, section_id=_SECTION, template_version_id=vid,
                                bound_by=world['user'].id, confirm=True)
    rules.template_version_id = vid
    rules.mappings = [{**m, 'target_row_id': version['rows'][1]['target_row_id']}
                      if m['mapping_action'] == 'map' else m for m in rules.mappings]
    rules.agg_options = {'scope': {'kind': 'all'}, 'floating_mode': 'flatten'}
    for note in (await db.scalars(sa.select(DisclosureNote))).all():
        source = note.table_data['_tables'][0]
        fixed_amount, float_amount = (100, 30) if note.project_id == world['a'].id else (200, -50)
        source = {**source, 'headers': table['headers'], 'rows': [
            _row('管理费用', [fixed_amount, 999, None, None]),
            _row('专项奖金', [float_amount, 999, '007' if float_amount > 0 else '修正', 0 if float_amount > 0 else None]),
        ]}
        note.table_data = {'_tables': [source]}
    await db.flush()
    if ambiguous_total:
        old = {'rows': [['已审核旧结果', '999.00']]}
        db.add(ConsolNoteData(project_id=pid, year=_YEAR, section_id=_SECTION, node_key='G:consol', data=old))
        await db.flush()
        with pytest.raises(ApplyError) as error:
            await apply_detail_refresh(db, project_id=pid, year=_YEAR, section_id=_SECTION, node_key='G:consol')
        assert error.value.code == 'FLOATING_TOTAL_UNRESOLVED'
        result = await consol_note_subtree_reaggregate.reaggregate_subtree(db, pid, _YEAR, node_key='G:consol',
                                                                            section_ids=[_SECTION])
        assert result['status'] == 'failed' and '所属合计' in str(result)
        root = (await db.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == 'G:consol'))).one()
        assert root.data == old
        return
    for step in ('single', 'subtree'):
        if step == 'single':
            result = await apply_detail_refresh(db, project_id=pid, year=_YEAR, section_id=_SECTION, node_key='G:consol')
            assert result['status'] == 'applied', result
        else:
            result = await consol_note_subtree_reaggregate.reaggregate_subtree(db, pid, _YEAR, node_key='G:consol',
                                                                                section_ids=[_SECTION])
            assert result['status'] == 'persisted', result
        root = (await db.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == 'G:consol'))).one()
        rows = root.data['rows']
        assert rows[:3] == [['固定部分：', '', '', '', ''], ['管理费用', '300.00', '107.14', '', ''],
                           ['固定小计', '300.00', '107.14', '', '']]
        assert sorted(rows[3:5]) == [['专项奖金', '-50.00', '-17.86', '修正', ''],
                                    ['专项奖金', '30.00', '10.71', '007', '0.00']]
        assert rows[-1] == ['合计', '280.00', '100.00', '', '0.00']
    initial = (await db.scalars(sa.select(ConsolNoteData).where(ConsolNoteData.node_key == 'G:consol'))).one()
    rows = [row[:] for row in initial.data['rows']]
    rows[-1][2:4] = ['锁定比例', '手工总计备注']
    initial.data = {**initial.data, 'rows': rows, 'manual_cells': [{'row': len(rows)-1, 'col': 3}]}
    initial.locked_cells = [{'row_index': len(rows)-1, 'col_index': 2}]
    result = await consol_note_subtree_reaggregate.reaggregate_subtree(db, pid, _YEAR, node_key='G:consol',
                                                                        section_ids=[_SECTION])
    assert result['status'] == 'persisted'
    assert initial.data['rows'][-1] == ['合计', '280.00', '锁定比例', '手工总计备注', '0.00']
