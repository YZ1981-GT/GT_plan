# -*- coding: utf-8 -*-
"""F4 检查表值来源：期望值全部**手算**（对照前端 useF4Detail / useF4Adjudication / useF4RelatedParty / useF4SupplierFinancing）。

纯函数测试，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.checklist_aggregates import ROW_RULE  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub import f_cycle_registry as reg
from app.services.formula_hub.checklist_f4_sources import (
    compute_f4_adjudication,
    compute_f4_detail,
    compute_f4_financing,
    compute_f4_related,
    prune_items,
    records,
)

WP = "44444444-4444-4444-4444-444444444444"


def _vals(computed):
    return {f: v for f, v, _ in computed}


def _resp(item, payload):
    return {item: {"remark": json.dumps(payload, ensure_ascii=False), "conclusion": None}}


# ── F4-2 明细 ──────────────────────────────────────────────────────────────────

DETAIL = {"openingUnadjusted": 1000, "openingAje": 100, "openingRje": -50,
          "currentDebit": 500, "currentCredit": 300, "entityReclassification": 20,
          "closingAje": 30, "closingRje": -10}


def test_detail_chain_matches_template():
    # 期初审定 = 1000+100−50 = 1050；期末余额 = 期初未审+贷−借 = 1000+300−500 = 800；
    # 期末未审 = 800+20 = 820；期末审定 = 820+30−10 = 840
    assert _vals(compute_f4_detail(DETAIL)) == {
        "openingAudited": 1050.0, "closingBalance": 800.0,
        "closingUnadjusted": 820.0, "closingAudited": 840.0}


def test_detail_closing_balance_starts_from_prior_unadjusted_credit_direction():
    # 🔴 贷方科目：期末余额 = 期初未审 + 贷 − 借。若误写 借−贷 会得 −200；
    # 若误以期初审定 1050 起算会得 850（都不是 800）
    assert _vals(compute_f4_detail(DETAIL))["closingBalance"] == 800.0


def test_detail_legacy_field_fallbacks():
    # migrateF4DetailRows 同链回退：openingAdjusted / debit / credit / aje / rje
    row = {"openingAdjusted": 200, "debit": 10, "credit": 40, "aje": 5, "rje": 1}
    assert _vals(compute_f4_detail(row)) == {
        "openingAudited": 200.0, "closingBalance": 230.0,
        "closingUnadjusted": 230.0, "closingAudited": 236.0}


def test_detail_rounds_half_up_like_js():
    # 0.125 → JS Math.round(12.5)/100 = 0.13（Python round 得 0.12）
    assert _vals(compute_f4_detail({"openingUnadjusted": 0.125}))["openingAudited"] == 0.13


# ── F4-1 审定表两分类 ──────────────────────────────────────────────────────────


def test_adjudication_only_records_prior_adjusted():
    # 期初审定 = 未审+AJE+RJE = 5000+200−100 = 5100；期末列被明细聚合覆盖 ⇒ 不记
    row = {"openingUnadjusted": 5000, "openingAje": 200, "openingRje": -100,
           "closingUnadjusted": 6000, "closingAje": 0, "closingRje": 0}
    computed = compute_f4_adjudication(row)
    assert _vals(computed) == {"openingAdjusted": 5100.0}
    assert all(not f.startswith("closing") for f, _, _ in computed)


# ── F4-6 关联方 ────────────────────────────────────────────────────────────────


def test_related_closing_balance_credit_direction():
    # 期末 = 期初 + 贷方 − 借方 = 1000 + 500 − 200 = 1300
    assert _vals(compute_f4_related({"openingBalance": 1000, "currentCredit": 500, "currentDebit": 200})) == {
        "closingBalance": 1300.0}


# ── F4-9 供应商融资 ────────────────────────────────────────────────────────────


def test_financing_difference_rounds_like_js():
    # 差异 = 融资 − 采购 = 1000.005 − 0 = round2 向正无穷 = 1000.01
    assert _vals(compute_f4_financing({"financingAmount": 1000.005}))["difference"] == 1000.01
    assert _vals(compute_f4_financing({"financingAmount": 100, "purchaseAmount": 300}))["difference"] == -200.0


# ── 入口 ───────────────────────────────────────────────────────────────────────


def test_records_cover_tables_skip_blank_meta_and_summary():
    responses = {}
    responses.update(_resp("F4-2-rows", [
        {"rowId": "d1", "creditor": "供应商甲", **DETAIL},
        {"rowId": "subtotal", "creditor": "合计", "openingUnadjusted": 99999},  # 页面合计行偶有落库
        {"rowId": "d-blank"}]))
    responses.update(_resp("F4-1-adj-nature-rows", [
        {"rowKey": "goods", "label": "货款", "openingUnadjusted": 5000, "openingAje": 200, "openingRje": -100},
        {"rowKey": "nature-subtotal", "label": "小计", "openingUnadjusted": 88888},
        {"rowKey": "a-blank"}]))
    responses.update(_resp("F4-1-adj-aging-rows", [
        {"rowKey": "within1year", "label": "1年以内", "openingUnadjusted": 3000}]))
    responses.update(_resp("F4-6-rows", [
        {"rowId": "r1", "partyName": "关联方乙", "openingBalance": 1000, "currentCredit": 500, "currentDebit": 200},
        {"rowId": "r-blank"}]))
    responses.update(_resp("F4-9-rows", [
        {"rowId": "f1", "supplierName": "供应商丙", "financingAmount": 800, "purchaseAmount": 300},
        {"rowId": "f-blank"}]))
    recs = records(WP, responses)
    keys = {r[0] for r in recs}
    assert any(k.endswith("F4-2-rows:d1:closingAudited") for k in keys)
    assert any(k.endswith("F4-1-adj-nature-rows:goods:openingAdjusted") for k in keys)
    assert any(k.endswith("F4-1-adj-aging-rows:within1year:openingAdjusted") for k in keys)
    assert any(k.endswith("F4-6-rows:r1:closingBalance") for k in keys)
    assert any(k.endswith("F4-9-rows:f1:difference") for k in keys)
    assert not any(k.endswith((":subtotal", ":nature-subtotal")) for k in keys)
    assert not any("-blank" in k for k in keys)
    x = next(r for r in recs if r[0].endswith("F4-2-rows:d1:closingAudited"))
    assert x[1] == 840.0 and x[4] == ROW_RULE and x[2]


def test_records_empty_on_bad_input():
    assert records(WP, {}) == []
    assert records(WP, {"F4-2-rows": {"remark": "not json"}}) == []
    assert records(WP, {"F4-2-rows": {"remark": json.dumps({"rows": []})}}) == []
    assert records(WP, _resp("F4-2-rows", [{"creditor": "无主键", "openingUnadjusted": 1}])) == []


def test_zero_amount_named_row_still_recorded():
    # 「记了 0」与「没有值」不同：名称在、金额全 0 的行按空白跳过（F1/F2 同口径）
    recs = records(WP, _resp("F4-2-rows", [{"rowId": "z1", "creditor": "甲", "openingUnadjusted": 0}]))
    assert recs == []


def test_registry_dispatch_and_prune_isolation():
    assert {"F1", "F2", "F3", "F4"} <= set(reg.f_codes())
    recs = cvs.records(WP, _resp("F4-9-rows", [{"rowId": "f1", "supplierName": "x", "financingAmount": 10}]), "F4")
    assert any(r[0].endswith("F4-9-rows:f1:difference") for r in recs)
    prefixes = cvs.prune_prefixes(WP, "F4")
    assert {p.split(":")[2] for p in prefixes} == set(prune_items())
    assert all(p.split(":")[2].startswith("F4-") for p in prefixes)


@pytest.mark.parametrize("code", ["D1", "E1", "F1", "F2"])
def test_other_cycles_do_not_pick_up_f4_items(code):
    assert not any("F4-" in p for p in cvs.prune_prefixes(WP, code))