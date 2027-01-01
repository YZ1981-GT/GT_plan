"""总体口径（spec voucher-sampling-batch-hardening R4、R5）。

增减表只取本方、H1/I1 只取原值科目、F2 去掉备抵与非存货科目、损益类非截止表默认排除结转且可关。
"""
from __future__ import annotations

from datetime import date

import pytest

from app.services.voucher_sampling_batch import closing_default, extract_filters, scope_codes, target_by_item
from app.services.voucher_sampling_plan import SamplingPlan

END = date(2025, 12, 31)
F2_CODES = ["1403", "1405", "1461", "1461.01", "1471", "1472", "147201"]


def test_increase_decrease_tables_take_one_side_and_gross_accounts():
    assert target_by_item("H1-7-rows").side == "debit"
    assert target_by_item("H1-8-rows").side == "credit"
    assert scope_codes(target_by_item("H1-7-rows"), ["1601", "1602", "1603"]) == ["1601"]
    assert scope_codes(target_by_item("I1-6-rows"), ["1701", "1702", "1703"]) == ["1701"]
    assert target_by_item("I1-5-rows").side == "debit" and target_by_item("I1-6-rows").side == "credit"
    expected = {
        "H2-8-rows": "debit", "H2-9-rows": "credit",
        "H4-4-rows": "debit", "H4-5-rows": "credit",
        "H5-7-rows": "debit", "H5-8-rows": "credit",
        "H3-5-cost-rows": "debit", "H3-5-fair-rows": "debit",
        "H8-12-rows": "credit",
    }
    assert {item: target_by_item(item).side for item in expected} == expected
    filters = extract_filters(target_by_item("H1-8-rows"), ["1601", "1602"], END)
    assert filters["account_codes"] == ["1601"] and filters["direction_filter"] == "credit"


def test_f2_purchase_and_issue_drop_allowances_and_contract_costs():
    kept = ["1403", "1405"]
    for item, side in (("F2-33-rows", "debit"), ("F2-34-rows", "credit")):
        target = target_by_item(item)
        assert scope_codes(target, F2_CODES) == kept
        filters = extract_filters(target, F2_CODES, END)
        assert filters["account_codes"] == kept and filters["direction_filter"] == side
        assert "exclude_closing" not in filters


@pytest.mark.parametrize(("item", "codes", "default"), [
    ("K8-5-amort-rows", ["6601", "6602"], True),
    ("K8-8-voucher-check", ["6601.01"], True),
    ("D1-sampling-vouching-rows", ["1122"], False),
    ("D4-17-rows", ["6001"], False),  # 截止表用自己的开关，不套这个默认
    ("K8-5-amort-rows", [], False),
    ("I1-5-rows", ["1701"], False),  # 子科目不是 6 开头
])
def test_closing_default_follows_actual_accounts(item, codes, default):
    target = target_by_item(item)
    assert closing_default(target, scope_codes(target, codes)) is default


def test_pl_filters_exclude_closing_unless_the_plan_turns_it_off():
    target = target_by_item("K8-5-amort-rows")
    assert extract_filters(target, ["6601"], END)["exclude_closing"] is True
    # None = 用默认；显式 False 才关（run_plan 按这个覆盖过滤器）
    assert SamplingPlan().exclude_closing is None
    assert SamplingPlan(exclude_closing=False).exclude_closing is False
