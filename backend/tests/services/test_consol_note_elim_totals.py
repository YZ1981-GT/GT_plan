"""合并附注子树汇总：差额户只在合计 / 小计有数时并入本级合计、标「待分配到明细」（spec consol-note-d1-refresh-integrity R6.5）。

单元用例按 ``_aggregate`` 的同一组生产函数（行身份、``build_scoped_rows``、``remap_protected``、``child_unplaced``）组装
本级行，再调 ``place_elim_totals``，覆盖固定行、浮动行、混合表、部分安放、嵌套小计、构成全空兜底、保护格、比例与
多层旁注。真表集成用例在 test_consol_note_subtree_reaggregate 的 SQLite 世界里把差额公式放到「合计」行，跑生产重新汇总。
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.consol_group_tree import KIND_ELIM
from app.services.consol_note_confirmed_agg import split_floating_region
from app.services.consol_note_detail_apply_service import remap_protected
from app.services.consol_note_elim_totals import HINT_KEY, ISSUE_CODE, MARKER_KEY, elim_unallocated, place_elim_totals
from app.services.consol_note_mixed_rows import build_scoped_rows
from app.services.consol_note_protection import parse_locked_cells, parse_manual_cells, protected_cells
from app.services.consol_note_reaggregate_rows import accumulate_child_rows, merge_child_region
from app.services.consol_note_row_identity import note_row_key
from app.services.consol_note_scope_elimination import forget_section
from app.services.consol_note_table_totals import _amount_cols
from app.services.consol_note_trace_snapshot import child_links, direct_region, snapshot
from app.services.consol_note_unplaced_totals import ISSUE_CODE as UNPLACED, child_unplaced
from app.services.note_formula_ratios import ratio_plans

D = Decimal
TABLE = {"headers": ["项目", "期末余额", "期初余额"]}
CASH = [("库存现金", "data"), ("银行存款", "data"), ("合计", "total")]
TAIL = "请在差额户表把差额补录到明细行后重新汇总"


def _node(key: str, kind: str = "company", children=()) -> SimpleNamespace:
    return SimpleNamespace(node_key=key, kind=kind, display_name=key, company_name=key, children=list(children),
                           project_id=None)


def _rec(rows, *, source="detail_mapping", **extra) -> SimpleNamespace:
    return SimpleNamespace(data={"rows": rows, "_last_write_source": source, **extra}, locked_cells=None,
                           cell_state=None)


def aggregate(skeleton, kids, *, table=TABLE, parent_data=None, sid="T-1", key="P"):
    """``_aggregate`` 并入前的同一组生产函数 + ``place_elim_totals``。"""
    index, seen = {}, Counter()
    for i, (name, _rt) in enumerate(skeleton):
        k = note_row_key(name)
        index[(k, seen[k])] = i
        seen[k] += 1
    node = _node(key, "aggregate", [child for child, _r in kids])
    records = {child.node_key: record for child, record in kids}
    width = len(table["headers"])
    amount_cols = set(_amount_cols(table, width))
    amounts, floating, provenance = {}, [], []
    for child, record in kids:
        rows = record.data["rows"]
        if child.kind != KIND_ELIM:
            rows, region = split_floating_region(record.data)
            floating.extend(direct_region(region, record, child))
        accumulate_child_rows(rows, index, skeleton, amounts, [], child, amount_cols)
        provenance.append({"node_key": child.node_key, "kind": child.kind, "included": True})
    record = SimpleNamespace(data=dict(parent_data or {}), locked_cells=None, cell_state=None)
    data = dict(record.data)
    manual, locked = parse_manual_cells(data), parse_locked_cells(record)
    floating = merge_child_region(floating, {}, table, width)
    built, start = build_scoped_rows(skeleton, amounts, floating, width=width, protected=protected_cells(record, data),
                                     data=data, placeholders=[], table=table)
    remap_protected(data, record, manual, locked, built.old_to_new)
    unplaced = child_unplaced(node, records, provenance, skeleton, index, amount_cols, built, floating, start, table)
    run = SimpleNamespace(section_ids=[sid], node=node)
    placement = place_elim_totals(run, sid, node, records, unplaced, built, record, data, skeleton, floating, start, table)
    data.update(rows=built.rows, _last_write_source="subtree_aggregate")
    if floating:
        data.update(_agg_provenance=floating, _agg_floating_start=start)
    trace = snapshot(built.rows, kept=built.kept, contributions=child_links(list(kids), built.rows, floating, start),
                     plans=built.total_plans)
    placement.annotate(trace)
    return SimpleNamespace(placement=placement, built=built, rows=built.rows, unplaced=unplaced, data=data, run=run,
                           node=node, trace=trace, record=SimpleNamespace(data=data, locked_cells=None, cell_state=None))


def _cell(trace, row, col):
    return next(c for c in trace["cells"] if (c["row"], c["col"]) == (row, col))


A = _node("A")
E = _node("E", KIND_ELIM)
A_CASH = [["库存现金", "100.00", "80.00"], ["银行存款", "50.00", "40.00"], ["合计", "150.00", "120.00"]]


# ── 固定行表 ────────────────────────────────────────────────────────────────


def test_fixed_table_elimination_only_on_total_is_added_to_total():
    """差额户只在合计有数：合计 = 明细 150 + 差额 −30；不再未放置；旁注 / 提示 / 登记 / 穿透都按这一格。"""
    out = aggregate(CASH, [(A, _rec(A_CASH)), (E, _rec([["合计", "-30.00", ""]], source="formula"))])
    assert out.rows[2] == ["合计", "120.00", "120.00"] and out.unplaced == []
    assert out.data[MARKER_KEY] == [{"skeleton_row": 2, "label": "合计", "col": 1, "amount": "-30.00", "sources": ["E"]}]
    hint = f"差额待分配到明细：「合计」「期末余额」列已计入差额户「E」的差额 -30.00（没有对应明细）；{TAIL}"
    assert out.data[HINT_KEY] == hint
    assert out.placement.issues == [{"code": ISSUE_CODE, "reason": hint, "node_key": "P"}]
    assert out.run.elim_placements[("T-1", "P")]["cells"] == [
        {"row": 2, "col": 1, "row_label": "合计", "column": "期末余额", "amount": "-30.00", "sources": ["E"],
         "protected": False}]
    cell = _cell(out.trace, 2, 1)
    assert cell["elim_unallocated"] == "-30.00" and "待分配到明细" in cell["reason"]
    assert [(c["node_key"], c["row"], c["value"]) for c in cell["children"]] == [("E", 0, "-30.00")]
    assert [t["row"] for t in cell["terms"]] == [0, 1], "合计格仍列构成明细"


def test_partially_placed_elimination_adds_only_the_unplaced_part():
    """差额户明细有一部分（银行存款 −10）、合计 −30：只把没安放的 −20 并入；整格不是差额户合计，不挂来源。"""
    out = aggregate(CASH, [(A, _rec(A_CASH)),
                           (E, _rec([["银行存款", "-10.00", ""], ["合计", "-30.00", ""]], source="formula"))])
    assert out.rows[1][1] == "40.00" and out.rows[2][1] == "120.00"
    assert out.data[MARKER_KEY][0]["amount"] == "-20.00"
    assert "children" not in _cell(out.trace, 2, 1)


def test_fully_allocated_elimination_needs_no_placement_and_clears_old_marker():
    """差额户明细与合计一致（审计员已把差额补录到明细）：不并入；上一次的旁注与提示清掉。"""
    stale = {"rows": [], MARKER_KEY: [{"skeleton_row": 2}], HINT_KEY: "旧提示"}
    out = aggregate(CASH, [(A, _rec(A_CASH)),
                           (E, _rec([["银行存款", "-30.00", ""], ["合计", "-30.00", ""]], source="formula"))],
                    parent_data=stale)
    assert out.rows[2][1] == "120.00" and out.unplaced == []
    assert MARKER_KEY not in out.data and HINT_KEY not in out.data
    assert out.placement.issues == [] and not getattr(out.run, "elim_placements", {})


def test_fallback_column_with_empty_composition_is_not_counted_twice():
    """期初列构成全空（各下级只报合计）：合计本来就取各下级合计之和、含差额户 −5（R6.5 兜底），不判、不再加。"""
    a_rows = [["库存现金", "100.00", ""], ["银行存款", "50.00", ""], ["合计", "150.00", "120.00"]]
    out = aggregate(CASH, [(A, _rec(a_rows)), (E, _rec([["合计", "-30.00", "-5.00"]], source="formula"))])
    assert out.rows[2] == ["合计", "120.00", "115.00"]
    assert [(m["col"], m["amount"]) for m in out.data[MARKER_KEY]] == [(1, "-30.00")]


def test_non_elimination_child_total_without_details_stays_unplaced():
    """普通下级只报合计（不是差额户、没有旁注）：照旧未放置，合计不加。"""
    b_node = _node("B")
    out = aggregate(CASH, [(A, _rec(A_CASH)), (b_node, _rec([["合计", "1000.00", ""]]))])
    assert out.rows[2][1] == "150.00" and [e["node_key"] for e in out.unplaced] == ["B"]
    assert MARKER_KEY not in out.data


# ── 嵌套小计 / 保护格 / 比例 ─────────────────────────────────────────────────


NESTED = [("甲", "data"), ("乙", "data"), ("小计", "subtotal"), ("丙", "data"), ("合计", "total")]
A_NESTED = [["甲", "100.00", ""], ["乙", "50.00", ""], ["小计", "150.00", ""], ["丙", "10.00", ""], ["合计", "160.00", ""]]


def test_elimination_on_subtotal_only_is_carried_to_outer_total():
    """差额户只在小计有数：小计并入 −20，外层合计按构成带上 −20；提示只列小计，合计格说明来自下方小计。"""
    out = aggregate(NESTED, [(A, _rec(A_NESTED)), (E, _rec([["小计", "-20.00", ""]], source="formula"))])
    assert (out.rows[2][1], out.rows[4][1]) == ("130.00", "140.00")
    assert [(m["label"], m["amount"]) for m in out.data[MARKER_KEY]] == [("小计", "-20.00"), ("合计", "-20.00")]
    assert "「小计」「期末余额」列已计入" in out.data[HINT_KEY] and "「合计」" not in out.data[HINT_KEY]
    assert "含下方小计中差额户「E」待分配到明细的差额 -20.00" in _cell(out.trace, 4, 1)["reason"]


def test_elimination_on_subtotal_and_total_is_not_counted_twice():
    """差额户小计 −20、合计 −25：两格都直接并入；合计 = 新小计 130 + 丙 10 − 5 = 135，不再按小计变动另加。"""
    out = aggregate(NESTED, [(A, _rec(A_NESTED)),
                             (E, _rec([["小计", "-20.00", ""], ["合计", "-25.00", ""]], source="formula"))])
    assert (out.rows[2][1], out.rows[4][1]) == ("130.00", "135.00")
    assert [(m["label"], m["amount"]) for m in out.data[MARKER_KEY]] == [("小计", "-20.00"), ("合计", "-25.00")]


def test_protected_total_keeps_value_and_computed_value_includes_elimination():
    """合计是手工格：值 999 不改，保留项的计算值 150 → 120，提示说明手工 / 锁定格；旁注照记 −30（上级按同金额才认）。"""
    parent = {"rows": [["库存现金", "100.00", ""], ["银行存款", "50.00", ""], ["合计", "999.00", ""]],
              "manual_cells": [{"row": 2, "col": 1}], "headers": TABLE["headers"]}
    out = aggregate(CASH, [(A, _rec(A_CASH)), (E, _rec([["合计", "-30.00", ""]], source="formula"))], parent_data=parent)
    assert out.rows[2][1] == "999.00"
    assert [(k["row"], k["col"], k["kept_value"], k["computed_value"]) for k in out.built.kept] == [(2, 1, "999.00", "120.00")]
    assert "「合计」「期末余额」列是手工 / 锁定格，值未改，计算值已含差额户「E」的差额 -30.00" in out.data[HINT_KEY]
    assert out.data[MARKER_KEY][0]["amount"] == "-30.00"
    assert _cell(out.trace, 2, 1)["manual_difference"] == "879.00"


def test_share_ratios_are_rederived_against_the_new_total():
    """比例列按含差额的合计重算（分母是合计行），手工格之外都跟着变。"""
    table = {"headers": ["账龄", "期末数/金额", "期末数/比例（%）"],
             "multi_header": [["账龄", "期末数", ""], ["", "金额", "比例（%）"]],
             "_column_groups": [{"group": "期末数", "start": 1, "span": 2}],
             "columns": [{"key": "账龄", "is_label": True, "flat": True}, {"key": "期末数/金额"},
                         {"key": "期末数/比例（%）"}]}
    skeleton = [("1年以内", "data"), ("1至2年", "data"), ("合计", "total")]
    plans, _notes = ratio_plans(table, [{"label": n, "row_type": t} for n, t in skeleton])
    assert plans, "表头应认出占比列"
    a_rows = [["1年以内", "80.00", ""], ["1至2年", "20.00", ""], ["合计", "100.00", ""]]
    out = aggregate(skeleton, [(A, _rec(a_rows)), (E, _rec([["合计", "-20.00", ""]], source="formula"))], table=table)
    assert [r[1:] for r in out.rows] == [["80.00", "100.00"], ["20.00", "25.00"], ["80.00", "100.00"]]


# ── 浮动行 / 混合表 / 多层旁注 ──────────────────────────────────────────────


MIXED = [("固定甲", "data"), ("合计", "total")]


def _floating_leaf(node, fixed, name, amount):
    rows = [["固定甲", fixed, ""], [name, amount, ""], ["合计", f"{D(fixed) + D(amount):.2f}", ""]]
    region = [{"cells": [name, amount, ""], "_agg_provenance": {
        "entity": node.node_key, "_source_row_id": f"{node.node_key}-r1", "_source_table_key": "t#0",
        "source_label": name, "amounts": {"1": amount}}}]
    return _rec(rows, _agg_provenance=region, _agg_floating_start=1)


def test_mixed_table_adds_elimination_to_total_below_the_floating_region():
    """固定行 + 浮动明细（插在合计之上）：合计 = 10 + 200 − 50；旁注按骨架行号 1 记（写入行号是 2）。"""
    out = aggregate(MIXED, [(A, _floating_leaf(A, "10.00", "万顺门诊部", "200.00")),
                            (E, _rec([["合计", "-50.00", ""]], source="formula"))])
    assert [r[:2] for r in out.rows] == [["固定甲", "10.00"], ["万顺门诊部", "200.00"], ["合计", "160.00"]]
    assert out.data[MARKER_KEY] == [{"skeleton_row": 1, "label": "合计", "col": 1, "amount": "-50.00", "sources": ["E"]}]


def test_floating_only_table_adds_elimination_to_total():
    """模板只有合计（五-5-9 式），明细全是浮动行：差额照样并入合计。"""
    rows = [["万顺门诊部", "245700.02", ""], ["合计", "245700.02", ""]]
    region = [{"cells": ["万顺门诊部", "245700.02", ""], "_agg_provenance": {
        "entity": "A", "_source_row_id": "A-r1", "_source_table_key": "t#0", "source_label": "万顺门诊部",
        "amounts": {"1": "245700.02"}}}]
    out = aggregate([("合计", "total")], [(A, _rec(rows, _agg_provenance=region, _agg_floating_start=0)),
                                         (E, _rec([["合计", "-700.02", ""]], source="formula"))])
    assert out.rows[-1][:2] == ["合计", "245000.00"] and out.unplaced == []


def test_parent_recognizes_child_marker_across_different_floating_sizes():
    """上级：下级汇总户 C 的合计里已并入 −50（旁注），本级浮动区行数不同（多一家 B 的浮动行）也按骨架行号对上，
    与本级差额户 −7 同格相加；来源列全部差额户。"""
    lower = aggregate(MIXED, [(A, _floating_leaf(A, "10.00", "万顺门诊部", "200.00")),
                              (E, _rec([["合计", "-50.00", ""]], source="formula"))], key="C")
    c_node, b_node, top_elim = _node("C", "aggregate"), _node("B"), _node("G-E", KIND_ELIM)
    out = aggregate(MIXED, [(c_node, lower.record), (b_node, _floating_leaf(b_node, "1.00", "和平药房", "2.00")),
                            (top_elim, _rec([["合计", "-7.00", ""]], source="formula"))], key="G")
    assert out.rows[-1][:2] == ["合计", f"{D('10') + D('200') + D('1') + D('2') - D('50') - D('7'):.2f}"]
    assert out.unplaced == []
    assert out.data[MARKER_KEY] == [{"skeleton_row": 1, "label": "合计", "col": 1, "amount": "-57.00",
                                     "sources": ["C" if False else "E", "G-E"]}]


def test_child_marker_with_different_amount_or_other_writer_is_not_trusted():
    """旁注金额与实际差额对不上（下级合计被改过）、或下级最后写入方不是子树汇总：照旧未放置，原因按剩下的格重写。"""
    lower = aggregate(CASH, [(A, _rec(A_CASH)), (E, _rec([["合计", "-30.00", ""]], source="formula"))], key="C")
    c_node = _node("C", "aggregate")
    tampered = SimpleNamespace(data={**lower.data, MARKER_KEY: [{**lower.data[MARKER_KEY][0], "amount": "-40.00"}]},
                               locked_cells=None, cell_state=None)
    other = SimpleNamespace(data={**lower.data, "_last_write_source": "detail_mapping"}, locked_cells=None, cell_state=None)
    for record in (tampered, other):
        out = aggregate(CASH, [(c_node, record)], key="G")
        [entry] = out.unplaced
        assert entry["code"] == UNPLACED and entry["node_key"] == "C" and out.rows[2][1] == "150.00"
        assert entry["reason"].startswith("下级「C」的「合计」「期末余额」列 120.00 与可安放的明细之和 150.00 相差 -30.00")


def test_child_marker_with_row_name_mismatch_is_not_trusted():
    """旁注记的骨架行号对、行名却对不上本级骨架（行身份被改过）：不认，照旧未放置。"""
    lower = aggregate(CASH, [(A, _rec(A_CASH)), (E, _rec([["合计", "-30.00", ""]], source="formula"))], key="C")
    c_node = _node("C", "aggregate")
    wrong = {**lower.data[MARKER_KEY][0], "label": "银行存款"}
    record = SimpleNamespace(data={**lower.data, MARKER_KEY: [wrong]}, locked_cells=None, cell_state=None)
    out = aggregate(CASH, [(c_node, record)], key="G")
    assert [e["node_key"] for e in out.unplaced] == ["C"] and out.rows[2][1] == "150.00"


def test_offsetting_elimination_differences_leave_the_total_unchanged():
    """两个差额户同格的差额相抵：不改合计、不写旁注与提示；差额已经互相对上，两个差额户各自留痕。"""
    e2 = _node("E2", KIND_ELIM)
    out = aggregate(CASH, [(A, _rec(A_CASH)),
                           (E, _rec([["合计", "-30.00", ""]], source="formula")),
                           (e2, _rec([["合计", "30.00", ""]], source="formula"))])
    assert out.rows[2] == ["合计", "150.00", "120.00"] and out.unplaced == []
    assert MARKER_KEY not in out.data and HINT_KEY not in out.data and out.placement.issues == []


# ── 登记与回报 ───────────────────────────────────────────────────────────────


def test_registry_is_cleared_by_forget_section_and_reported_selected_first():
    run = SimpleNamespace(section_ids=["五-9-1", "五-42-1"], node=_node("G"), elim_placements={
        ("五-42-1", "A"): {"section_id": "五-42-1", "node_key": "A"},
        ("五-9-1", "A"): {"section_id": "五-9-1", "node_key": "A"},
        ("五-42-1", "G"): {"section_id": "五-42-1", "node_key": "G"},
    })
    assert [(s["section_id"], s["node_key"]) for s in elim_unallocated(run)] == [
        ("五-42-1", "G"), ("五-9-1", "A"), ("五-42-1", "A")]
    forget_section(run, "五-42-1")
    assert list(run.elim_placements) == [("五-9-1", "A")]
