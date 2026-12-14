# -*- coding: utf-8 -*-
"""F3 检查表值来源：期望值全部**手算**（对照前端 useF3Detail / useF3InterestCalc / useF3OverdueCheck）+ F 循环注册表。

纯函数测试，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.checklist_aggregates import ROW_RULE  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub import f_cycle_registry as reg
from app.services.formula_hub.checklist_f3_sources import (
    compute_f3_detail,
    compute_f3_interest,
    compute_f3_overdue,
    prune_items,
    records,
)

WP = "22222222-2222-2222-2222-222222222222"


def _vals(computed):
    return {f: v for f, v, _ in computed}


def _resp(item, payload):
    return {item: {"remark": json.dumps(payload, ensure_ascii=False), "conclusion": None}}


# ── F3-4 利息测算 ──────────────────────────────────────────────────────────────


def test_interest_uses_360_not_365():
    # 2025-01-01 → 2025-07-01 = 31+28+31+30+31+30 = 181 天
    # 应计 = 1,000,000 × 4.35÷100 × 181 ÷ 360 = 43,500 × 181 ÷ 360 = 21,870.8333 → 21,870.83（÷365 会得 21,570.62）
    v = _vals(compute_f3_interest({"faceValue": 1_000_000, "interestRate": 4.35, "bookInterest": 20_000,
                                   "issueDate": "2025-01-01", "dueDate": "2025-07-01"}))
    assert v == {"termDays": 181.0, "payableInterest": 21870.83, "variance": 1870.83}


def test_interest_rounds_half_up_like_js_math_round():
    # 1 × 12.5÷100 × 360÷360 = 0.125 ⇒ JS Math.round(12.5)/100 = 0.13（Python 银行家舍入会得 0.12）
    v = _vals(compute_f3_interest({"faceValue": 1, "interestRate": 12.5, "bookInterest": 0,
                                   "issueDate": "2025-01-01", "dueDate": "2025-12-27"}))
    assert v["termDays"] == 360.0 and v["payableInterest"] == 0.13


def test_interest_without_dates_falls_back_to_one_period():
    # 天数 ≤ 0（缺日期）⇒ 应计 = 面值 × 利率÷100 = 3,000；差异 = 3,000 − 1,000 = 2,000
    v = _vals(compute_f3_interest({"faceValue": 100_000, "interestRate": 3, "bookInterest": 1_000}))
    assert v == {"termDays": 0.0, "payableInterest": 3000.0, "variance": 2000.0}


def test_interest_due_before_issue_is_zero_days():
    v = _vals(compute_f3_interest({"faceValue": 100_000, "interestRate": 3, "bookInterest": 0,
                                   "issueDate": "2025-06-01", "dueDate": "2025-01-01"}))
    assert v["termDays"] == 0.0 and v["payableInterest"] == 3000.0


def test_term_days_floors_partial_days_like_js_math_floor():
    # 带时间的日期串：2025-01-01 12:00 → 2025-01-04 00:00 = 2.5 天 ⇒ 前端 Math.floor ⇒ 2（不是 2.5 / 3）
    v = _vals(compute_f3_interest({"faceValue": 3600, "interestRate": 10, "bookInterest": 0,
                                   "issueDate": "2025-01-01T12:00:00Z", "dueDate": "2025-01-04T00:00:00Z"}))
    assert v["termDays"] == 2.0
    assert v["payableInterest"] == 2.0  # 3600 × 10÷100 × 2 ÷ 360 = 2.00


def test_interest_legacy_field_names():
    # 前端 migrate：faceValue ?? principal、interestRate ?? rate、bookInterest ?? companyInterest
    v = _vals(compute_f3_interest({"principal": 1000, "rate": 10, "companyInterest": 40}))
    assert v["payableInterest"] == 100.0 and v["variance"] == 60.0


# ── F3-2 票据明细 ──────────────────────────────────────────────────────────────


def test_detail_credit_side_balance_and_audited():
    # 贷方科目：期末 = 期初 + 本期开票 − 本期承兑 = 1000 + 500 − 300 = 1200；审定 = 1200 + 50 − 20 = 1230
    v = _vals(compute_f3_detail({"openingBalance": 1000, "currentIssued": 500, "currentAccepted": 300,
                                 "aje": 50, "rje": -20}))
    assert v == {"closingUnadjusted": 1200.0, "closingAdjusted": 1230.0}


def test_detail_term_days_stored_wins_else_dates():
    base = {"openingBalance": 1, "issueDate": "2025-01-01", "dueDate": "2025-04-01"}  # 31+28+31 = 90 天
    assert _vals(compute_f3_detail({**base, "termDays": 30}))["termDays"] == 30.0   # 已存天数 > 0 优先
    assert _vals(compute_f3_detail({**base, "termDays": 0}))["termDays"] == 90.0
    assert "termDays" not in _vals(compute_f3_detail({"openingBalance": 1}))        # 无期限信息不记


def test_detail_legacy_field_names():
    v = _vals(compute_f3_detail({"openingBalance": 100, "increase": 50, "decrease": 30}))
    assert v["closingUnadjusted"] == 120.0


# ── F3-5 逾期未付 ──────────────────────────────────────────────────────────────


def test_overdue_unpaid_amount_and_never_records_overdue_days():
    v = _vals(compute_f3_overdue({"faceValue": 1000, "postPaymentAmount": 400,
                                  "issueDate": "2025-01-01", "dueDate": "2025-04-01"}))
    assert v == {"unpaidAmount": 600.0, "termDays": 90.0}
    assert "overdueDays" not in v  # 随打开日期漂移的值不入库


def test_overdue_overpaid_clamps_to_zero():
    assert _vals(compute_f3_overdue({"faceValue": 1000, "postPaymentAmount": 1500}))["unpaidAmount"] == 0.0


# ── 入口 ───────────────────────────────────────────────────────────────────────


def test_records_cover_three_tables_skip_blank_summary_subtotal():
    responses = {}
    responses.update(_resp("F3-2-rows", [
        {"rowId": "d1", "ticketNo": "T1", "openingBalance": 1000, "currentIssued": 500, "currentAccepted": 300},
        {"rowId": "subtotal", "drawer": "合计", "openingBalance": 99999},   # 页面合计行 ⇒ 不记
        {"rowId": "d-blank"}]))                                               # 空白 ⇒ 不记
    responses.update(_resp("F3-4-rows", [
        {"rowId": "i1", "ticketNo": "T1", "faceValue": 1_000_000, "interestRate": 4.35,
         "issueDate": "2025-01-01", "dueDate": "2025-07-01", "bookInterest": 20_000},
        {"rowId": "i-blank"}]))
    responses.update(_resp("F3-5-rows", [{"rowId": "o1", "ticketNo": "T1", "faceValue": 1000, "postPaymentAmount": 400},
                                         {"rowId": "o-blank"}]))
    keys = {r[0] for r in records(WP, responses)}
    assert any(k.endswith("F3-2-rows:d1:closingAdjusted") for k in keys)
    assert any(k.endswith("F3-4-rows:i1:payableInterest") for k in keys)
    assert any(k.endswith("F3-5-rows:o1:unpaidAmount") for k in keys)
    assert not any(":subtotal:" in k or "-blank:" in k for k in keys)
    rec = next(r for r in records(WP, responses) if r[0].endswith("F3-4-rows:i1:payableInterest"))
    assert rec[1] == 21870.83 and rec[4] == ROW_RULE and rec[2]


def test_records_empty_on_bad_input():
    assert records(WP, {}) == []
    assert records(WP, {"F3-4-rows": {"remark": "not json"}}) == []
    assert records(WP, {"F3-4-rows": {"remark": json.dumps({"rows": []})}}) == []   # 对象形状 ⇒ 不是行数组
    assert records(WP, _resp("F3-4-rows", [{"faceValue": 1, "interestRate": 1}])) == []  # 无主键 ⇒ 不记


# ── 注册表与主模块分派 ──────────────────────────────────────────────────────────


def test_registry_lists_f2_and_f3_and_dispatches_through_main_module():
    assert {"F2", "F3"} <= set(reg.f_codes())
    f3 = cvs.records(WP, _resp("F3-5-rows", [{"rowId": "o1", "faceValue": 10}]), "F3")
    assert any(r[0].endswith("F3-5-rows:o1:unpaidAmount") for r in f3)
    f2 = cvs.records(WP, _resp("F2-48-rows", [{"id": "o1", "qty": 2, "unitPrice": 5}]), "F2")
    assert any(r[0].endswith("F2-48-rows:o1:endingAmount") for r in f2)


def test_unregistered_f_codes_are_empty_not_error():
    # F4 / F9 尚未登记注册表：返回 []，不抛错（F4 登记后换成下一个未登记的码）
    assert cvs.records(WP, _resp("F9-2-rows", [{"id": "x", "faceValue": 1}]), "F9") == []
    assert reg.records_for("F9", WP, {}) == [] and reg.prune_items_for("F9") == []
    assert cvs.prune_prefixes(WP, "F9") == []


def test_prune_prefixes_per_cycle_do_not_leak():
    f3 = {p.split(":")[2] for p in cvs.prune_prefixes(WP, "F3")}
    assert f3 == set(prune_items())
    assert not any(i.startswith("F2-") for i in f3)
    assert all(i.startswith("F3-") for i in f3)


@pytest.mark.parametrize("code", ["D1", "D2", "E1"])
def test_other_cycles_do_not_pick_up_f3_items(code):
    assert not any("F3-" in p for p in cvs.prune_prefixes(WP, code))
