"""D2 后端勾稽纯函数守卫（spec formula-center-subject-rollout 批 8 / R8）。

覆盖 :mod:`d2_extra_checks` 两条金额勾稽：
* ``d2.vs_d2_2``：D2-1 原值合计 ↔ D2-2 明细合计（前端权威 ``useD2CrossSheet.reconciliationDiff``，
  ``|diff| ≤ 0.01`` 为平）；
* ``d2.bad_debt_vs_d2_9``：D2-3 坏账准备 ↔ D2-9 单项 ECL 应计提（前端权威 ``eclVsBadDebtDiff``）。

三态：一致 / 不一致 / 一侧缺数不产出；``warn=False``；:func:`subject_checks` 委托
:mod:`d2_note_main` 的 ``d2.tb_gap`` 行为不变。输入是 checklist 快照 ``{条目: remark 原文}``
（与 tier_a ``entry_checks`` 的叠加层同形）。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import d2_extra_checks as ec


def _entries(detail: list[dict] | None, bd_individual: list[dict] | None,
             bd_aging: list[dict] | None, bd_customer: list[dict] | None,
             ecl: list[dict] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, rows in (("D2-detail-rows", detail), ("D2-bd-individual-rows", bd_individual),
                      ("D2-bd-aging-rows", bd_aging), ("D2-bd-customer-rows", bd_customer),
                      ("D2-ecl-single-rows", ecl)):
        if rows is not None:
            out[key] = json.dumps(rows, ensure_ascii=False)
    return out


def _detail(audited_b: int = 690) -> list[dict]:
    return [
        {"rowId": "a", "customerName": "甲", "creditRiskClassification": "单项计提",
         "currentUnadjusted": 300, "currentAje": 10, "priorAudited": 250, "currentAudited": 310},
        {"rowId": "b", "customerName": "乙", "creditRiskClassification": "账龄组合",
         "currentUnadjusted": audited_b, "priorAudited": 550, "currentAudited": audited_b},
    ]


def _bd_all() -> dict[str, list[dict]]:
    return {
        "D2-bd-individual-rows": [{"rowId": "fixed-individual", "isFixed": True, "priorAudited": 15,
                                   "currentAudited": 25}],
        "D2-bd-aging-rows": [{"rowId": "fixed-aging", "isFixed": True, "priorAudited": 25,
                              "currentAudited": 35}],
        "D2-bd-customer-rows": [{"rowId": "fixed-customer", "isFixed": True, "priorAudited": 0,
                                 "currentAudited": 0}],
    }


def _ecl(total: float = 60.0) -> list[dict]:
    # 两行合计 = total（shouldProvision 落库值）
    return [
        {"rowId": "e1", "debtorName": "甲", "auditedBalance": 100, "expectedLossRate": 0.3,
         "shouldProvision": total * 0.5, "actualBalance": 0, "difference": total * 0.5},
        {"rowId": "e2", "debtorName": "乙", "auditedBalance": 100, "expectedLossRate": 0.3,
         "shouldProvision": total * 0.5, "actualBalance": 0, "difference": total * 0.5},
    ]


# ── d2.vs_d2_2 ──────────────────────────────────────────────────────────────


def test_vs_d2_2_ok_when_detail_matches_adjudication():
    entries = _entries(_detail(), _bd_all()["D2-bd-individual-rows"], _bd_all()["D2-bd-aging-rows"],
                       _bd_all()["D2-bd-customer-rows"], None)
    check = ec.reconciliation_check(entries)
    assert check is not None
    assert check["check_id"] == "d2.vs_d2_2" and check["warn"] is False
    assert check["ok"] is True and check["diff"] == 0.0
    assert "一致" in check["message"]


def test_vs_d2_2_not_produced_without_detail_rows():
    entries = _entries(None, _bd_all()["D2-bd-individual-rows"], _bd_all()["D2-bd-aging-rows"],
                       _bd_all()["D2-bd-customer-rows"], None)
    assert ec.reconciliation_check(entries) is None
    assert ec.reconciliation_check(_entries([], None, None, None, None)) is None


def test_vs_d2_2_not_produced_when_model_incomplete():
    # 有未分类行且金额超容差 ⇒ gap_reason 非 None ⇒ 不产出（页面差异提示建立在不全合计上，不报「不平」误导）
    detail = _detail()
    detail[1]["creditRiskClassification"] = ""  # 未填信用风险组合方式，700（改 690）金额进不了分类
    entries = _entries(detail, _bd_all()["D2-bd-individual-rows"], _bd_all()["D2-bd-aging-rows"],
                       _bd_all()["D2-bd-customer-rows"], None)
    assert ec.reconciliation_check(entries) is None


# ── d2.bad_debt_vs_d2_9 ─────────────────────────────────────────────────────


def test_bad_debt_vs_ecl_ok():
    bd = _bd_all()
    entries = _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                       bd["D2-bd-customer-rows"], _ecl(60.0))
    check = ec.bad_debt_vs_ecl_check(entries)
    assert check is not None
    assert check["check_id"] == "d2.bad_debt_vs_d2_9" and check["warn"] is False
    assert check["ok"] is True and check["diff"] == 0.0


def test_bad_debt_vs_ecl_diff():
    bd = _bd_all()
    entries = _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                       bd["D2-bd-customer-rows"], _ecl(50.0))  # 50 − 60 = −10
    check = ec.bad_debt_vs_ecl_check(entries)
    assert check is not None
    assert check["ok"] is False and check["diff"] == -10.0
    assert "差 -10.00" in check["message"]


@pytest.mark.parametrize("ecl", [None, []])
def test_bad_debt_vs_ecl_not_produced_without_ecl_rows(ecl):
    bd = _bd_all()
    entries = _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                       bd["D2-bd-customer-rows"], ecl)
    assert ec.bad_debt_vs_ecl_check(entries) is None


def test_bad_debt_vs_ecl_not_produced_without_fixed_row():
    bd = _bd_all()
    entries = _entries(_detail(), [{"rowId": "sub", "isFixed": False, "currentAudited": 25}],
                       bd["D2-bd-aging-rows"], bd["D2-bd-customer-rows"], _ecl(60.0))
    assert ec.bad_debt_vs_ecl_check(entries) is None


# ── d2.adjustment_balance ───────────────────────────────────────────────────


def _adj_rows(debit: float, credit: float) -> list[dict]:
    return [{"rowId": "j1", "entryType": "AJE", "debitAmount": debit, "creditAmount": credit}]


def test_adjustment_balance_ok_when_balanced():
    entries = {"D2-entry-rows": json.dumps(_adj_rows(100.0, 100.0))}
    check = ec.adjustment_balance_check(entries)
    assert check is not None
    assert check["check_id"] == "d2.adjustment_balance" and check["warn"] is False
    assert check["ok"] is True and check["diff"] == 0.0
    assert "借贷平衡" in check["message"]


def test_adjustment_balance_diff():
    entries = {"D2-entry-rows": json.dumps(_adj_rows(100.0, 90.0))}
    check = ec.adjustment_balance_check(entries)
    assert check is not None
    assert check["ok"] is False and check["diff"] == 10.0
    assert "借贷不平" in check["message"]


@pytest.mark.parametrize("rows", [None, []])
def test_adjustment_balance_not_produced_without_rows(rows):
    entries = {} if rows is None else {"D2-entry-rows": json.dumps(rows)}
    assert ec.adjustment_balance_check(entries) is None


def test_adjustment_balance_tolerance_strict_below():
    """容差 0.005 严格小于为平（同 D4-4 / 前端 BALANCE_TOLERANCE）。

    浮点事实：100 − 100.005 双精度差 < 字面量 0.005（同 D4 先例），边界用例用 0.01。
    """
    check = ec.adjustment_balance_check({"D2-entry-rows": json.dumps(_adj_rows(100.0, 99.995))})
    assert check["ok"] is True  # diff 双精度 0.004999…5 < 0.005 ⇒ 平（前端 JS 同口径）
    check = ec.adjustment_balance_check({"D2-entry-rows": json.dumps(_adj_rows(100.0, 99.99))})
    assert check["ok"] is False  # 0.01 > 0.005


# ── subject_checks 组装 ─────────────────────────────────────────────────────


def test_subject_checks_delegates_tb_gap_and_appends_extra():
    bd = _bd_all()
    entries = _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                       bd["D2-bd-customer-rows"], _ecl(60.0))
    entries["D2-entry-rows"] = json.dumps(_adj_rows(100.0, 100.0))
    ids = [c["check_id"] for c in ec.subject_checks(entries, None)]
    assert set(ids) == {"d2.vs_d2_2", "d2.bad_debt_vs_d2_9", "d2.adjustment_balance"}  # 无试算表行 ⇒ tb_gap 不产出
    assert all(c["warn"] is False for c in ec.subject_checks(entries, None))


def test_subject_checks_tb_gap_unchanged_with_rows():
    from tests.formula_hub.test_d2_push_note import _reconciled, _seed_d2  # noqa: F401  夹具模块可导入
    from tests.formula_hub.test_d2_value_bindings import RECONCILED, _rows, _tb

    got = ec.subject_checks(RECONCILED, _rows(_tb()))
    tb_gap = [c for c in got if c["check_id"] == "d2.tb_gap"]
    assert len(tb_gap) == 1 and tb_gap[0]["ok"] is True


# ── 变异反证 ────────────────────────────────────────────────────────────────


def test_mutation_tolerance_strictness_detected():
    """容差钉死：|diff| = 0.01 为平、0.02 不平（前端 Math.abs(diff) <= 0.01）。

    不用 0.011：diff 先 round 到分（0.011 → 0.01），双精度下 round(0.011,2) 可能得 0.01 ⇒ 仍是平；
    0.02 round 后仍 0.02，边界明确。
    """
    bd = _bd_all()
    ecl = _ecl(60.01)  # 60.01 − 60 = 0.01 ⇒ 平
    check = ec.bad_debt_vs_ecl_check(
        _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                 bd["D2-bd-customer-rows"], ecl))
    assert check["ok"] is True
    ecl = _ecl(60.02)  # 0.02 ⇒ 不平
    check = ec.bad_debt_vs_ecl_check(
        _entries(_detail(), bd["D2-bd-individual-rows"], bd["D2-bd-aging-rows"],
                 bd["D2-bd-customer-rows"], ecl))
    assert check["ok"] is False


def test_mutation_check_ids_pinned():
    assert ec.EXTRA_CHECK_IDS == ("d2.vs_d2_2", "d2.bad_debt_vs_d2_9", "d2.adjustment_balance")
    assert ec.CHECK_VS_D2_2 == "d2.vs_d2_2" and ec.CHECK_BAD_DEBT_VS_ECL == "d2.bad_debt_vs_d2_9"
    assert ec.CHECK_ADJUSTMENT_BALANCE == "d2.adjustment_balance"


def test_check_bindings_bidirectional_and_realtime_disjoint():
    """CHECK_BINDINGS 的值必须全在 EXTRA_CHECK_IDS，且既有勾稽的元数据 id 不留 REALTIME（同 D4/D5/D6 先例）。"""
    from app.services.formula_hub.d2_value_bindings import SUBJECT_BINDINGS

    for meta_id, check_id in SUBJECT_BINDINGS.check_bindings.items():
        assert check_id in ec.EXTRA_CHECK_IDS or check_id == "d2.tb_gap", f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        if check_id in ec.EXTRA_CHECK_IDS:
            assert meta_id not in SUBJECT_BINDINGS.realtime, f"{meta_id} 既有勾稽又留 REALTIME"