# -*- coding: utf-8 -*-
"""F2 检查表值来源：期望值全部**手算**（对照前端 enrichImpairmentProduct / enrichObsoleteItem / enrichRow）。

纯函数测试，不连库。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.checklist_aggregates import ROW_RULE  # noqa: I001 —— 先主模块后伴生
from app.services.formula_hub.checklist_f2_sources import (
    DETAIL_SHEETS,
    compute_f2_detail,
    compute_f2_impairment,
    compute_f2_obsolete,
    prune_items,
    records_f2,
)

WP = "11111111-1111-1111-1111-111111111111"


def _vals(computed):
    return {f: v for f, v, _ in computed}


def _resp(item, payload):
    return {item: {"remark": json.dumps(payload, ensure_ascii=False), "conclusion": None}}


# ── F2-47 跌价准备测试 ─────────────────────────────────────────────────────────


def test_impairment_market_price_with_rates():
    # 售价 80（无合同价取市场价）× 100 = 毛收入 8000；费用 8000×5% = 400；税 8000×2% = 160
    # NRV = 8000 − 500 − 400 − 160 = 6940；应计提 = 10000 − 6940 = 3060；已计提 300 ⇒ 补提 2760
    v = _vals(compute_f2_impairment({
        "qty": 100, "bookCost": 10000, "pricePreContract": 80, "priceContract": 0,
        "sellingExpenseRate": 5, "taxRate": 2, "completionCost": 500, "bookedProvision": 300}))
    assert v == {"effectiveUnitPrice": 80.0, "nrv": 6940.0, "requiredProvision": 3060.0,
                 "auditedAmount": 6940.0, "additionalProvision": 2760.0, "reversal": 0.0}


def test_impairment_contract_price_wins_and_manual_expense_wins():
    # 合同价 200 > 0 ⇒ 忽略市场价 50；手填销售费用 100 > 0 ⇒ 忽略费率；毛收入 200×10 = 2000
    # NRV = 2000 − 0 − 100 − 0 = 1900 ≥ 成本 1000 ⇒ 应计提 0；已计提 200 ⇒ 应转回 200
    v = _vals(compute_f2_impairment({
        "qty": 10, "bookCost": 1000, "priceContract": 200, "pricePreContract": 50,
        "sellingExpense": 100, "sellingExpenseRate": 99, "bookedProvision": 200}))
    assert v["effectiveUnitPrice"] == 200.0
    assert v["nrv"] == 1900.0
    assert v["requiredProvision"] == 0.0
    assert v["auditedAmount"] == 1000.0
    assert v["additionalProvision"] == 0.0
    assert v["reversal"] == 200.0


def test_impairment_rate_ignored_when_quantity_or_price_missing():
    # 费率只在 数量>0 且 售价>0 时生效：数量为 0 ⇒ 费用 0
    v = _vals(compute_f2_impairment({"qty": 0, "bookCost": 500, "pricePreContract": 10, "sellingExpenseRate": 5}))
    assert v["nrv"] == 0.0 and v["requiredProvision"] == 500.0


def test_impairment_negative_quantity_gives_zero_rate_cost_not_negative():
    # 冲回行数量为负：费率条件 数量>0 不成立 ⇒ 费用 / 税费都是 0（不是 −售价×数量×费率）
    # 毛收入 = 10 × (−5) = −50；NRV = −50 − 0 − 0 − 0 = −50；应计提 = MAX(0, 100 − (−50)) = 150
    v = _vals(compute_f2_impairment({"qty": -5, "bookCost": 100, "pricePreContract": 10,
                                     "sellingExpenseRate": 10, "taxRate": 10}))
    assert v["nrv"] == -50.0 and v["requiredProvision"] == 150.0


# ── F2-48 呆滞存货 ─────────────────────────────────────────────────────────────


def test_obsolete_ending_amount():
    assert _vals(compute_f2_obsolete({"qty": 12.5, "unitPrice": 8})) == {"endingAmount": 100.0}


# ── F2-3~8 明细 ────────────────────────────────────────────────────────────────


def test_detail_amount_quantity_and_unit_price():
    v = _vals(compute_f2_detail({
        "openingAmt": 1000, "increaseAmt": 500, "decreaseAmt": 300,
        "openingQty": 10, "increaseQty": 5, "decreaseQty": 3}))
    assert v == {"closingAmt": 1200.0, "closingQty": 12.0, "unitPrice": 100.0}


def test_detail_zero_closing_quantity_gives_zero_unit_price_not_error():
    # 模板 IF(数量=0,0,金额/数量)：数量为 0 记 0
    v = _vals(compute_f2_detail({"openingAmt": 100, "decreaseAmt": 100, "openingQty": 5, "decreaseQty": 5}))
    assert v == {"closingAmt": 0.0, "closingQty": 0.0, "unitPrice": 0.0}


def test_detail_without_quantity_columns_records_amount_only():
    assert _vals(compute_f2_detail({"openingAmt": 100, "increaseAmt": 50})) == {"closingAmt": 150.0}


# ── 入口：records / prune ──────────────────────────────────────────────────────


def test_records_cover_three_tables_and_skip_blank_and_summary_rows():
    responses = {}
    responses.update(_resp("F2-47-rows", {"products": [
        {"id": "p1", "itemName": "钢材", "qty": 100, "bookCost": 10000, "pricePreContract": 80,
         "sellingExpenseRate": 5, "taxRate": 2, "completionCost": 500, "bookedProvision": 300},
        {"id": "blank", "itemName": ""},                       # 空白样本行 ⇒ 不记
        {"id": "p2", "qty": 1, "bookCost": 1}]}))
    responses.update(_resp("F2-48-rows", [
        {"id": "o1", "itemName": "呆滞件", "qty": 2, "unitPrice": 5},
        {"id": "o-blank"}]))                                    # 空白 ⇒ 不记
    responses.update(_resp("F2-3-rows", [
        {"id": "d1", "itemName": "原料", "openingAmt": 1000, "increaseAmt": 500, "decreaseAmt": 300},
        {"id": "d-sum", "rowType": "summary", "openingAmt": 9}, # 合计行 ⇒ 不记
        {"id": "d-blank"}]))
    recs = cvs.records(WP, responses, "F2")
    keys = {r[0] for r in recs}
    assert any(k.endswith("F2-47-rows:p1:requiredProvision") for k in keys)
    assert any(k.endswith("F2-48-rows:o1:endingAmount") for k in keys)
    assert any(k.endswith("F2-3-rows:d1:closingAmt") for k in keys)
    assert not any(":blank:" in k or ":o-blank:" in k or ":d-blank:" in k or ":d-sum:" in k for k in keys)
    by_key = {r[0]: r for r in recs}
    p1 = next(r for k, r in by_key.items() if k.endswith("F2-47-rows:p1:requiredProvision"))
    assert p1[1] == 3060.0 and p1[4] == ROW_RULE and p1[2]  # 值 / 规则标识 / 带输入原子


def test_records_empty_when_no_data_or_wrong_shape():
    assert records_f2(WP, {}) == []
    assert records_f2(WP, {"F2-47-rows": {"remark": "not json"}}) == []
    assert records_f2(WP, {"F2-47-rows": {"remark": json.dumps({"products": "oops"})}}) == []


def test_legacy_array_shape_of_f2_47_is_not_read_as_products():
    # 旧版 F2-47 是裸数组：本记录器只认 {products:[…]}（旧数组由前端 migrate 后重写成对象），数组 ⇒ 不记，不抛错
    assert records_f2(WP, _resp("F2-47-rows", [{"id": "x", "qty": 1, "bookCost": 1}])) == []


def test_prune_prefixes_cover_every_owned_item():
    prefixes = cvs.prune_prefixes(WP, "F2")
    assert set(prune_items()) == {p.split(":")[2] for p in prefixes}
    assert {f"{s}-rows" for s in DETAIL_SHEETS} <= set(prune_items())


@pytest.mark.parametrize("code", ["D1", "D2", "D3", "E1"])
def test_other_cycles_do_not_pick_up_f2_items(code):
    assert not any("F2-" in p for p in cvs.prune_prefixes(WP, code))
