"""未归属分录逐笔单列（spec consol-note-d1-refresh-integrity 任务 6 / R3.2）。

正式调整及抵销只计已审批且可唯一归属的分录；归属不到差额节点的分录在分录汇总表逐笔列出
（分录号、所在合并项目、类型、状态、明细行借贷、原因），借贷只是录入额，不进任何合计与合并数。

- 纯函数：建议书示例（母 100、子 50、孙 30，子集团差额 −5、集团调整 +2、抵销 −7）里 G03 指向不存在的节点 ⇒
  在清单里且子集团 75 / 根节点 170 不变；
- 真 SQLite + 真 service：分录汇总表 ``orphans`` 带明细行借贷，``totals`` 不含孤儿。
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.models.consolidation_models import EliminationEntryType as T
from app.services.consol_calc_basis import OrphanEntry, TbRow, build_calc_basis, trial_amounts
from app.services.consol_entry_summary_service import orphan_rows
from app.services.consol_group_tree import derive_group_tree
from tests.test_consol_calc_basis import Y as PURE_Y, entry, rec
from tests.test_consol_push import (  # noqa: F401  夹具（factory / db / group）随导入注册
    Y,
    _entry,
    db,
    factory,
    group,
)

D = Decimal


def _nested_world():
    g = rec("G", "集团", "consolidated")
    p = rec("P", "子集团", "consolidated", parent="G", relation="subsidiary")
    leaves = [rec("G", "集团"), rec("P", "子集团", parent="G", relation="subsidiary"),
              rec("A", "子公司", parent="P", relation="subsidiary")]
    tb = [TbRow(leaf.id, "1001", "货币资金", None, D(amount))
          for leaf, amount in zip(leaves, [100, 50, 30], strict=True)]
    approved = [
        entry(p.id, "P01", [("1001", "0", "5")]),
        entry(g.id, "G01", [("1001", "2", "0")], entry_type="other"),
        entry(g.id, "G02", [("1001", "0", "7")]),
        entry(g.id, "G03", [("1001", "99", "0")], branch="无此节点"),
    ]
    return g, p, [g, p, *leaves], tb, approved


def test_g03_listed_with_lines_and_75_170_unchanged():
    g, p, records, tb, approved = _nested_world()
    sub_tree = derive_group_tree(records, p, PURE_Y).root
    sub_basis = build_calc_basis(sub_tree, PURE_Y, tb, [e for e in approved if e.project_id == p.id])
    assert trial_amounts(sub_basis)["1001"].consol_amount == D(75)
    assert orphan_rows(sub_basis.orphans, approved, sub_basis, {}) == []

    tree = derive_group_tree(records, g, PURE_Y).root
    basis = build_calc_basis(tree, PURE_Y, tb, approved)
    assert trial_amounts(basis)["1001"].consol_amount == D(170), "G03 的借方 99 不得计入"
    rows = orphan_rows(basis.orphans, approved, basis, {})
    assert [r["entry_no"] for r in rows] == ["G03"]
    g03 = rows[0]
    assert g03["project_id"] == str(g.id) and g03["project_name"] == "集团"
    assert g03["branch_entity_code"] == "无此节点"
    assert g03["lines"] == [{"account_code": "1001", "account_name": "货币资金", "debit": "99.00", "credit": "0.00"}]
    assert (g03["debit"], g03["credit"]) == ("99.00", "0.00")
    assert "没有母分差额节点" in g03["reason"]
    assert g03["review_status"] is None and g03["review_status_label"] is None


def test_unparsable_orphan_has_no_lines_but_keeps_reason():
    g, _p, records, tb, approved = _nested_world()
    basis = build_calc_basis(derive_group_tree(records, g, PURE_Y).root, PURE_Y, tb, approved[:3])
    bad = OrphanEntry(uuid.uuid4(), "BAD-1", g.id, None, "明细行无法识别：借方不是数字")
    rows = orphan_rows([bad], [], basis, {bad.entry_id: "approved"})
    assert rows[0]["lines"] == [] and (rows[0]["debit"], rows[0]["credit"]) == ("0.00", "0.00")
    assert rows[0]["entry_type"] is None and rows[0]["review_status_label"] == "已审批"
    assert rows[0]["reason"].startswith("明细行无法识别")


@pytest.mark.asyncio
async def test_entry_summary_lists_orphan_lines_outside_totals(db, group):  # noqa: F811  夹具
    from app.services.consol_entry_summary_service import entry_summary

    ar_ap = [("2202", "应付账款", "50", "0"), ("1122", "应收账款", "0", "50")]
    db.add(_entry(group["G"], "OR-1", T.internal_ar_ap, ar_ap, branch="B"))  # B 没有分公司 ⇒ 无母分差额节点
    db.add(_entry(group["G"], "OK-1", T.internal_ar_ap, ar_ap))
    await db.commit()
    res = await entry_summary(db, group["G"].id, Y)
    assert [o["entry_no"] for o in res["orphans"]] == ["OR-1"]
    orphan = res["orphans"][0]
    assert orphan["project_name"] == "某集团" and orphan["entry_type_label"] == "内部往来抵销"
    assert orphan["review_status_label"] == "已审批" and "没有母分差额节点" in orphan["reason"]
    assert [(ln["account_code"], ln["debit"], ln["credit"]) for ln in orphan["lines"]] == \
        [("2202", "50.00", "0.00"), ("1122", "0.00", "50.00")]
    assert (orphan["debit"], orphan["credit"]) == ("50.00", "50.00")
    assert res["totals"]["entry_count"] == 1 and D(res["totals"]["debit"]) == D("50"), "孤儿不进合计"
