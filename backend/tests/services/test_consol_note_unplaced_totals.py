"""合并附注：来源合计没有可安放的明细 ⇒ 按「未放置」报出（spec consol-note-d1-refresh-integrity R6.2 / R6.3）。

2026-12-23 真实集团五-5-1（tmp_consol_realrun/phase4/DFIX_REPORT.md 7.2 (e)、八-4）：合计按账龄行重算，只报「合 计」的宜宾
临港店 959,122.72 与「合 计」期初和账龄明细不符的医疗器械 979,524,432.79 进不了合计，修复前不提示、节点显示已完整汇总。
合计数照旧按构成重算；没安放的来源合计并入未完整企业（明细汇总）/ 未放置行（子树汇总），节点标未完整、上级随之处理。

世界同 test_consol_note_subtree_reaggregate（SQLite 全表）：G 合并 ─ A 合并（A 本部 / A1）/ B；章节五-1-1（期末 / 期初两列金额）。
明细汇总用例自建模板与已确认规则；子树汇总用例按来源建议绑定模板、全部按建议确认，跑生产重新汇总。
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest
import sqlalchemy as sa
from hypothesis import given, settings, strategies as st

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import ConsolNoteMappingBinding, ConsolNoteMappingRule
from app.services.consol_note_detail_apply_service import apply_detail_refresh
from app.services.consol_note_detail_source_service import (
    compute_source_structure_hash,
    load_source_tables,
    preview_detail_refresh,
)
from app.services.consol_note_detail_template_service import bind_template_version, create_template
from app.services.consol_note_reaggregate_result import _label
from app.services.consol_note_source_overlap import OVERLAP_ISSUE_CODE
from app.services.consol_note_subtree_reaggregate import reaggregate_subtree
from app.services.consol_note_table_totals import build_note_rows
from app.services.consol_note_unplaced_totals import ISSUE_CODE, unplaced_totals
from app.services.consol_tree_service import build_tree, find_node_by_key
from tests.services.test_consol_note_pull_e2e import (
    A_ROWS,
    _bind_template_from_suggestion,
    _confirm_all_groups,
    _seed_cash_note,
    _seed_workpaper_cash_note,
    _tables_row as _r,
)
from tests.services.test_consol_note_subtree_reaggregate import db, factory, group, user  # noqa: F401  夹具

S = "五-1-1"
Y = 2025
D = Decimal
CASH = [("库存现金", "data"), ("银行存款", "data"), ("合计", "total")]
TAIL = "没有可安放的明细，未计入合计；请补充明细或复核来源"


async def _template(db, user, g, rows):  # noqa: F811
    tmpl = await create_template(db, template_type="soe", section_id=S, created_by=user.id,
                                 rows=[{"canonical_name": n, "row_type": t} for n, t in rows])
    vid = UUID(tmpl["latest_version"]["id"])
    await bind_template_version(db, project_id=g.id, section_id=S, template_version_id=vid, bound_by=user.id)
    return vid, {r["canonical_name"]: r["target_row_id"] for r in tmpl["latest_version"]["rows"]}


async def _rule(db, g, project, node_key, vid, mappings):  # noqa: F811
    """已确认规则（直接落库，与 D-FIX 用例同一写法；重复认领的旧规则确认层会拦）。同一结构的企业共用一条规则。"""
    rows = (await load_source_tables(db, [project.id], S, Y, template_type="soe"))[project.id].rows
    h = compute_source_structure_hash(S, rows)
    rule = (await db.execute(sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.template_version_id == vid, ConsolNoteMappingRule.source_structure_hash == h,
    ))).scalar_one_or_none()
    if rule is None:
        rule = ConsolNoteMappingRule(project_id=g.id, section_id=S, template_version_id=vid, source_structure_hash=h,
                                     mappings=mappings, is_active=True)
        db.add(rule)
        await db.flush()
    db.add(ConsolNoteMappingBinding(project_id=g.id, section_id=S, entity_node_key=node_key,
                                    entity_project_id=project.id, rule_id=rule.id, bound_source_hash=h, status="confirmed"))
    await db.flush()


def _m(label, target=None, action="map"):
    return {"source_label": label, "mapping_action": action, **({"target_row_id": target} if target else {})}


def _cash_maps(t, *labels):
    return [_m(label, t[label]) for label in labels]


async def _apply(db, group, **kw):  # noqa: F811
    return await apply_detail_refresh(db, project_id=group["G"].id, section_id=S, year=Y, **kw)


async def _record(db, group, node_key=None):  # noqa: F811
    q = sa.select(ConsolNoteData).where(ConsolNoteData.project_id == group["G"].id, ConsolNoteData.section_id == S)
    q = q.where(ConsolNoteData.node_key == node_key if node_key else ConsolNoteData.node_key.is_(None))
    return (await db.execute(q.execution_options(populate_existing=True))).scalar_one_or_none()


def _rows(record):
    return {str(r[0]).replace(" ", ""): tuple(r[1:3]) for r in record.data["rows"]}


async def _name(db, group, node_key):  # noqa: F811
    return _label(find_node_by_key(await build_tree(db, group["G"].id), node_key))


def _unplaced(result):
    return [e for e in result["incomplete_entities"] if e.get("code") == ISSUE_CODE]


def _cells(entry):
    return [(c["row_label"], c["column"], c["amount"], c["placed"], c["difference"]) for c in entry["cells"]]


# ── 判定（两条路径共用）────────────────────────────────────────────────────────────


def test_judgement_counts_nested_subtotals_and_minus_rows_by_sign():
    """构成里的小计逐层展开、减项按符号：明细与合计一致的来源不报；只报合计 / 只报小计的来源按未安放的数报。"""
    rows = [["甲", "100.00"], ["乙", "50.00"], ["小计", "150.00"], ["减：坏账准备", "15.00"], ["合计", "135.00"]]
    plans = {2: [(0, 1), (1, 1)], 4: [(2, 1), (3, -1)]}
    found = unplaced_totals(rows, plans, [1], {
        "detail": {(0, 1): D(100), (1, 1): D(50), (2, 1): D(150), (3, 1): D(15), (4, 1): D(135)},
        "total_only": {(4, 1): D(20)},
        "subtotal_only": {(2, 1): D(40), (4, 1): D(40)},
    })
    assert [(f["source"], f["row"], f["difference"], f["placed"]) for f in found] == [
        ("total_only", 4, D(20), D(0)), ("subtotal_only", 2, D(40), D(0)), ("subtotal_only", 4, D(40), D(0))]


def test_judgement_skips_fallback_columns_and_missing_totals():
    """构成这一列全空（走兜底）的列不判；来源在合计格没记数不报；按分比较，差额 0.004 不报。"""
    rows = [["甲", "100.00", ""], ["合计", "100.00", "90.00"]]
    plans = {1: [(0, 1)]}
    contributions = {"a": {(0, 1): D(100), (1, 1): D("100.004"), (1, 2): D(90)}, "b": {(0, 1): D(0)}}
    assert unplaced_totals(rows, plans, [1, 2], contributions) == []


_AMOUNT = st.integers(min_value=-10 ** 8, max_value=10 ** 8).map(lambda n: D(n) / 100)
_SOURCE = st.tuples(st.one_of(st.none(), _AMOUNT), st.one_of(st.none(), _AMOUNT),
                    st.one_of(st.just(D(0)), _AMOUNT), st.booleans())


@settings(max_examples=5, deadline=None)
@given(st.lists(st.lists(_SOURCE, min_size=2, max_size=2), min_size=1, max_size=4))
def test_property_reported_differences_reconcile_written_total(sources):
    """性质：按构成重算的列里，报出的恰是「记了合计且合计 ≠ 明细之和」的来源；各来源都记了合计时，
    来源合计之和 − 写入的合计 = 报出差额之和（真实集团：4,680,187,451.69 − 4,679,228,328.97 = 959,122.72）。
    构成全空的列走兜底，什么都不报。**Validates: Requirements R6.2, R6.3**"""
    amounts: dict[int, dict[int, Decimal]] = {}
    contributions: dict[int, dict[tuple[int, int], Decimal]] = {}
    for s, cols in enumerate(sources):
        for c, (a, b, delta, has_total) in enumerate(cols, 1):
            total = (a or 0) + (b or 0) + delta if has_total else None
            for r, value in ((0, a), (1, b), (2, total)):
                if value is not None:
                    amounts.setdefault(r, {})[c] = amounts.get(r, {}).get(c, D(0)) + value
                    contributions.setdefault(s, {})[(r, c)] = value
    built = build_note_rows([("甲", "data"), ("乙", "data"), ("合计", "total")], amounts, width=3, protected=set(),
                            existing_rows=[])
    found = unplaced_totals(built.rows, built.total_plans, [1, 2], contributions)
    for c in (1, 2):
        detailed = any(cols[c - 1][0] is not None or cols[c - 1][1] is not None for cols in sources)
        got = {f["source"]: f["difference"] for f in found if f["col"] == c}
        if not detailed:
            assert got == {}
            continue
        expected = {s: cols[c - 1][2] for s, cols in enumerate(sources) if cols[c - 1][3] and cols[c - 1][2] != 0}
        assert got == expected
        if all(cols[c - 1][3] for cols in sources):
            recorded = sum((contributions[s][(2, c)] for s in range(len(sources))), D(0))
            assert recorded - D(built.rows[2][c]) == sum(got.values(), D(0))


# ── 明细汇总 ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_total_only_source_is_reported_and_total_unchanged(db, user, group):  # noqa: F811
    """① 宜宾式：A 给明细，B 只报合计 ⇒ 合计仍按明细重算，B 的合计并入未完整企业、带行 / 列 / 差额，章节待更新。"""
    g = group["G"]
    await _seed_cash_note(db, group["A"], [_r("库存现金", 100.0, 80.0), _r("银行存款", 50.0, 40.0),
                                           _r("合计", 150.0, 120.0, total=True)])
    await _seed_cash_note(db, group["B"], [_r("合计", 30.0, 20.0, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["A"], "A:parent", vid, _cash_maps(t, "库存现金", "银行存款", "合计"))
    await _rule(db, g, group["B"], "B:subsidiary", vid, _cash_maps(t, "合计"))
    result = await _apply(db, group)
    record = await _record(db, group)
    assert _rows(record)["合计"] == ("150.00", "120.00"), "合计数不变：按构成重算，不改成来源合计之和"
    [entry] = _unplaced(result)
    assert entry["node_key"] == "B:subsidiary" and entry["label"] == "合计"
    assert _cells(entry) == [("合计", "期末余额", "30.00", "0.00", "30.00"), ("合计", "期初余额", "20.00", "0.00", "20.00")]
    reason = f"企业「{await _name(db, group, 'B:subsidiary')}」的「合计」「期末余额」列 30.00、「期初余额」列 20.00 {TAIL}"
    assert entry["reason"] == reason
    assert {"code": ISSUE_CODE, "reason": reason} in record.data["_source_trace"]["issues"]
    assert record.is_stale is True and record.stale_reason == "mapping_incomplete"


@pytest.mark.asyncio
async def test_source_whose_own_details_disagree_with_its_total_is_reported(db, user, group):  # noqa: F811
    """② 医疗器械式：来源自己的合计 160 ≠ 明细 150 ⇒ 差额 10 报出；期初 120 = 明细，不报。"""
    g = group["G"]
    await _seed_cash_note(db, group["B"], [_r("库存现金", 100.0, 80.0), _r("银行存款", 50.0, 40.0),
                                           _r("合计", 160.0, 120.0, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["B"], "B:subsidiary", vid, _cash_maps(t, "库存现金", "银行存款", "合计"))
    result = await _apply(db, group)
    assert _rows(await _record(db, group))["合计"] == ("150.00", "120.00")
    [entry] = _unplaced(result)
    assert _cells(entry) == [("合计", "期末余额", "160.00", "150.00", "10.00")]
    assert entry["reason"] == (f"企业「{await _name(db, group, 'B:subsidiary')}」的「合计」「期末余额」列 160.00 "
                               "与可安放的明细之和 150.00 相差 10.00，差额未计入合计；请补充明细或复核来源")


@pytest.mark.asyncio
async def test_zero_total_without_details_is_not_reported(db, user, group):  # noqa: F811
    """③ 只报合计、合计为 0（五-5-9 其余 6 家）：差额为 0，不报，章节不待更新。"""
    g = group["G"]
    await _seed_cash_note(db, group["A"], [_r("库存现金", 100.0, 80.0), _r("银行存款", 50.0, 40.0),
                                           _r("合计", 150.0, 120.0, total=True)])
    await _seed_cash_note(db, group["B"], [_r("合计", 0.0, 0.0, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["A"], "A:parent", vid, _cash_maps(t, "库存现金", "银行存款", "合计"))
    await _rule(db, g, group["B"], "B:subsidiary", vid, _cash_maps(t, "合计"))
    result = await _apply(db, group)
    record = await _record(db, group)
    assert result["incomplete_entities"] == [] and record.is_stale is False
    assert _rows(record)["合计"] == ("150.00", "120.00")


@pytest.mark.asyncio
async def test_column_whose_composition_is_empty_is_not_reported(db, user, group):  # noqa: F811
    """④ 坏账准备式：期初只写在合计行（明细期初全空）⇒ 这一列按来源合计兜底（R6.5），不报；期末按明细重算，也一致。"""
    g = group["G"]
    await _seed_cash_note(db, group["A"], [_r("库存现金", 100.0, None), _r("银行存款", 50.0, None),
                                           _r("合计", 150.0, 90.0, total=True)])
    await _seed_cash_note(db, group["B"], [_r("库存现金", 10.0, None), _r("合计", 10.0, 20.0, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["A"], "A:parent", vid, _cash_maps(t, "库存现金", "银行存款", "合计"))
    await _rule(db, g, group["B"], "B:subsidiary", vid, _cash_maps(t, "库存现金", "合计"))
    result = await _apply(db, group)
    record = await _record(db, group)
    assert _rows(record)["合计"] == ("160.00", "110.00")
    assert result["incomplete_entities"] == [] and record.is_stale is False


@pytest.mark.asyncio
async def test_single_entity_leaf_without_details_falls_back(db, user, group):  # noqa: F811
    """⑤ 单企业叶子只有合计（宜宾叶子）：构成全空，照旧用来源合计兜底，不报。"""
    g = group["G"]
    await _seed_cash_note(db, group["B"], [_r("合计", 959122.72, 3479.5, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["B"], "B:subsidiary", vid, _cash_maps(t, "合计"))
    result = await _apply(db, group, node_key="B:subsidiary")
    record = await _record(db, group, "B:subsidiary")
    assert _rows(record)["合计"] == ("959122.72", "3479.50")
    assert result["incomplete_entities"] == [] and record.is_stale is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["flatten", "by_column"])
@pytest.mark.parametrize("a_total, expected", [
    (245700.02, []), (300000.0, [("合计", "期末余额", "300000.00", "245700.02", "54299.98")])])
async def test_floating_rows_count_as_placed_details(db, user, group, mode, a_total, expected):  # noqa: F811
    """⑥ 五-5-9 式：模板只有合计，明细浮动保留插在合计之上；来源合计 = 浮动明细之和不报，不等时报出差额。"""
    g = group["G"]
    await _seed_cash_note(db, group["A"], [_r("万顺中西医结合门诊部", 245700.02, None), _r("合计", a_total, None, total=True)])
    for key in ("A1", "B"):
        await _seed_cash_note(db, group[key], [_r("合计", 0.0, None, total=True)])
    vid, t = await _template(db, user, g, [("合计", "total")])
    await _rule(db, g, group["A"], "A:parent", vid, [_m("万顺中西医结合门诊部", action="float"), _m("合计", t["合计"])])
    for key, node_key in (("A1", "A1:subsidiary"), ("B", "B:subsidiary")):
        await _rule(db, g, group[key], node_key, vid, [_m("合计", t["合计"])])
    option = {"scope": {"kind": "all"}, "floating_mode": mode, **({"merge_column": {"index": 0}} if mode == "by_column" else {})}
    result = await _apply(db, group, agg_options={S: option})
    rows = _rows(await _record(db, group))
    assert rows["合计"][0] == "245700.02" and rows["万顺中西医结合门诊部"][0] == "245700.02"
    assert [_cells(e) for e in _unplaced(result)] == ([expected] if expected else [])


@pytest.mark.asyncio
async def test_overlap_removed_first_then_judged(db, user, group):  # noqa: F811
    """⑧ 旧规则把「小 计」「合计」都并进合计：D-FIX 先剔除重复的合计，再判 ⇒ 小计 150 = 明细 150，不误报。"""
    g = group["G"]
    subtotal = {"label": "小 计", "values": [150.0, 120.0], "is_total": True}  # 真实投影：只带 is_total，按行名判小计
    await _seed_cash_note(db, group["A"], [_r("库存现金", 100.0, 80.0), _r("银行存款", 50.0, 40.0), subtotal,
                                           _r("合计", 150.0, 120.0, total=True)])
    vid, t = await _template(db, user, g, CASH)
    await _rule(db, g, group["A"], "A:parent", vid, [*_cash_maps(t, "库存现金", "银行存款"),
                                                     _m("小 计", t["合计"], "map_merge"), _m("合计", t["合计"], "map_merge")])
    result = await _apply(db, group)
    record = await _record(db, group)
    assert [i["code"] for i in result["overlap_excluded"]] == [OVERLAP_ISSUE_CODE]
    assert _rows(record)["合计"] == ("150.00", "120.00")
    assert result["incomplete_entities"] == [] and record.is_stale is False


# ── 子树汇总 ────────────────────────────────────────────────────────────────────


async def _subtree_world(db, user, group, *, b_rows, a1_wrong_total=False):  # noqa: F811
    """A 本部 A_ROWS；A1 明细与合计一致（或底稿投影、来源合计故意写成 9999）；B 按用例。模板按来源建议，全部按建议确认。"""
    await _seed_cash_note(db, group["A"], A_ROWS)
    if a1_wrong_total:
        await _seed_workpaper_cash_note(db, group["A1"])
    else:
        await _seed_cash_note(db, group["A1"], [_r("库存现金", 100.0, 50.0), _r("银行存款", 2000.0, 1000.0),
                                                _r("合计", 2100.0, 1050.0, total=True)])
    await _seed_cash_note(db, group["B"], b_rows)
    await _bind_template_from_suggestion(db, user, group["G"])
    await _confirm_all_groups(db, user, group["G"], await preview_detail_refresh(
        db, project_id=group["G"].id, section_id=S, year=Y))


@pytest.mark.asyncio
async def test_subtree_root_reports_child_total_without_details(db, user, group):  # noqa: F811
    """⑦ 根节点：A 合并给明细、B 只报合计 ⇒ 根合计不含 B，B 并入 unplaced（下级、行、列、差额），节点未完整、标待更新，
    提示写进重新汇总结果与待更新原因。B 叶子自己构成全空走兜底，不报。"""
    await _subtree_world(db, user, group, b_rows=[_r("合计", 1000.0, 600.0, total=True)])
    result = await reaggregate_subtree(db, group["G"].id, Y, section_ids=[S])
    reason = f"下级「{await _name(db, group, 'B:subsidiary')}」的「合计」「期末余额」列 1,000.00、「期初余额」列 600.00 {TAIL}"
    [root] = result["results"]
    assert (root["node_key"], root["status"], root["incomplete"], root["reason"]) == ("G:consol", "persisted", True, reason)
    assert result["status"] == "partial" and root["unplaced_count"] == 1
    record = await _record(db, group, "G:consol")
    assert _rows(record)["合计"] == ("1002476.73", "801336.73"), "A 合并 1002476.73，B 的 1000 未计入"
    [entry] = record.data["_subtree_provenance"]["unplaced"]
    assert (entry["node_key"], entry["code"], entry["label"], entry["reason"]) == ("B:subsidiary", ISSUE_CODE, "合计", reason)
    assert _cells(entry) == [("合计", "期末余额", "1000.00", "0.00", "1000.00"), ("合计", "期初余额", "600.00", "0.00", "600.00")]
    assert record.is_stale is True and record.stale_reason == "mapping_incomplete"
    assert [i["reason"] for i in record.data["_source_trace"]["issues"]] == [reason]
    leaf = await _record(db, group, "B:subsidiary")
    assert _rows(leaf)["合计"] == ("1000.00", "600.00") and leaf.is_stale is False
    assert (await _record(db, group, "A:consol")).is_stale is False


@pytest.mark.asyncio
async def test_subtree_leaf_total_disagreeing_with_details_blocks_ancestors(db, user, group):  # noqa: F811
    """叶子来源合计与明细不符（A1 9999 vs 2600 / 1050）：叶子按明细重算并报出，A 合并、G 合并按现有逻辑不汇总、标待更新。"""
    await _subtree_world(db, user, group, b_rows=[_r("库存现金", 1000.0, 1000.0), _r("合计", 1000.0, 1000.0, total=True)],
                         a1_wrong_total=True)
    result = await reaggregate_subtree(db, group["G"].id, Y, section_ids=[S])
    leaf = await _record(db, group, "A1:subsidiary")
    assert _rows(leaf)["合计"] == ("2600.00", "1050.00") and leaf.is_stale is True
    hint = (f"企业「{await _name(db, group, 'A1:subsidiary')}」的「合计」「期末余额」列 9,999.00 与可安放的明细之和 2,600.00 "
            "相差 7,399.00，差额未计入合计；「合计」「期初余额」列 9,999.00 与可安放的明细之和 1,050.00 相差 8,949.00，"
            "差额未计入合计；请补充明细或复核来源")
    assert [i["reason"] for i in leaf.data["_source_trace"]["issues"]] == [hint]
    nodes = {n["node_key"]: n for n in result["nodes"]}
    assert nodes["A:consol"]["written"] == 0 and nodes["G:consol"]["written"] == 0
    assert result["results"][0]["incomplete"] is True and result["status"] == "partial"
    assert (await _record(db, group, "A:consol")) is None or (await _record(db, group, "A:consol")).is_stale
