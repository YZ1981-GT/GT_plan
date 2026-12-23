"""合并附注明细映射：来源合计 / 小计与它包含的行映射进同一目标行时不重复计入（spec consol-note-d1-refresh-integrity R4.3 / R6.2）。

2026-12-22 真实集团（tmp_consol_realrun/phase4/DFIX_RCA.md）：五-5-9 重药安徽「合 计」+ 明细都并进模板合计 ⇒ 491,400.04 =
2 × 245,700.02；五-5-1「小 计」「合 计」都并进合计 ⇒ 小计 + 合计。三处缺陷：读取层把带 is_total 的「小 计」判成合计、
确认层不拦合计与它包含的行进同一目标、汇总层判不准的合计按来源同一行之和写出。
"""
from __future__ import annotations

import itertools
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
from app.services import consol_note_mapping_rule_service as rule_svc
from app.services.consol_note_detail_apply_service import apply_detail_refresh
from app.services.consol_note_detail_source_service import (
    compute_source_structure_hash,
    extract_source_rows,
    load_source_tables,
)
from app.services.consol_note_detail_template_service import bind_template_version, create_template
from app.services.consol_note_section_mapping import resolve_standalone_section, resolve_standalone_table_name
from app.services.consol_note_source_overlap import OVERLAP_ISSUE_CODE, covered_rows, drop_overlaps

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # type: ignore[attr-defined]

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False, poolclass=StaticPool)
_SESSION = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [
    User.__table__, Project.__table__, ProjectUser.__table__, ConsolNoteDetailTemplate.__table__,
    ConsolNoteDetailTemplateVersion.__table__, ConsolNoteTemplateBinding.__table__, ConsolNoteMappingRule.__table__,
    ConsolNoteMappingBinding.__table__, ConsolNoteData.__table__, DisclosureNote.__table__,
    ConsolNoteTableMapping.__table__, ConsolNoteWorkbenchDraft.__table__, ConsolNoteMappingTemplate.__table__,
]
S = "五-66-1"  # 管理费用：两列金额（本期 / 上期），没有坏账准备列，不触发 R6.6 折叠
Y = 2025
WS_TOTALS = ["合 计", "合  计", "合\u3000计"]
WS_SUBTOTALS = ["小 计", "小  计", "小\u3000计"]


def _r(label, end, prior=None, total=False):
    """单体附注投影行的真实形态：合计类行只带 is_total、不带 row_type（note_sub_table_projector）。"""
    return {"label": label, "values": [end, prior], **({"is_total": True} if total else {})}


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with _SESSION() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> dict:
    user = User(id=uuid4(), username="ov", email="ov@test.com", hashed_password="x", role="partner")
    g = Project(id=uuid4(), name="G_2025", client_name="G", company_code="G", ultimate_company_code="G",
                report_scope="consolidated", audit_year=Y, audit_period_end=date(Y, 12, 31))
    kids = [Project(id=uuid4(), name=f"{n}_{Y}", client_name=n, company_code=c, parent_company_code="G",
                    ultimate_company_code="G", relation_to_parent="subsidiary", report_scope="standalone",
                    audit_year=Y, audit_period_end=date(Y, 12, 31)) for c, n in (("A", "甲公司"), ("B", "乙公司"))]
    db.add_all([user, g, *kids])
    await db.flush()
    return {"user": user, "g": g, "a": kids[0], "b": kids[1]}


async def _seed(db, project, rows):
    db.add(DisclosureNote(project_id=project.id, year=Y, note_section=resolve_standalone_section("soe", S),
                          section_title="管理费用", status="draft", table_data={"_tables": [{
                              "name": resolve_standalone_table_name("soe", S),
                              "headers": ["项目", "本期发生额", "上期发生额"], "rows": rows}]}))
    await db.flush()


async def _template(db, w, rows):
    tmpl = await create_template(db, template_type="soe", section_id=S, created_by=w["user"].id,
                                 rows=[{"canonical_name": n, "row_type": t} for n, t in rows])
    vid = UUID(tmpl["latest_version"]["id"])
    await bind_template_version(db, project_id=w["g"].id, section_id=S, template_version_id=vid, bound_by=w["user"].id)
    return vid, {r["canonical_name"]: r["target_row_id"] for r in tmpl["latest_version"]["rows"]}


async def _source(db, project):
    return (await load_source_tables(db, [project.id], S, Y, template_type="soe"))[project.id]


async def _legacy_rule(db, w, project, node_key, vid, mappings):
    """已确认的旧规则（绕过确认层，模拟 12-21 之前确认、现在仍有效的规则）。"""
    h = compute_source_structure_hash(S, (await _source(db, project)).rows)
    rule = ConsolNoteMappingRule(project_id=w["g"].id, section_id=S, template_version_id=vid, source_structure_hash=h,
                                 mappings=mappings, is_active=True)
    db.add(rule)
    await db.flush()
    db.add(ConsolNoteMappingBinding(project_id=w["g"].id, section_id=S, entity_node_key=node_key,
                                    entity_project_id=project.id, rule_id=rule.id, bound_source_hash=h, status="confirmed"))
    await db.flush()


async def _confirm(db, w, project, node_key, vid, mappings):
    st = await _source(db, project)
    h = compute_source_structure_hash(S, st.rows)
    return await rule_svc.confirm_mapping(
        db, project_id=w["g"].id, section_id=S, year=Y, template_version_id=vid, source_structure_hash=h,
        mappings=mappings, confirmed_by=w["user"].id,
        entity_node_keys=[{"node_key": node_key, "project_id": str(project.id), "hash": h,
                           "company_name": project.client_name, "source_table": st.table_name}],
        source_rows_by_entity={node_key: extract_source_rows(st.rows)})


async def _record(db, w):
    return (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == w["g"].id, ConsolNoteData.section_id == S))).scalar_one()


def _m(label, target, action="map_merge"):
    return {"source_label": label, "target_row_id": target, "mapping_action": action}


# ── 纯函数：包含关系 ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("total_label", WS_TOTALS)
@pytest.mark.parametrize("sub_label", WS_SUBTOTALS)
def test_covered_rows_expands_layers_and_ignores_whitespace(total_label, sub_label):
    rows = [{"label": "甲"}, {"label": "乙"}, {"label": sub_label}, {"label": "减：坏账准备"}, {"label": total_label}]
    assert covered_rows(rows) == {2: frozenset({0, 1}), 4: frozenset({0, 1, 2, 3})}, "小计 = 明细；合计 = 小计 − 减项（逐层展开）"
    assert covered_rows([{"label": total_label, "row_type": "total"}]) == {0: frozenset()}, "只有合计：不包含任何行"


def test_drop_overlaps_only_removes_duplicated_columns():
    """合计行另有明细没有的列（如坏账准备只写在合计行）：那一列照常计入，只剔除与明细重复的列。"""
    rows = [{"label": "甲", "row_type": "data"}, {"label": "合 计", "row_type": "total"}]
    contribs = [{"source_index": 0, "source_label": "甲", "target_row_id": "T", "target_name": "合计", "amounts": {"1": "10"}},
                {"source_index": 1, "source_label": "合 计", "target_row_id": "T", "target_name": "合计",
                 "amounts": {"1": "10", "2": "3"}}]
    amounts = {0: {1: Decimal("20"), 2: Decimal("3")}}
    issues = drop_overlaps(rows, contribs, amounts, {"T": 0}, "A:sub")
    assert amounts == {0: {1: Decimal("10"), 2: Decimal("3")}}
    assert contribs[1]["amounts"] == {"2": "3"} and contribs[1]["excluded_amounts"] == {"1": "10"}
    assert [i["code"] for i in issues] == [OVERLAP_ISSUE_CODE] and "「甲」" in issues[0]["reason"]


def test_drop_overlaps_keeps_total_when_covered_rows_are_zero():
    """明细全为 0、来源合计有数（来源自身不平）：不剔除来源合计，不丢数。"""
    rows = [{"label": "甲", "row_type": "data"}, {"label": "合 计", "row_type": "total"}]
    contribs = [{"source_index": 0, "source_label": "甲", "target_row_id": "T", "amounts": {"1": "0"}},
                {"source_index": 1, "source_label": "合 计", "target_row_id": "T", "amounts": {"1": "100"}}]
    amounts = {0: {1: Decimal("100")}}
    assert drop_overlaps(rows, contribs, amounts, {"T": 0}, "A:sub") == []
    assert amounts == {0: {1: Decimal("100")}} and "excluded_amounts" not in contribs[1]


def test_confirm_and_apply_layers_agree_on_every_assignment():
    """固定一张表（甲、乙、小 计、合 计），每行映射到 T1 / T2 / 忽略的全部 81 种组合：确认层拦下 ⇔ 结构上有重叠 ⇔
    汇总层（金额全非零）会剔除。确认层放行的映射，汇总层一定什么都不剔。"""
    rows = [{"label": "甲", "row_type": "data"}, {"label": "乙", "row_type": "data"},
            {"label": "小 计", "row_type": "subtotal"}, {"label": "合 计", "row_type": "total"}]
    contains = {2: {0, 1}, 3: {0, 1, 2}}
    template = [{"target_row_id": "T1", "canonical_name": "一"}, {"target_row_id": "T2", "canonical_name": "二"}]
    for assign in itertools.product(("T1", "T2", None), repeat=4):
        mappings = [_m(r["label"], t) if t else {"source_label": r["label"], "mapping_action": "ignore", "ignore_reason": "x"}
                    for r, t in zip(rows, assign)]
        overlap = any(assign[i] and any(assign[j] == assign[i] for j in inner) for i, inner in contains.items())
        try:
            rule_svc._check_total_double_claims(S, mappings, {"A:sub": rows}, set(), template, {})
            rejected = False
        except rule_svc.MappingRuleError as exc:
            assert exc.code == "SOURCE_TOTAL_DOUBLE_CLAIM"
            rejected = True
        contribs = [{"source_index": i, "source_label": rows[i]["label"], "target_row_id": t, "amounts": {"1": str(i + 1)}}
                    for i, t in enumerate(assign) if t]
        amounts = {k: {1: Decimal(0)} for k in range(2)}
        dropped = drop_overlaps(rows, contribs, amounts, {"T1": 0, "T2": 1}, "A:sub")
        assert rejected == overlap == bool(dropped), assign


# ── 读取层：带 is_total 的小计 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("sub_label", WS_SUBTOTALS)
def test_reader_is_total_subtotal_label_reads_as_subtotal_and_soe_aging_folds(sub_label):
    """真实投影只带 is_total：「小 计」须判小计，R6.6 才把小计 / 减：坏账准备折进合计行的账面余额 + 坏账准备列。"""
    from app.services.consol_note_formula_service import find_table
    from app.services.consol_note_standalone_reader import read_source_table

    rows = [_r("1年以内（含1年）", 100, 90), _r("1至2年", 50, 40), _r(sub_label, 150, 130, True),
            _r("减：坏账准备", 15, 12), _r("合 计", 135, 118, True)]
    td = {"_tables": [{"name": "（1）按账龄披露应收账款", "headers": ["账  龄", "期末数", "期初数"], "rows": rows}]}
    consol = find_table("soe", "五-5-1")
    src = read_source_table(td, consol_table=consol, table_name="（1）按账龄披露应收账款", title=consol.get("title"),
                            section_title="应收账款", std="soe", consol_section_id="五-5-1", standalone_section="八、5")
    assert src.folded_rows == [sub_label, "减：坏账准备"]
    assert [(r["label"], r["row_type"]) for r in src.rows] == [
        ("1年以内（含1年）", "data"), ("1至2年", "data"), ("合 计", "total")]
    assert src.rows[-1]["values"] == [150, 15, 130, 12], "合计行：账面余额 = 小计，坏账准备 = 减：坏账准备"


@pytest.mark.parametrize("label", [*WS_TOTALS, "合计", "总 计"])
def test_reader_is_total_grand_total_stays_total(label):
    from app.services.consol_note_standalone_reader import _source_row_type

    assert _source_row_type({"label": label, "is_total": True}, label) == "total"
    assert _source_row_type({"label": label}, label) == "total"


# ── 汇总层：已确认的旧规则 ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_apply_total_and_detail_into_same_target_counts_once(db, world):
    """① 重药安徽式：「合 计」与唯一明细都并进模板合计（模板只有一行合计）。"""
    await _seed(db, world["a"], [_r("万顺中西医结合门诊部", 245700.02), _r("合 计", 245700.02, total=True)])
    await _seed(db, world["b"], [_r("合 计", 0, total=True)])
    vid, t = await _template(db, world, [("合计", "total")])
    await _legacy_rule(db, world, world["a"], "A:sub", vid,
                       [_m("合 计", t["合计"]), _m("万顺中西医结合门诊部", t["合计"])])
    await _legacy_rule(db, world, world["b"], "B:sub", vid, [_m("合 计", t["合计"], "map")])
    result = await apply_detail_refresh(db, project_id=world["g"].id, section_id=S, year=Y)
    record = await _record(db, world)
    assert record.data["rows"][0][:2] == ["合计", "245700.02"]
    assert [i["code"] for i in result["overlap_excluded"]] == [OVERLAP_ISSUE_CODE]
    contribs = {c["source_label"]: c for p in record.data["_detail_provenance"] if p["entity_node_key"] == "A:sub"
                for c in p["contributions"]}
    assert contribs["合 计"]["amounts"] == {} and contribs["合 计"]["excluded_amounts"] == {"1": "245700.02"}
    assert "按「万顺中西医结合门诊部」计入" in contribs["合 计"]["excluded_reason"]
    trace = record.data["_source_trace"]
    assert any(i.get("code") == OVERLAP_ISSUE_CODE for i in trace["issues"])
    cell = next(c for c in trace["cells"] if c["row"] == 0 and c["col"] == 1)
    assert [s["source_label"] for s in cell["sources"] if s["entity_node_key"] == "A:sub"] == ["万顺中西医结合门诊部"]
    assert not cell.get("incomplete"), "剔除后本格贡献之和 = 写入值"


@pytest.mark.asyncio
async def test_apply_subtotal_and_total_into_same_target_counts_once(db, world):
    """② 五-5-1 式：「小 计」「合 计」都并进合计（模板有「减：坏账准备」行，合计判不准）。"""
    await _seed(db, world["a"], [_r("1年以内", 100, 90), _r("1至2年", 50, 40), _r("小 计", 150, 130, True),
                                 _r("减：坏账准备", 15, 12), _r("合 计", 135, 118, True)])
    vid, t = await _template(db, world, [("1年以内", "data"), ("1至2年", "data"), ("减：坏账准备", "data"), ("合计", "total")])
    await _legacy_rule(db, world, world["a"], "A:sub", vid, [
        _m("1年以内", t["1年以内"], "map"), _m("1至2年", t["1至2年"], "map"), _m("小 计", t["合计"]),
        _m("减：坏账准备", t["减：坏账准备"], "map"), _m("合 计", t["合计"])])
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=S, year=Y)
    rows = {r[0]: r[1:3] for r in (await _record(db, world)).data["rows"]}
    assert rows["合计"] == ["150.00", "130.00"], "小计 150 + 合计 135 原先写成 285"
    assert rows["1年以内"] == ["100.00", "90.00"] and rows["减：坏账准备"] == ["15.00", "12.00"]


@pytest.mark.asyncio
async def test_apply_total_with_grandchild_detail_in_same_target(db, world):
    """合计经小计间接包含的明细也算：「合 计」与「1年以内」进同一目标，「小 计」忽略。"""
    await _seed(db, world["a"], [_r("1年以内", 100), _r("1至2年", 50), _r("小 计", 150, total=True),
                                 _r("减：坏账准备", 15), _r("合 计", 135, total=True)])
    vid, t = await _template(db, world, [("1至2年", "data"), ("减：坏账准备", "data"), ("合计", "total")])
    await _legacy_rule(db, world, world["a"], "A:sub", vid, [
        _m("1年以内", t["合计"]), _m("1至2年", t["1至2年"], "map"),
        {"source_label": "小 计", "mapping_action": "ignore", "ignore_reason": "合计重算"},
        _m("减：坏账准备", t["减：坏账准备"], "map"), _m("合 计", t["合计"])])
    await apply_detail_refresh(db, project_id=world["g"].id, section_id=S, year=Y)
    rows = {r[0]: r[1] for r in (await _record(db, world)).data["rows"]}
    assert rows["合计"] == "100.00", "合计 135 包含 1年以内 100：不能再加一次（原先 235）"


@pytest.mark.asyncio
async def test_apply_only_total_sources_still_sum(db, world):
    """④ 来源只有合计、没有明细：各企业合计之和（R6.5 线性汇总），确认层放行、汇总层不剔除。"""
    await _seed(db, world["a"], [_r("合 计", 100, 80, True)])
    await _seed(db, world["b"], [_r("合\u3000计", 60, 50, True)])
    vid, t = await _template(db, world, [("合计", "total")])
    await _confirm(db, world, world["a"], "A:sub", vid, [_m("合 计", t["合计"], "map")])
    await _confirm(db, world, world["b"], "B:sub", vid, [_m("合\u3000计", t["合计"], "map")])
    result = await apply_detail_refresh(db, project_id=world["g"].id, section_id=S, year=Y)
    assert (await _record(db, world)).data["rows"][0][:3] == ["合计", "160.00", "130.00"]
    assert result["overlap_excluded"] == []


@pytest.mark.asyncio
async def test_apply_detail_to_detail_and_total_to_total_unchanged(db, world):
    """⑤ 明细 → 明细（含两行合并进一行）、合计 → 合计：照常，确认层放行、汇总层不剔除。"""
    await _seed(db, world["a"], [_r("甲", 10, 1), _r("乙", 20, 2), _r("丙", 5, 3), _r("合 计", 35, 6, True)])
    vid, t = await _template(db, world, [("甲乙", "data"), ("丙", "data"), ("合计", "total")])
    await _confirm(db, world, world["a"], "A:sub", vid, [
        _m("甲", t["甲乙"]), _m("乙", t["甲乙"]), _m("丙", t["丙"], "map"), _m("合 计", t["合计"], "map")])
    result = await apply_detail_refresh(db, project_id=world["g"].id, section_id=S, year=Y)
    rows = {r[0]: r[1:3] for r in (await _record(db, world)).data["rows"]}
    assert rows == {"甲乙": ["30.00", "3.00"], "丙": ["5.00", "3.00"], "合计": ["35.00", "6.00"]}
    assert result["overlap_excluded"] == []


# ── 确认层 ──────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("total_label", WS_TOTALS)
async def test_confirm_rejects_total_and_detail_into_same_target_with_location(db, world, total_label):
    """③ 确认前拦下，报错定位到合并表、企业、来源表、行与目标行；不落规则。"""
    await _seed(db, world["a"], [_r("万顺中西医结合门诊部", 245700.02), _r(total_label, 245700.02, total=True)])
    vid, t = await _template(db, world, [("合计", "total")])
    with pytest.raises(rule_svc.MappingRuleError) as err:
        await _confirm(db, world, world["a"], "A:sub", vid,
                       [_m(total_label, t["合计"]), _m("万顺中西医结合门诊部", t["合计"])])
    exc = err.value
    assert exc.code == "SOURCE_TOTAL_DOUBLE_CLAIM" and exc.status == 400
    table = resolve_standalone_table_name("soe", S)
    for part in (f"合并表 {S}", "企业「甲公司」", f"来源表「{table}」", f"「{total_label}」", "「万顺中西医结合门诊部」",
                 "目标行「合计」", "重复计入"):
        assert part in exc.message, part
    conflict = exc.detail["conflicts"][0]
    assert (conflict["node_key"], conflict["target_row_id"], conflict["total_row"]["label"],
            [r["label"] for r in conflict["covered_rows"]]) == ("A:sub", t["合计"], total_label, ["万顺中西医结合门诊部"])
    assert (await db.execute(sa.select(sa.func.count()).select_from(ConsolNoteMappingRule))).scalar_one() == 0


@pytest.mark.asyncio
async def test_confirm_rejects_subtotal_and_total_into_same_target(db, world):
    await _seed(db, world["a"], [_r("1年以内", 100), _r("小\u3000计", 100, total=True), _r("合 计", 100, total=True)])
    vid, t = await _template(db, world, [("1年以内", "data"), ("合计", "total")])
    with pytest.raises(rule_svc.MappingRuleError) as err:
        await _confirm(db, world, world["a"], "A:sub", vid,
                       [_m("1年以内", t["1年以内"], "map"), _m("小\u3000计", t["合计"]), _m("合 计", t["合计"])])
    assert err.value.code == "SOURCE_TOTAL_DOUBLE_CLAIM" and "「合 计」包含「小\u3000计」" in err.value.message


@pytest.mark.asyncio
async def test_workbench_confirm_reports_double_claim_by_company_and_table(db, world):
    """③ 工作台确认：问题清单带错误码与定位到企业、来源表、行的中文原因，整体不落库。"""
    from app.services import consol_note_workbench_service as wb

    db.add(DisclosureNote(project_id=world["a"].id, year=Y, note_section="八、1", section_title="货币资金", status="draft",
                          table_data={"_tables": [{"name": "货币资金", "headers": ["项目", "期末余额", "期初余额"], "rows": [
                              _r("库存现金", 10, 1), _r("银行存款", 20, 2), _r("合 计", 30, 3, True)]}]}))
    await db.flush()
    tmpl = await create_template(db, template_type="soe", section_id="五-1-1", created_by=world["user"].id, rows=[
        {"canonical_name": "库存现金"}, {"canonical_name": "银行存款"}, {"canonical_name": "合计", "row_type": "total"}])
    await bind_template_version(db, project_id=world["g"].id, section_id="五-1-1",
                                template_version_id=UUID(tmpl["latest_version"]["id"]), bound_by=world["user"].id)
    kw = dict(project_id=world["g"].id, year=Y, consol_parent="货币资金")
    data = await wb.load_workbench(db, **kw)
    tables = [m for m in data["table_mappings"] if m["consol_section_id"] == "五-1-1"]
    rows = await wb.suggest_rows(db, **kw, node_key=None, table_mappings=tables)
    total = next(r["target_row_id"] for r in rows if r["source_label"] == "合 计")
    for r in rows:
        if r["source_label"] == "库存现金":
            r.update(mapping_action="map", target_row_id=total)
    with pytest.raises(wb.WorkbenchError) as err:
        await wb.confirm_workbench(db, **kw, node_key=None, table_mappings=tables, row_mappings=rows,
                                   user_id=world["user"].id)
    problem = next(p for p in err.value.detail["problems"] if p.get("code") == "SOURCE_TOTAL_DOUBLE_CLAIM")
    for part in ("合并表 五-1-1", "企业「甲公司」", "来源表「货币资金」", "「合 计」包含「库存现金」", "目标行「合计」"):
        assert part in problem["reason"], part
    assert (await db.execute(sa.select(sa.func.count()).select_from(ConsolNoteMappingRule))).scalar_one() == 0
