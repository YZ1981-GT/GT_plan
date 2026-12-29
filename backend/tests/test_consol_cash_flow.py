"""spec consol-five-feature-closure R3：内部现金流抵销进入合并试算 / 报表，不进科目口径。"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.services.consol_calc_basis import (
    MEASURE_CONSOLIDATED,
    MEASURE_ELIM_TRADE,
    MEASURE_INDIVIDUAL,
    EntryLine,
    EntryRecord,
    TbRow,
    build_calc_basis,
    data_leaves,
    node_measures,
    node_values,
)
from app.services.consol_cash_flow import cash_flow_directions, cash_flow_items
from app.services.consol_group_tree import ProjectRecord, derive_group_tree
from app.services.consol_report_values import ReportRow, node_report, report_values
from app.services.consol_report_view_service import account_balance, entry_drill_rows
from app.services.consol_worksheet_group_builder import build_groups_from_worksheet

Y = 2025
D = Decimal
CF = "cash_flow_statement"
ROWS = [
    ReportRow(CF, "CFS-001", "一、经营活动产生的现金流量：", 1),
    ReportRow(CF, "CFS-002", "销售商品、提供劳务收到的现金", 2),
    ReportRow(CF, "CFS-004", "收到其他与经营活动有关的现金", 3),
    ReportRow(CF, "CFS-005", "经营活动现金流入小计", 4, "ROW('CFS-002') + ROW('CFS-004')", is_total_row=True),
    ReportRow(CF, "CFS-006", "购买商品、接受劳务支付的现金", 5),
    ReportRow(CF, "CFS-010", "经营活动现金流出小计", 6, "ROW('CFS-006')", is_total_row=True),
    ReportRow(CF, "CFS-011", "经营活动产生的现金流量净额", 7, "ROW('CFS-005') - ROW('CFS-010')"),
    ReportRow(CF, "CFS-052", "加：期初现金及现金等价物余额", 8),
    ReportRow("balance_sheet", "BS-002", "货币资金", 1, "TB('1001','期末余额')"),
]


def _uid(tag: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"consol-cf/{tag}")


def _rec(code, name, scope="standalone", parent=None):
    return ProjectRecord(
        id=_uid(f"{code}/{scope}"), company_code=code, client_name=name, report_scope=scope,
        audit_year=Y, parent_company_code=parent, relation_to_parent="subsidiary" if parent else None,
    )


G_ID = _uid("G/consolidated")


def _world():
    g = _rec("G", "集团", "consolidated")
    records = [g, _rec("G", "集团"), _rec("A", "甲", parent="G"), _rec("B", "乙", parent="G")]
    tree = derive_group_tree(records, g, Y).root
    return g, tree


def _cf_entry(project_id, no="CF-1", amount="40", entry_type="internal_cashflow"):
    # 收款方流入行记借、付款方流出行记贷
    return EntryRecord(
        id=_uid(f"entry/{no}"), project_id=project_id, entry_no=no, entry_type=entry_type,
        branch_entity_code=None,
        lines=(EntryLine("CFS-002", "销售商品、提供劳务收到的现金", D(amount), D(0)),
               EntryLine("CFS-006", "购买商品、接受劳务支付的现金", D(0), D(amount))),
    )


def _basis(entries=()):
    g, tree = _world()
    tb = [TbRow(_uid("A/standalone"), "1001", "货币资金", None, D(100))]
    basis = build_calc_basis(tree, Y, tb, list(entries))
    leaves = {leaf.company_code: leaf.node_key for leaf in data_leaves(tree)}
    basis.cf_leaf = {
        leaves["A"]: {"CFS-002": D(500), "CFS-006": D(300), "CFS-052": D(10)},
        leaves["B"]: {"CFS-002": D(200), "CFS-006": D(150)},
    }
    return g, tree, basis


def test_directions_follow_subtotal_formulas():
    assert cash_flow_directions(ROWS) == {"CFS-002": "in", "CFS-004": "in", "CFS-006": "out"}
    items = cash_flow_items(ROWS)
    assert [(i["row_code"], i["direction"]) for i in items] == [("CFS-002", "in"), ("CFS-004", "in"), ("CFS-006", "out")]


def test_cash_flow_entry_stays_out_of_account_basis():
    g, tree, basis = _basis([_cf_entry(G_ID)])
    assert "CFS-002" not in basis.accounts and "CFS-006" not in basis.accounts
    assert not any("CFS-002" in bucket for bucket in basis.elim_totals.values())
    elim_key = next(iter(basis.cf_elims))
    assert basis.cf_elims[elim_key] == {"CFS-002": D(40), "CFS-006": D(-40)}
    root = node_measures(basis)[tree.node_key][MEASURE_CONSOLIDATED]
    assert dict(root) == {"1001": D(100)}, "现金流行次不作科目键"
    assert account_balance(basis, root)["balanced"] is False  # 只有 1001 一个借方科目，平衡检查不受现金流影响
    assert node_values(basis)[tree.node_key]["1001"].consolidated_amount == D(100)


@pytest.mark.asyncio
async def test_individual_elimination_and_consolidated_rows():
    g, tree, basis = _basis([_cf_entry(G_ID)])
    report = await node_report(ROWS, node_measures(basis)[tree.node_key], categories=basis.categories)
    individual, trade, consol = report[MEASURE_INDIVIDUAL], report[MEASURE_ELIM_TRADE], report[MEASURE_CONSOLIDATED]
    assert individual["CFS-002"].amount == D(700) and individual["CFS-006"].amount == D(450)
    assert trade["CFS-002"].amount == D(-40) and trade["CFS-006"].amount == D(-40), "收付两行都冲减"
    assert consol["CFS-002"].amount == D(660) and consol["CFS-006"].amount == D(410)
    assert consol["CFS-005"].amount == D(660) and consol["CFS-010"].amount == D(410)
    assert consol["CFS-011"].amount == D(250), "净额不受内部现金流影响"
    assert consol["CFS-052"].amount == D(10)
    assert consol["BS-002"].amount == D(100), "资产负债表不受影响"


@pytest.mark.asyncio
async def test_without_cash_flow_rows_stay_zero():
    g, tree = _world()
    basis = build_calc_basis(tree, Y, [], [])
    values = await report_values(ROWS, node_measures(basis)[tree.node_key][MEASURE_CONSOLIDATED])
    assert values["CFS-002"].amount == D(0) and values["CFS-002"].has_formula is False


def test_drill_entries_for_cash_flow_row():
    g, tree, basis = _basis([_cf_entry(G_ID)])
    drill = entry_drill_rows(basis, [_orm_like(g.id)], ROWS, row_code="CFS-002", measure=MEASURE_CONSOLIDATED)
    assert [ln["contribution"] for ln in drill["lines"]] == ["-40.00"]
    assert drill["total"] == "-40.00"
    out = entry_drill_rows(basis, [_orm_like(g.id)], ROWS, row_code="CFS-006", measure=MEASURE_ELIM_TRADE)
    assert [ln["contribution"] for ln in out["lines"]] == ["-40.00"]


def _orm_like(project_id):
    from types import SimpleNamespace

    return SimpleNamespace(
        id=_uid("entry/CF-1"), project_id=project_id, entry_no="CF-1", entry_type="internal_cashflow",
        branch_entity_code=None, description="内部现金流量抵销", account_code=None, account_name=None,
        debit_amount=None, credit_amount=None,
        lines=[
            {"account_code": "CFS-002", "account_name": "销售商品、提供劳务收到的现金", "debit_amount": "40", "credit_amount": "0"},
            {"account_code": "CFS-006", "account_name": "购买商品、接受劳务支付的现金", "debit_amount": "0", "credit_amount": "40"},
        ],
    )


def _sheet(rows):
    return {"info": {"rows": []}, "internal_cashflow": {"rows": rows}}


def test_generator_min_amount_diffs_and_skips():
    _g, tree = _world()
    items = cash_flow_items(ROWS)
    rows = [
        {"payerCompany": "甲", "receiverCompany": "乙", "payerItemCode": "CFS-006", "receiverItemCode": "CFS-002",
         "payerAmount": 50, "receiverAmount": 40},
        {"payerCompany": "甲", "receiverCompany": "乙", "payerItemCode": "CFS-006", "receiverItemCode": "CFS-002",
         "payerAmount": 10, "receiverAmount": 10},
        {"payerCompany": "乙", "receiverCompany": "甲", "payerItem": "购买商品、接受劳务支付的现金",
         "receiverItem": "销售商品、提供劳务收到的现金", "payerAmount": 5, "receiverAmount": 5},
        {"payerCompany": "甲", "receiverCompany": "乙", "payerItemCode": "CFS-002", "receiverItemCode": "CFS-002",
         "payerAmount": 5, "receiverAmount": 5},
        {"payerCompany": "", "receiverCompany": "乙", "payerItemCode": "CFS-006", "receiverItemCode": "CFS-002",
         "payerAmount": 5, "receiverAmount": 5},
        {"payerCompany": "", "receiverCompany": "", "payerAmount": None, "receiverAmount": None},
    ]
    groups, origins, summary = build_groups_from_worksheet(_sheet(rows), tree, cash_flow_items=items)
    cf = [g for g in groups if g.origin == "ws_internal_cashflow"]
    assert "ws_internal_cashflow" in origins
    assert [g.lines[0].amount for g in cf] == [D(40), D(10), D(5)], "差异行按较小金额"
    assert len({g.origin_key for g in cf}) == 3, "同一对企业同一项目多笔各自一笔（去重键含企业与序号）"
    assert all(g.lines[0].account_code == "CFS-002" and g.lines[0].direction == "借" for g in cf)
    assert all(g.lines[1].account_code == "CFS-006" and g.lines[1].direction == "贷" for g in cf)
    assert summary["cashflow_diffs"] == [{
        "row": 1, "payer": "甲", "receiver": "乙", "payer_amount": "50.00", "receiver_amount": "40.00",
        "difference": "10.00", "used_amount": "40.00",
    }]
    assert [s["row"] for s in summary["cashflow_skipped"]] == [4, 5]
    assert "流出明细行" in summary["cashflow_skipped"][0]["reason"]


def test_plan_group_uses_row_code_and_blocks_missing_code():
    from app.services.consol_elimination_sheet_service import plan_group
    from app.models.consolidation_schemas import WorksheetSourceGroup, WorksheetSourceLine

    class NoMapper:
        def map(self, *_a, **_k):  # pragma: no cover - 现金流来源不得走科目映射
            raise AssertionError("内部现金流不应走科目名称映射")

    ok = WorksheetSourceGroup(origin="ws_internal_cashflow", origin_key="k1", lines=[
        WorksheetSourceLine(subject="销售商品、提供劳务收到的现金", direction="借", amount=D(40), account_code="CFS-002"),
        WorksheetSourceLine(subject="购买商品、接受劳务支付的现金", direction="贷", amount=D(40), account_code="CFS-006"),
    ])
    plan = plan_group(ok, NoMapper())
    assert plan.entry_type == "internal_cashflow" and not plan.reasons
    assert plan.entry_lines() == [
        ("CFS-002", "销售商品、提供劳务收到的现金", D("40.00"), D(0)),
        ("CFS-006", "购买商品、接受劳务支付的现金", D(0), D("40.00")),
    ]
    bad = WorksheetSourceGroup(origin="ws_internal_cashflow", origin_key="k2", lines=[
        WorksheetSourceLine(subject="x", direction="借", amount=D(1)),
        WorksheetSourceLine(subject="y", direction="贷", amount=D(1), account_code="CFS-006"),
    ])
    assert plan_group(bad, NoMapper()).action == "blocked"


@pytest.mark.asyncio
async def test_generate_requires_diff_confirmation(monkeypatch):
    from types import SimpleNamespace

    from app.services import consol_worksheet_generation_service as svc

    snapshot = SimpleNamespace(
        source_digest="d", versions={"internal_cashflow": 1}, groups=[], origins=["ws_internal_cashflow"],
        summary={"cashflow_diffs": [{"row": 1}], "source_sheet_keys": ["internal_cashflow"]},
    )

    async def fake_snapshot(*_a, **_k):
        return snapshot

    monkeypatch.setattr(svc, "load_snapshot", fake_snapshot)
    monkeypatch.setattr(svc, "verify_preview_token", lambda *_a, **_k: None)
    with pytest.raises(svc.WorksheetGenerationError) as err:
        await svc.generate_from_server_worksheets(
            None, project_id=uuid.uuid4(), year=Y, source_sheet_keys=["internal_cashflow"],
            expected_versions={"internal_cashflow": 1}, preview_token="t", user_id=None,
        )
    assert err.value.status == 428 and err.value.code == "CASHFLOW_DIFF_UNCONFIRMED"
