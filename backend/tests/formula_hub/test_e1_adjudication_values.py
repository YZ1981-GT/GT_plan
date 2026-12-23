"""E1-1 审定表行级值来源（spec e1-value-coverage-and-crosscheck R1/R4）。

口径真源是前端 ``useE1Adjudication.ts`` / ``useE1FormulaEngine.ts`` / ``e1AdjustmentFor.ts``，
本测试逐条钉死复刻结果，任何「顺手简化」都会被打红。
"""

from __future__ import annotations

import json

import pytest

from app.services.formula_hub import e1_adjudication_values as m

WP = "wp-e1"


def _resp(**pairs: object) -> dict[str, dict[str, object]]:
    """{item_id: {remark}}；值一律进 remark 列（E1 域 conclusion 全空，实库现扫）。"""
    return {key: {"remark": None if value is None else str(value), "conclusion": None}
            for key, value in pairs.items()}


def _by_field(records: list, row: str) -> dict[str, float]:
    prefix = f"wp:{WP}:{m.ADJ_ITEM}:{row}:"
    return {key.removeprefix(prefix): value for key, value, *_rest in records if key.startswith(prefix)}


# ── 宁缺勿造 ────────────────────────────────────────────────────────────────
def test_no_responses_yields_nothing() -> None:
    assert m.adjudication_records(WP, {}) == []
    assert m.audited_by_code({}) is None


def test_row_without_any_input_key_is_skipped() -> None:
    """只有现金有数据 ⇒ 只出现金行与合计行，其余行不得捏造 0。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 100,
        "E1-cash-detail-total-unaudited": 150,
    }))
    rows = {key.split(":")[3] for key, *_rest in records}
    assert rows == {"cash", "total"}


def test_blank_remark_counts_as_absent() -> None:
    """空串 / 空白 remark 不算有值（否则整行会被当成「有数据」记一堆 0）。"""
    assert m.adjudication_records(WP, _resp(**{"E1-cash-detail-total-unaudited": "   "})) == []


# ── 未审数来源（逐 itemKey 的 switch 分支）────────────────────────────────────
@pytest.mark.parametrize(("item_key", "opening_key", "ending_key"), [
    ("cash", "E1-cash-detail-opening-unaudited", "E1-cash-detail-total-unaudited"),
    ("bank_principal", "E1-bank-detail-principal-opening-unaudited",
     "E1-bank-detail-principal-total-unaudited"),
    ("finance_co", "E1-bank-detail-finance-opening-unaudited", "E1-bank-detail-finance-total-unaudited"),
    ("bank_institution", "E1-bank-detail-institution-opening-unaudited",
     "E1-bank-detail-institution-total-unaudited"),
    ("other_mf", "E1-bank-detail-other-opening-unaudited", "E1-bank-detail-other-total-unaudited"),
    ("digital", "E1-digital-opening-unaudited", "E1-digital-total-unaudited"),
])
def test_unaudited_source_keys_per_item(item_key: str, opening_key: str, ending_key: str) -> None:
    values = _by_field(m.adjudication_records(WP, _resp(**{opening_key: 11, ending_key: 29})), item_key)
    assert values["openingUnadjusted"] == 11
    assert values["endingUnadjusted"] == 29


def test_manual_row_falls_back_to_adj_unadj_keys() -> None:
    """``overseas`` 等手工补充行走 ``E1-adj-{itemKey}-{period}-unadj``（buildRow 的 default 分支）。"""
    values = _by_field(m.adjudication_records(WP, _resp(**{
        "E1-adj-overseas-opening-unadj": 7, "E1-adj-overseas-ending-unadj": 13,
    })), "overseas")
    assert (values["openingUnadjusted"], values["endingUnadjusted"]) == (7, 13)


# ── 账项调整：本地 + 大厅，相加不替换 ────────────────────────────────────────
def test_adjustment_adds_local_and_hall() -> None:
    values = _by_field(m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-total-unaudited": 1000,
        "E1-adjustment-by-item-cash-ending": 30,
        "E1-hall-adj-cash-ending": 70,
    })), "cash")
    # 🔴 相加 = 100；若实现改成「大厅替换本地」会得 70，被本断言打红
    assert values["endingAdjustment"] == 100
    assert values["endingAudited"] == 1100


def test_hall_adjustment_only_for_ending_period() -> None:
    """大厅只进期末 —— 期初调整不得把 ``E1-hall-adj-*-ending`` 算进去。"""
    values = _by_field(m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 500,
        "E1-adjustment-by-item-cash-opening": 20,
        "E1-hall-adj-cash-ending": 999,
    })), "cash")
    assert values["openingAdjustment"] == 20
    assert values["openingAudited"] == 520


def test_hall_adjustment_only_for_three_item_keys() -> None:
    """大厅只进 cash / bank_principal / other_mf 三行；其余行即使有键也不算。"""
    values = _by_field(m.adjudication_records(WP, _resp(**{
        "E1-bank-detail-finance-total-unaudited": 400,
        "E1-hall-adj-finance_co-ending": 888,
    })), "finance_co")
    assert values["endingAdjustment"] == 0
    assert values["endingAudited"] == 400


# ── 应计利息小计 ────────────────────────────────────────────────────────────
def test_accrued_total_sums_four_children_from_rows() -> None:
    rows = json.dumps([
        {"category": "finance", "accruedRmb": 10}, {"category": "bank", "accruedRmb": 20},
        {"category": "other", "accruedRmb": 30}, {"category": "digital", "accruedRmb": 40},
        {"category": "bank", "accruedRmb": 5},
    ])
    records = m.adjudication_records(WP, _resp(**{"E1-accrued-interest-rows": rows}))
    assert _by_field(records, "accrued_bank")["endingUnadjusted"] == 25
    assert _by_field(records, "accrued_interest")["endingUnadjusted"] == 105


def test_accrued_row_without_category_defaults_to_bank() -> None:
    """前端 ``String(row.category || 'bank')`` —— 缺 category 归银行机构。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-accrued-interest-rows": json.dumps([{"accruedRmb": 8}]),
    }))
    assert _by_field(records, "accrued_bank")["endingUnadjusted"] == 8


def test_accrued_falls_back_to_scalar_keys_when_rows_empty() -> None:
    """行数组为空 ⇒ 回落 ``E1-adj-{itemKey}-ending-unadj``。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-accrued-interest-rows": "[]",
        "E1-adj-accrued_bank-ending-unadj": 60,
    }))
    assert _by_field(records, "accrued_bank")["endingUnadjusted"] == 60


def test_accrued_total_opening_legacy_fallback_when_all_children_zero() -> None:
    """四子项期初全零 ⇒ 用旧版单键 ``E1-adj-accrued_interest-opening-unadj``。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-adj-accrued_interest-opening-unadj": 42,
        "E1-accrued-interest-rows": json.dumps([{"category": "bank", "accruedRmb": 1}]),
    }))
    assert _by_field(records, "accrued_interest")["openingUnadjusted"] == 42


def test_accrued_total_prefers_children_when_any_opening_nonzero() -> None:
    records = m.adjudication_records(WP, _resp(**{
        "E1-adj-accrued_interest-opening-unadj": 42,
        "E1-adj-accrued_bank-opening-unadj": 5,
        "E1-adj-accrued_other-opening-unadj": 3,
    }))
    assert _by_field(records, "accrued_interest")["openingUnadjusted"] == 8


def test_accrued_total_adjustment_sums_children_not_itself() -> None:
    """小计行的调整严格汇总四子项，不读自己的 ``E1-adjustment-by-item-accrued_interest-*``。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-accrued-interest-rows": json.dumps([{"category": "bank", "accruedRmb": 100}]),
        "E1-adjustment-by-item-accrued_bank-ending": 11,
        "E1-adjustment-by-item-accrued_other-ending": 4,
        "E1-adjustment-by-item-accrued_interest-ending": 777,
    }))
    assert _by_field(records, "accrued_interest")["endingAdjustment"] == 15


# ── 合计行 ──────────────────────────────────────────────────────────────────
def test_total_excludes_sub_items() -> None:
    """🔴 finance_co / bank_institution / 应计四子项 / overseas 是「其中」子项，不计入合计。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-total-unaudited": 100,
        "E1-bank-detail-principal-total-unaudited": 1000,
        "E1-bank-detail-finance-total-unaudited": 400,       # bank_principal 的其中项
        "E1-bank-detail-institution-total-unaudited": 600,   # 同上
        "E1-bank-detail-other-total-unaudited": 50,
        "E1-adj-overseas-ending-unadj": 9999,
    }))
    # 100 + 1000 + 50 = 1150（digital / accrued_interest 无数据不入行 ⇒ 不参与）
    assert _by_field(records, "total")["endingAudited"] == 1150


def test_total_change_rate_is_recomputed_not_summed() -> None:
    """合计的变动率对汇总后的期初期末再算，不是各行变动率相加。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 100, "E1-cash-detail-total-unaudited": 150,
        "E1-bank-detail-principal-opening-unaudited": 900,
        "E1-bank-detail-principal-total-unaudited": 950,
    }))
    total = _by_field(records, "total")
    assert total["openingAudited"] == 1000
    assert total["endingAudited"] == 1100
    assert total["changeAmount"] == 100
    assert total["changeRate"] == pytest.approx(0.1)  # 各行相加会是 0.5+0.0556 ⇒ 被打红


# ── 变动率五种边界（E1 专属，禁套用其他科目）────────────────────────────────
def test_change_rate_normal_is_ratio_not_percent() -> None:
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 1000, "E1-cash-detail-total-unaudited": 1200,
    }))
    assert _by_field(records, "cash")["changeRate"] == pytest.approx(0.2)


def test_change_rate_both_zero_is_zero() -> None:
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 0, "E1-cash-detail-total-unaudited": 0,
    }))
    assert _by_field(records, "cash")["changeRate"] == 0


def test_change_rate_from_nothing_to_positive_is_one() -> None:
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 0, "E1-cash-detail-total-unaudited": 500,
    }))
    assert _by_field(records, "cash")["changeRate"] == 1


def test_change_rate_opening_zero_ending_negative_is_not_recorded() -> None:
    """前端返回空串 ⇒ 宁缺勿造不记该字段（记 0 会被当成「无变动」误导审计师）。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 0, "E1-cash-detail-total-unaudited": -500,
    }))
    values = _by_field(records, "cash")
    assert "changeRate" not in values
    assert values["changeAmount"] == -500  # 变动额照常记


def test_change_rate_negative_opening_divides_without_abs() -> None:
    """E1 直除不取绝对值（K1 取绝对值 —— 不得串口径）。"""
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": -200, "E1-cash-detail-total-unaudited": 100,
    }))
    assert _by_field(records, "cash")["changeRate"] == pytest.approx(-1.5)


# ── 科目码汇总（R4 勾稽左值）────────────────────────────────────────────────
def test_audited_by_code_1002_takes_principal_only() -> None:
    """🔴 1002 只取 bank_principal；加上 finance_co / bank_institution 会重复计量。"""
    codes = m.audited_by_code(_resp(**{
        "E1-cash-detail-total-unaudited": 100,
        "E1-bank-detail-principal-total-unaudited": 1000,
        "E1-bank-detail-finance-total-unaudited": 400,
        "E1-bank-detail-institution-total-unaudited": 600,
        "E1-bank-detail-other-total-unaudited": 50,
        "E1-digital-total-unaudited": 25,
    }))
    assert codes == {"1001": 100, "1002": 1000, "1012": 75}


def test_audited_by_code_without_detail_rows_is_none() -> None:
    """只有「其中」子项有数据 ⇒ 三码行都没有 ⇒ None（勾稽判 not_executed）。"""
    assert m.audited_by_code(_resp(**{"E1-bank-detail-finance-total-unaudited": 400})) is None


def test_audited_by_code_matches_push_layer() -> None:
    """本模块的科目码映射与推送层 ``e1_calc.adjudicated_total``（已与前端对拍）逐码一致，防两边各改各的。"""
    from app.services.formula_push.bindings import e1_calc

    pairs = {
        "E1-cash-detail-total-unaudited": 100, "E1-adjustment-by-item-cash-ending": 7,
        "E1-hall-adj-cash-ending": 3,
        "E1-bank-detail-principal-total-unaudited": 1000, "E1-hall-adj-bank_principal-ending": -20,
        "E1-bank-detail-finance-total-unaudited": 400,
        "E1-bank-detail-other-total-unaudited": 50, "E1-adjustment-by-item-other_mf-ending": 5,
        "E1-digital-total-unaudited": 25,
    }
    flat = {key: str(value) for key, value in pairs.items()}
    expected = {code: e1_calc.adjudicated_total(flat, code, "ending") for code in ("1001", "1002", "1012")}
    assert m.audited_by_code(_resp(**pairs)) == expected == {"1001": 110, "1002": 980, "1012": 80}


# ── 记录形态 ────────────────────────────────────────────────────────────────
def test_record_shape_and_labels() -> None:
    records = m.adjudication_records(WP, _resp(**{
        "E1-cash-detail-opening-unaudited": 100, "E1-cash-detail-total-unaudited": 150,
        "E1-hall-adj-cash-ending": 10,
    }))
    row = next(r for r in records if r[0].endswith(":cash:endingAudited"))
    key, value, parts, label, rule = row
    assert key == f"wp:{WP}:{m.ADJ_ITEM}:cash:endingAudited"
    assert value == 160
    assert label == "E1-1 审定表 · 库存现金 · 期末审定数"
    assert rule == "期末未审数 + 期末账项调整"
    assert {p["value"] for p in parts} == {150.0, 10.0}  # 只拼有值的输入分量


def test_prune_items_covers_written_prefix() -> None:
    assert m.prune_items() == [m.ADJ_ITEM]
