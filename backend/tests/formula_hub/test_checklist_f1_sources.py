# -*- coding: utf-8 -*-
"""F1 检查表值来源：期望值全部**手算**（对照前端 useF1Detail / useF1RelatedParty / useF1LongTerm）。

纯函数测试，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.checklist_aggregates import ROW_RULE  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub import f_cycle_registry as reg
from app.services.formula_hub.checklist_f1_sources import (
    compute_f1_detail,
    compute_f1_longterm,
    compute_f1_related,
    prune_items,
    records,
)

WP = "33333333-3333-3333-3333-333333333333"


def _vals(computed):
    return {f: v for f, v, _ in computed}


def _resp(item, payload):
    return {item: {"remark": json.dumps(payload, ensure_ascii=False), "conclusion": None}}


# ── F1-2 明细 ──────────────────────────────────────────────────────────────────

DETAIL = {"priorUnadjusted": 1000, "priorAdjustment": 100, "priorReclass": -50,
          "debit": 500, "credit": 300, "entityReclass": 20, "endAje": 30, "endRje": -10}


def test_detail_chain_matches_template():
    # H = 1000+100−50 = 1050；O = E+M−N = 1000+500−300 = 1200；Q = O+P = 1220；X = Q+V+W = 1220+30−10 = 1240
    assert _vals(compute_f1_detail(DETAIL)) == {
        "priorAudited": 1050.0, "endBalance": 1200.0, "endUnadjusted": 1220.0, "endAudited": 1240.0}


def test_detail_end_balance_starts_from_prior_unadjusted_not_prior_audited():
    # 🔴 期初有调整时 O 以 E 起算：若误用 H(=1050) 起算会得 1250（回归 Task 17 的口径）
    assert _vals(compute_f1_detail(DETAIL))["endBalance"] == 1200.0


def test_detail_audited_includes_entity_reclass_via_q():
    # 🔴 X = Q + V + W，Q 含 P：P=20 必须进入 X（若 X = O+V+W 会得 1220，而不是 1240）
    assert _vals(compute_f1_detail({**DETAIL, "entityReclass": 0}))["endAudited"] == 1220.0
    assert _vals(compute_f1_detail(DETAIL))["endAudited"] == 1240.0


def test_detail_rounds_half_up_like_js():
    # 0.125 → JS Math.round(12.5)/100 = 0.13（Python round 得 0.12）
    assert _vals(compute_f1_detail({"priorUnadjusted": 0.125}))["priorAudited"] == 0.13


# ── F1-6 关联方 ────────────────────────────────────────────────────────────────


def test_related_end_and_book_value():
    # 期末 = 1000 + 200 − 500 = 700；账面价值 = 700 − 100 = 600
    assert _vals(compute_f1_related({"priorBalance": 1000, "debit": 200, "credit": 500, "badDebt": 100})) == {
        "endBalance": 700.0, "bookValue": 600.0}


def test_related_legacy_bad_debt_field_name():
    assert _vals(compute_f1_related({"priorBalance": 100, "badDebtProvision": 30}))["bookValue"] == 70.0


# ── F1-7 长期预付 ──────────────────────────────────────────────────────────────


def test_longterm_audited_balance():
    assert _vals(compute_f1_longterm({"endBalance": 5000, "badDebtProvision": 800})) == {"auditedBalance": 4200.0}


# ── 入口 ───────────────────────────────────────────────────────────────────────


def test_records_cover_three_tables_skip_blank_meta_and_summary():
    responses = {}
    responses.update(_resp("F1-det-rows", [
        {"rowId": "d1", "customerName": "供应商甲", **DETAIL},
        {"rowId": "__subtotal__", "customerName": "合计", "priorUnadjusted": 99999},   # 页面元数据行
        {"rowId": "summary-total", "customerName": "合计", "priorUnadjusted": 88888},  # 合计行
        {"rowId": "d-blank"}]))                                                         # 空白
    responses.update(_resp("F1-rp-rows", [
        {"rowId": "r1", "partyName": "关联方乙", "priorBalance": 1000, "debit": 200, "credit": 500, "badDebt": 100},
        {"rowId": "r-blank"}]))
    responses.update(_resp("F1-lt-rows", [
        {"rowId": "l1", "customerName": "长期丙", "endBalance": 5000, "badDebtProvision": 800},
        {"rowId": "l-blank"}]))
    recs = records(WP, responses)
    keys = {r[0] for r in recs}
    assert any(k.endswith("F1-det-rows:d1:endAudited") for k in keys)
    assert any(k.endswith("F1-rp-rows:r1:bookValue") for k in keys)
    assert any(k.endswith("F1-lt-rows:l1:auditedBalance") for k in keys)
    assert not any("__subtotal__" in k or "summary-total" in k or "-blank:" in k for k in keys)
    x = next(r for r in recs if r[0].endswith("F1-det-rows:d1:endAudited"))
    assert x[1] == 1240.0 and x[4] == ROW_RULE and x[2]


def test_records_empty_on_bad_input():
    assert records(WP, {}) == []
    assert records(WP, {"F1-det-rows": {"remark": "not json"}}) == []
    assert records(WP, {"F1-det-rows": {"remark": json.dumps({"rows": []})}}) == []
    assert records(WP, _resp("F1-det-rows", [{"customerName": "无主键", "priorUnadjusted": 1}])) == []


def test_registry_dispatch_and_prune_isolation():
    assert {"F1", "F2", "F3"} <= set(reg.f_codes())
    recs = cvs.records(WP, _resp("F1-lt-rows", [{"rowId": "l1", "customerName": "x", "endBalance": 10}]), "F1")
    assert any(r[0].endswith("F1-lt-rows:l1:auditedBalance") for r in recs)
    prefixes = cvs.prune_prefixes(WP, "F1")
    assert {p.split(":")[2] for p in prefixes} == set(prune_items())
    assert all(p.split(":")[2].startswith("F1-") for p in prefixes)


@pytest.mark.parametrize("code", ["D1", "D2", "E1", "F2", "F3"])
def test_other_cycles_do_not_pick_up_f1_items(code):
    assert not any("F1-" in p for p in cvs.prune_prefixes(WP, code))
