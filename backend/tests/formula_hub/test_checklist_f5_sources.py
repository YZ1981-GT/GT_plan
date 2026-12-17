# -*- coding: utf-8 -*-
"""F5 检查表值来源：期望值全部**手算**（对照前端 useF5MonthlyDetail / useF5OtherCost /
useF5CostRollforward / useF5Adjudication）。

纯函数测试，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.checklist_aggregates import ROW_RULE  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub import f_cycle_registry as reg
from app.services.formula_hub.checklist_f5_sources import (
    compute_f5_adjudication,
    compute_f5_monthly,
    compute_f5_other_cost,
    compute_f5_rollforward,
    prune_items,
    records,
)

WP = "55555555-5555-5555-5555-555555555555"


def _vals(computed):
    return {f: v for f, v, _ in computed}


def _resp(item, payload):
    return {item: {"remark": json.dumps(payload, ensure_ascii=False), "conclusion": None}}


# ── F5-2 月度明细 ──────────────────────────────────────────────────────────────


def test_monthly_chain():
    # Σ月 = 100+200+300 = 600；本期审定 = 600+AJe 50+RJe −10 = 640；上期审定 = 500+0+0 = 500
    row = {"id": "m1", "product": "甲产品", "months": [100, 200, 300],
           "currentAje": 50, "currentRje": -10, "priorUnaudited": 500}
    assert _vals(compute_f5_monthly(row)) == {
        "currentUnaudited": 600.0, "currentAudited": 640.0, "priorAudited": 500.0}


def test_monthly_legacy_flat_keys_fallback():
    # 旧宽表 m1..m12 回退（normalizeMonths 同构）
    row = {"id": "m2", "product": "乙", "m1": 70, "m2": 30, "priorAje": 5}
    vals = _vals(compute_f5_monthly(row))
    assert vals["currentUnaudited"] == 100.0 and vals["priorAudited"] == 5.0


def test_monthly_padded_to_12_months():
    row = {"id": "m3", "product": "丙", "months": [1]}
    assert _vals(compute_f5_monthly(row))["currentUnaudited"] == 1.0


# ── F5-3 其他业务成本 ──────────────────────────────────────────────────────────


def test_other_cost_audited_two_values():
    row = {"id": "oc1", "item": "销售材料", "currentUnaudited": 1000, "currentAje": 100,
           "priorUnaudited": 800, "priorAje": 50}
    assert _vals(compute_f5_other_cost(row)) == {"currentAudited": 1100.0, "priorAudited": 850.0}


def test_other_cost_legacy_field_fallbacks():
    row = {"id": "oc2", "item": "出租固定资产", "currentAmount": 300, "priorAmount": 200}
    assert _vals(compute_f5_other_cost(row)) == {"currentAudited": 300.0, "priorAudited": 200.0}


# ── F5-7 成本倒轧 ──────────────────────────────────────────────────────────────

RF = {
    "openingMaterial": 100, "materialPurchaseNet": 500, "materialOtherIncrease": 20,
    "closingMaterial": 80, "materialOtherIssue": 40,
    "directLabor": 300, "manufacturingOverhead": 200, "specialTooling": 50,
    "openingWIP": 60, "closingWIP": 40,
    "openingFG": 70, "fgOtherIncrease": 10, "closingFG": 90,
    "selfUseProductCost": 30, "internalUseProductCost": 20, "fgOtherIssue": 15,
}


def _rf_amounts():
    return {k: {"unadjusted": v, "aje": 0.0, "prior": 0.0} for k, v in RF.items()}


def test_rollforward_formula_chains():
    # ⑹ = 100+500+20−80−40 = 500；⑽ = 500+300+200+50 = 1050；
    # ⒀ = 1050+60−40 = 1070；⒇ = 1070+70+10−90−30−20−15 = 995
    vals = _vals(compute_f5_rollforward(_rf_amounts()))
    assert vals["directMaterialCost.audited"] == 500.0
    assert vals["productProductionCost.audited"] == 1050.0
    assert vals["finishedGoodsCost.audited"] == 1070.0
    assert vals["mainBusinessCOGS.audited"] == 995.0


def test_rollforward_audited_is_sum_of_two_chains():
    # 录入行审定 = 未审 + 调整；公式行审定 = 未审轧差 + 调整轧差（与源表 G=SUM(G) 一致）
    amounts = _rf_amounts()
    amounts["openingMaterial"]["aje"] = 10
    amounts["materialPurchaseNet"]["aje"] = -5
    vals = _vals(compute_f5_rollforward(amounts))
    # 调整链 ⑹ = 10−5 = 5 ⇒ 审定 = 500+5 = 505；录入行 ⑴ 审定 = 100+10 = 110
    assert vals["openingMaterial.audited"] == 110.0
    assert vals["directMaterialCost.audited"] == 505.0


def test_rollforward_input_label_keys_all_present():
    vals = _vals(compute_f5_rollforward(_rf_amounts()))
    assert len([k for k in vals if k.endswith(".audited")]) == 21  # 17 录入 + 4 公式


# ── F5-1 审定表两区 ────────────────────────────────────────────────────────────


def test_adjudication_two_values():
    row = {"rowKey": "main-cogs", "label": "主营业务成本",
           "currentUnadjusted": 900, "currentAje": 100, "currentRje": -20,
           "priorUnadjusted": 700, "priorRje": 50}
    assert _vals(compute_f5_adjudication(row)) == {"currentAdjusted": 980.0, "priorAdjusted": 750.0}


# ── 入口 ───────────────────────────────────────────────────────────────────────


def test_records_cover_tables_skip_blank_and_default_rows():
    responses = {}
    responses.update(_resp("F5-2-monthly-rows", [
        {"id": "m1", "product": "甲", "months": [100, 200, 300], "currentAje": 50},
        {"id": "m2", "product": "品种1", "months": [0] * 12},       # 预置默认行全零
        {"id": "m3", "months": [9]}]))                               # 无名有值 ⇒ 记
    responses.update(_resp("F5-3-other-cost-rows", [
        {"id": "oc1", "item": "销售材料", "currentUnaudited": 1000},
        {"id": "oc2", "item": "", "currentUnaudited": 0}]))          # 空白
    responses.update(_resp("F5-1-adj-main-rows", [
        {"rowKey": "main-1", "label": "主营业务成本", "currentUnadjusted": 900},
        {"rowKey": "main-blank", "label": ""}]))
    responses.update(_resp("F5-7-cost-rollforward", {
        "rows": {k: {"unadjusted": v, "aje": 0, "prior": 0} for k, v in RF.items()}, "version": 2}))
    recs = records(WP, responses)
    keys = {r[0] for r in recs}
    assert any(k.endswith("F5-2-monthly-rows:m1:currentAudited") for k in keys)
    assert any(k.endswith("F5-2-monthly-rows:m3:currentUnaudited") for k in keys)
    assert not any("-m2:" in k for k in keys)                        # 全零默认行跳过
    assert any(k.endswith("F5-3-other-cost-rows:oc1:currentAudited") for k in keys)
    assert any(k.endswith("F5-1-adj-main-rows:main-1:currentAdjusted") for k in keys)
    assert any(k.endswith("F5-7-cost-rollforward:mainBusinessCOGS:mainBusinessCOGS.audited") for k in keys)
    assert not any(k.endswith((":subtotal", ":nature-subtotal")) for k in keys)
    assert not any("-blank" in k for k in keys)


def test_rollforward_legacy_flat_shape_not_read():
    # 旧扁平单金额形状不读（宁缺勿造）
    responses = {"F5-7-cost-rollforward": {"remark": json.dumps({"openingMaterial": 100, "directLabor": 50})}}
    assert records(WP, responses) == []


def test_records_empty_on_bad_input():
    assert records(WP, {}) == []
    assert records(WP, {"F5-2-monthly-rows": {"remark": "not json"}}) == []
    assert records(WP, {"F5-7-cost-rollforward": {"remark": "{"}}) == []


def test_registry_dispatch_and_prune_isolation():
    assert {"F1", "F2", "F3", "F4", "F5"} <= set(reg.f_codes())
    recs = cvs.records(WP, _resp("F5-1-adj-main-rows",
                                 [{"rowKey": "x", "label": "y", "currentUnadjusted": 10}]), "F5")
    assert any(r[0].endswith("F5-1-adj-main-rows:x:currentAdjusted") for r in recs)
    prefixes = cvs.prune_prefixes(WP, "F5")
    assert {p.split(":")[2] for p in prefixes} == set(prune_items())
    assert all(p.split(":")[2].startswith("F5-") for p in prefixes)


@pytest.mark.parametrize("code", ["D1", "F1", "F2"])
def test_other_cycles_do_not_pick_up_f5_items(code):
    assert not any("F5-" in p for p in cvs.prune_prefixes(WP, code))