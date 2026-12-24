"""子树汇总真表集成：差额公式只在合计行时，差额并入本级合计、待分配到明细，上级照常汇总。

spec consol-note-d1-refresh-integrity R6.5（design「差额户合计落位」）。世界同 test_consol_note_subtree_reaggregate
（SQLite 全表，生产 ``reaggregate_subtree``）：G 合并 ─ G 差额 / G 母公司 / A 合并 / B；A 合并 ─ A 差额 / A 本部 / A1。
``_setup`` 把五-1-1 的差额公式放在「银行存款」行（第 1 行）；本文件把它移到「合计」行（第 4 行），A 合并的抵销分录
贷银行存款 100、另给 G 合并加一笔贷 50，于是 A、G 两个差额节点都只在合计有数。
"""
from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_push_models import ConsolNoteFormula
from app.services.consol_note_elim_totals import HINT_KEY, ISSUE_CODE, MARKER_KEY
from app.services.consol_note_reaggregate_result import _label
from app.services.consol_note_subtree_reaggregate import reaggregate_subtree
from app.services.consol_tree_service import build_tree, find_node_by_key
from tests.services.test_consol_note_subtree_reaggregate import (  # noqa: F401  夹具
    D,
    _YEAR,
    _SECTION,
    _entry,
    _rec,
    _rows,
    _setup,
    db,
    factory,  # noqa: F401
    group,
    user,
)
from tests.services.test_consol_note_pull_e2e import (
    _confirm_all_groups,
    _seed_cash_note,
    _tables_row,
)

TAIL = "请在差额户表把差额补录到明细行后重新汇总"
TOTAL_ROW = 4  # 五-1-1：库存现金 / 银行存款 / 其他货币资金 / 数字货币 / 合计 / 其中


async def _total_only_formulas(db, user, group, *, g_entry: bool = True, b_total_only: bool = False) -> None:  # noqa: F811
    """``_setup`` 之后把差额公式移到合计行；G 差额节点另加一笔已审批抵销（贷银行存款 50）。

    ``b_total_only``：B 不预先播种，改为只有合计行的来源，再按它补确认映射（测普通下级未放置与差额并入同表共存）。
    """
    await _setup(db, user, group, with_b=not b_total_only)
    formulas = (await db.execute(sa.select(ConsolNoteFormula).where(
        ConsolNoteFormula.section_id == _SECTION))).scalars().all()
    assert [(f.row_index, f.col_index) for f in formulas] == [(1, 1)]
    for formula in formulas:
        formula.row_index = TOTAL_ROW
    if g_entry:
        db.add(_entry(group["G"], "IA-G-1", "50"))
    await db.flush()
    if b_total_only:
        await _seed_cash_note(db, group["B"], [_tables_row("合计", 1000.0, 600.0, total=True)])
        from app.services.consol_note_detail_source_service import preview_detail_refresh
        preview = await preview_detail_refresh(db, project_id=group["G"].id, section_id=_SECTION, year=_YEAR)
        groups = [g for g in preview["groups"]
                  if any(e["node_key"] == "B:subsidiary" for e in g["entities"])]
        assert len(groups) == 1
        await _confirm_all_groups(db, user, group["G"], {**preview, "groups": groups})


async def _label_of(db, group, node_key: str) -> str:  # noqa: F811
    return _label(find_node_by_key(await build_tree(db, group["G"].id), node_key))


@pytest.mark.asyncio
async def test_total_only_eliminations_are_placed_and_do_not_block_ancestors(db, user, group):  # noqa: F811
    """A 差额 −100、G 差额 −50 都只在合计有数：A 合并合计 1,002,876.73、G 合并合计 1,003,826.73，节点都完整，
    上级合计里带着已并入差额；旁注与提示按层记录，回报先列所选根节点。"""
    await _total_only_formulas(db, user, group)
    result = await reaggregate_subtree(db, group["G"].id, _YEAR, node_key="G:consol", section_ids=[_SECTION])

    assert result["status"] == "persisted" and result["failures"] == []
    assert [r["incomplete"] for r in result["results"]] == [False]
    a_consol, root = _rows(await _rec(db, group, "A:consol")), _rows(await _rec(db, group, "G:consol"))
    assert a_consol["合计"] == (D("1002876.73"), D("801336.73"))
    assert root["合计"] == (D("1003826.73"), D("802336.73"))

    a_elim = await _label_of(db, group, "A:consol_elim")
    g_elim = await _label_of(db, group, "G:consol_elim")
    a_record = await _rec(db, group, "A:consol")
    assert a_record.data[MARKER_KEY] == [
        {"skeleton_row": TOTAL_ROW, "label": "合计", "col": 1, "amount": "-100.00", "sources": [a_elim]}]
    assert a_record.data[HINT_KEY] == (
        f"差额待分配到明细：「合计」「期末余额」列已计入差额户「{a_elim}」的差额 -100.00（没有对应明细）；{TAIL}")
    assert a_record.is_stale is False
    assert [i["code"] for i in a_record.data["_source_trace"]["issues"]] == [ISSUE_CODE]
    # 差额户的合计整格就是差额：穿透可追到分录
    cell = next(c for c in a_record.data["_source_trace"]["cells"] if (c["row"], c["col"]) == (TOTAL_ROW, 1))
    assert cell["elim_unallocated"] == "-100.00"
    assert [(c["node_key"], c["value"]) for c in cell["children"]] == [("A:consol_elim", "-100.00")]

    root_record = await _rec(db, group, "G:consol")
    [mark] = root_record.data[MARKER_KEY]
    assert (mark["skeleton_row"], mark["label"], mark["col"], mark["amount"]) == (TOTAL_ROW, "合计", 1, "-150.00")
    assert set(mark["sources"]) == {a_elim, g_elim}   # 下级汇总户已并入的 −100 + 本级差额 −50
    assert all(name in root_record.data[HINT_KEY] for name in (a_elim, g_elim))
    assert root_record.data["_subtree_provenance"]["unplaced"] == []

    reported = [(s["section_id"], s["node_key"], s["cells"][0]["amount"]) for s in result["elim_unallocated"]]
    assert reported == [(_SECTION, "G:consol", "-150.00"), (_SECTION, "A:consol", "-100.00")]
    # 差额户自己的记录只有合计，来源是公式，照常写
    assert _rows(await _rec(db, group, "G:consol_elim"))["合计"][0] == D("-50.00")


@pytest.mark.asyncio
async def test_protected_root_total_keeps_value_but_is_no_longer_incomplete(db, user, group):  # noqa: F811
    """根节点合计是手工格：值不改，计算值含差额；节点照常完整、上级可继续用这个已保存值。"""
    await _total_only_formulas(db, user, group, g_entry=False)
    db.add(ConsolNoteData(project_id=group["G"].id, year=_YEAR, section_id=_SECTION, node_key="G:consol",
                          data={"rows": [["库存现金", "1.00", ""], ["银行存款", "2.00", ""],
                                         ["其他货币资金", "", ""], ["数字货币", "", ""],
                                         ["合计", "999.00", ""],
                                         ["其中：存放在境外的款项总额", "", ""]],
                                "manual_cells": [{"row": TOTAL_ROW, "col": 1}]}))
    await db.flush()

    result = await reaggregate_subtree(db, group["G"].id, _YEAR, node_key="G:consol", section_ids=[_SECTION])

    root_record = await _rec(db, group, "G:consol")
    assert _rows(root_record)["合计"] == (D("999.00"), D("802336.73"))
    assert [i["code"] for i in root_record.data["_source_trace"]["issues"]] == [ISSUE_CODE]
    assert "是手工 / 锁定格，值未改，计算值已含" in root_record.data[HINT_KEY]
    assert root_record.is_stale is False
    assert result["status"] == "persisted" and result["results"][0]["incomplete"] is False
    cell = next(c for c in root_record.data["_source_trace"]["cells"] if (c["row"], c["col"]) == (TOTAL_ROW, 1))
    assert cell["manual_difference"] == "-1002877.73"


@pytest.mark.asyncio
async def test_elimination_issue_is_kept_when_another_child_is_unplaced(db, user, group):  # noqa: F811
    """同表一个普通下级只报合计（照旧未放置、节点待更新）、一个下级汇总户带差额旁注：
    ``mark_incomplete`` 只换未完成原因，不能冲掉本节点已写入的差额待分配提示。"""
    await _total_only_formulas(db, user, group, g_entry=False, b_total_only=True)

    result = await reaggregate_subtree(db, group["G"].id, _YEAR, node_key="G:consol", section_ids=[_SECTION])

    root_record = await _rec(db, group, "G:consol")
    assert root_record.is_stale is True
    codes = [i["code"] for i in root_record.data["_source_trace"]["issues"]]
    assert codes == ["source_incomplete", ISSUE_CODE]
    assert "是手工 / 锁定格" not in root_record.data[HINT_KEY]
    assert root_record.data["_subtree_provenance"]["unplaced"][0]["node_key"] == "B:subsidiary"
    assert result["results"][0]["incomplete"] is True and result["status"] == "partial"
