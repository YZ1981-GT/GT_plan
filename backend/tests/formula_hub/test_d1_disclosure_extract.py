"""D1 披露表子表从 D1 底稿取数（spec formula-hub-data-chain-closure R6）。

- 各子表口径逐值断言（含宁缺勿造：来源没数据不写）；
- 夹具 ``fixtures/d1_disclosure_extract_contract.json`` 由本文件生成（``UPDATE_D1_DISC_CONTRACT=1``），前端
  ``d1DisclosureExtractContract.spec.ts`` 用它跑真 ``useD1Disclosure`` + ``buildD1SyncPayload``：后端写出的
  ``D1-disc-*`` 前端认得、能推到附注。改任一侧形态，另一侧必红。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.services.formula_hub import d1_disclosure_extract as dx

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d1_disclosure_extract_contract.json"


def _r(value) -> dict:
    return {"remark": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), "conclusion": None}


SOURCES = {
    "D1-cat-rows": _r([
        {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 800, "currentIncrease": 500,
         "currentDecrease": 300, "currentAje": 0, "currentRje": 0},
        {"rowId": "fixed-commercial", "category": "商业承兑汇票", "priorUnadjusted": 200, "currentIncrease": 100,
         "currentDecrease": 0},
    ]),
    "D1-pledge-rows": _r([
        {"id": "p1", "noteType": "银行承兑汇票", "noteAmount": 300, "pledgeAmount": 300},
        {"id": "p2", "noteType": "银行承兑汇票", "noteAmount": 100, "pledgeAmount": 50},
        {"id": "p3", "noteType": "商业承兑汇票", "noteAmount": 40, "pledgeAmount": 40},
        {"id": "p4", "noteType": "财务公司承兑汇票", "pledgeAmount": 7},
    ]),
    "D1-endorse-discount-rows": _r([
        {"rowId": "d1", "noteType": "银行承兑汇票", "billAmount": 120, "discountAmount": 118, "isDerecognized": "是"},
    ]),
    "D1-endorse-transfer-rows": _r([
        {"rowId": "t1", "noteType": "银行承兑汇票", "billAmount": 60, "isDerecognized": "否"},
        {"rowId": "t2", "noteType": "商业承兑汇票", "billAmount": 25, "isDerecognized": ""},
    ]),
    "D1-memo-rows": _r({"bankRows": [{"rowId": "m1", "noteType": "银行承兑汇票", "isOverdue": "否",
                                      "overdueTransferAmount": 4}],
                        "commercialRows": [{"rowId": "m2", "noteType": "商业承兑汇票", "isOverdue": "是",
                                            "overdueTransferAmount": 9}]}),
    "D1-bd-individual-rows": _r([{"rowId": "fixed-individual", "category": "individual", "label": "按单项计提",
                                  "isSubRow": False}]),
    # 「按票据种类小计」由 D1-4 明细行按票据种类求和（不再单独录入）：组合行选了商业承兑汇票
    "D1-bd-portfolio-rows": _r([{"rowId": "fixed-portfolio", "category": "portfolio", "label": "按组合计提",
                                 "noteType": "商业承兑汇票", "isSubRow": False, "priorUnadjusted": 10, "priorAje": 2, "currentProvision": 8,
                                 "currentRecovery": 1, "currentReversal": 0.5, "currentWriteOff": 1.5,
                                 "currentOther": 0, "currentAje": 0, "currentRje": 0}]),
    "D1-writeoff-reversal-rows": _r([{"id": "rv1", "unitName": "甲公司", "reason": "收回欠款", "recoveryMethod": "银行转账",
                                      "originalBasis": "单项评估", "reversalAmount": 1.5, "priorProvisionAmount": 3}]),
    "D1-writeoff-writeoff-rows": _r([{"id": "wo1", "unitName": "乙公司", "noteNature": "商业承兑汇票",
                                      "writeoffAmount": 1.5, "writeoffReason": "破产清算", "writeoffProcedure": "董事会审批",
                                      "isRelatedPartyGenerated": "否"}]),
}


def _without_note_type(responses=SOURCES) -> dict:
    """D1-4 组合行去掉票据种类：D1-2 有两类有余额 ⇒ 该行无法归类、不计入按票据种类小计。"""
    rows = json.loads(responses["D1-bd-portfolio-rows"]["remark"])
    return {**responses, "D1-bd-portfolio-rows": _r([{k: v for k, v in r.items() if k != "noteType"} for r in rows])}


def _value(table: str, variant: str = "soe", responses=SOURCES):
    value, reason = dx.disclosure_value(table, responses, variant)
    return (json.loads(value) if value is not None and table != "writeoff-amount" else value), reason


def test_pledged_groups_by_note_type_with_dynamic_rows():
    rows, _ = _value("pledged-rows")
    assert [(r["category"], r["pledgedAmount"], r["isFixed"]) for r in rows] == [
        ("银行承兑票据", 350, True), ("商业承兑票据", 40, True), ("财务公司承兑汇票", 7, False)]


def test_endorsed_splits_by_derecognition():
    rows, _ = _value("endorsed-rows")
    assert [(r["category"], r["derecognizedAmount"], r["notDerecognizedAmount"]) for r in rows] == [
        ("银行承兑票据", 120, 60), ("商业承兑票据", 0, 25)]


def test_transfer_only_overdue_rows():
    rows, _ = _value("transfer-rows")
    assert [(r["category"], r["transferAmount"]) for r in rows] == [("商业承兑票据", 9)]


def test_movement_ends_at_d14_audited_and_soe_split():
    rows, _ = _value("movement-rows")
    assert [r["rowId"] for r in rows] == ["mv-individual", "mv-portfolio", "mv-total"]
    total = rows[2]
    # 期初审定 12；期末 = 期初未审 10 + 8 − 1 − 0.5 − 1.5 = 15（= 审定表坏账商承 15）；期初调整 2 进「其他」
    assert (total["priorBalance"], total["provision"], total["reversal"], total["writeOff"], total["endBalance"]) == (
        12, 8, 1.5, 1.5, 15)
    assert total["other"] == 2
    listed, _ = _value("movement-rows", "listed")
    assert [r["rowId"] for r in listed] == ["mv-total"] and listed[0]["endBalance"] == 15


def test_movement_folds_current_adjustments_into_provision():
    """D1-4 本期 AJE / RJE 并入「本期计提」，期末 = D1-4 期末审定。"""
    responses = {"D1-bd-portfolio-rows": _r([{"rowId": "fixed-portfolio", "priorUnadjusted": 10,
                                              "currentProvision": 8, "currentAje": 2, "currentRje": -1}])}
    rows, _ = _value("movement-rows", "listed", responses)
    assert (rows[0]["provision"], rows[0]["endBalance"], rows[0]["other"]) == (9, 19, 0)


def test_class_rows_from_adjudication_when_all_portfolio():
    end, _ = _value("class-end-rows")
    assert [(r["rowId"], r["balance"], r["provision"]) for r in end] == [
        ("class-end-individual", 0, 0), ("class-end-portfolio-bank", 1000, 0),
        ("class-end-portfolio-commercial", 300, 15)]
    prior, _ = _value("class-prior-rows")
    assert [r["balance"] for r in prior] == [0, 800, 200]


def test_class_rows_skip_when_individual_provision_exists():
    responses = {**SOURCES, "D1-ecl-individual-rows": _r([{"id": "e1", "debtor": "丙", "balance": 50,
                                                           "actualProvision": 5}])}
    value, reason = dx.disclosure_value("class-end-rows", responses, "soe")
    assert value is None and "单项计提" in reason
    rows, _ = _value("individual-end-rows", responses=responses)
    assert rows == [{"rowId": "ind-auto-e1", "rowType": "dynamic", "name": "丙", "isFixed": False, "balance": 50,
                     "provision": 5, "lossRate": 0.1, "basis": ""}]


def test_class_rows_skip_when_detail_rows_unclassified():
    """D1-4 明细行归不到票据种类 ⇒ 按票据种类小计 ≠ D1-4 合计 ⇒ 分类表不写，原因点名没有票据种类的行。"""
    responses = _without_note_type()
    value, reason = dx.disclosure_value("class-end-rows", responses, "soe")
    assert value is None and "按票据种类小计" in reason and "15.00" in reason and "按组合计提" in reason
    assert dx.provision_gap(SOURCES) is None


def test_note_type_inferred_from_label_or_single_category():
    """票据种类：明确选择 > 行名含种类 > D1-2 只有一类有余额；都不满足才算未归类。"""
    by_label = _without_note_type()
    rows = json.loads(by_label["D1-bd-portfolio-rows"]["remark"])
    rows[0]["label"] = "商业承兑汇票组合"
    by_label = {**by_label, "D1-bd-portfolio-rows": _r(rows)}
    assert dx.provision_gap(by_label) is None
    only_commercial = {**_without_note_type(), "D1-cat-rows": _r([
        {"rowId": "fixed-commercial", "category": "商业承兑汇票", "priorUnadjusted": 200, "currentIncrease": 100}])}
    assert dx.provision_gap(only_commercial) is None
    explicit_unknown = {**SOURCES, "D1-bd-portfolio-rows": _r([{**rows[0], "noteType": "信用证"}])}
    gap = dx.provision_gap(explicit_unknown)
    assert gap and "没有票据种类" in gap and "15.00" in gap


def test_class_rows_add_one_row_per_actual_note_type():
    """D1-2 出现银承 / 商承以外的票据（信用证等）⇒ 分类表按实际种类加一行「按组合计提-{种类}」，不再整表不取数。"""
    cat = json.loads(SOURCES["D1-cat-rows"]["remark"])
    responses = {**SOURCES, "D1-cat-rows": _r(cat + [{"rowId": "dynamic-x", "category": "信用证", "priorUnadjusted": 5}])}
    value, reason = dx.disclosure_value("class-end-rows", responses, "soe")
    assert reason is None
    rows = json.loads(value)
    assert [r["label"] for r in rows] == [
        "按单项计提", "按组合计提-银行承兑汇票", "按组合计提-商业承兑汇票", "按组合计提-信用证"]
    lc = rows[-1]
    assert (lc["rowType"], lc["isFixed"], lc["balance"]) == ("dynamic", False, 5)
    assert rows[1]["balance"] == 1000 and rows[2]["balance"] == 300 and rows[2]["provision"] == 15


def test_reversal_and_writeoff_tables():
    soe, _ = _value("reversal-rows")
    assert soe[0]["reversalReason"] == "收回欠款、银行转账" and soe[0]["cumulativeProvision"] == 3
    listed, _ = _value("reversal-rows", "listed")
    assert (listed[0]["reversalReason"], listed[0]["originalMethod"], listed[0]["reversalBasis"]) == (
        "收回欠款", "银行转账", "单项评估")
    rows, _ = _value("writeoff-rows")
    assert (rows[0]["companyName"], rows[0]["noteType"], rows[0]["amount"], rows[0]["relatedPartyFlag"]) == (
        "乙公司", "商业承兑汇票", 1.5, "否")
    assert _value("writeoff-amount")[0] == "1.5"


@pytest.mark.parametrize("table", list(dx.TABLES))
def test_no_source_data_writes_nothing(table):
    value, reason = dx.disclosure_value(table, {}, "soe")
    assert value is None and reason


def test_binding_warns_when_detail_rows_unclassified():
    """D1-4 有坏账而明细行归不到票据种类 ⇒ 推送告警（附注主表坏账会与试算表对不上）。"""
    from app.services.formula_push.bindings.tier_a import binding_for

    entries = {k: v["remark"] for k, v in SOURCES.items()}
    (prior,) = binding_for("D1").entry_warnings(entries)  # SOURCES 的 D1-4 期初有 AJE 2
    assert "期初调整合计 2.00" in prior and "其他" in prior
    entries = {k: v["remark"] for k, v in _without_note_type().items()}
    warning, prior_again = binding_for("D1").entry_warnings(entries)
    assert "按票据种类小计" in warning and "15.00" in warning and prior_again == prior
    assert "请在 D1-4 明细行选择票据种类" in warning
    assert binding_for("D2").entry_warnings(entries) == []


def test_disclosure_warnings_writeoff_mismatch_and_clean():
    """D1-4 本期核销 ≠ D1-16 核销区合计 ⇒ 提示（披露核销金额取 D1-4）；对得上、无期初调整 ⇒ 无提示。"""
    portfolio = json.loads(SOURCES["D1-bd-portfolio-rows"]["remark"])
    clean = {**SOURCES, "D1-bd-portfolio-rows": _r([{**portfolio[0], "priorAje": 0}])}
    assert dx.disclosure_warnings(clean) == []
    mismatch = {**clean, "D1-writeoff-writeoff-rows": _r([{"id": "wo1", "unitName": "乙", "writeoffAmount": 4}])}
    (warning,) = dx.disclosure_warnings(mismatch)
    assert "D1-4 本期核销 1.50" in warning and "D1-16 核销区合计 4.00" in warning


def test_prior_adjustment_check_message_by_outcome():
    """期初调整勾稽：一致时说明是平实口吻（只进运行记录）；不一致时说明逐字是告警文字（对外契约）。"""
    portfolio = json.loads(SOURCES["D1-bd-portfolio-rows"]["remark"])
    clean = {**SOURCES, "D1-bd-portfolio-rows": _r([{**portfolio[0], "priorAje": 0}])}

    def prior_check(responses):
        return next(c for c in dx.disclosure_checks(responses) if c["check_id"] == dx.CHECK_PRIOR_ADJUSTMENT)

    ok = prior_check(clean)
    assert ok["ok"] is True and ok["message"] == "D1-4 期初调整合计 0.00，没有需要并入「其他」的期初调整"
    bad = prior_check(SOURCES)  # SOURCES 的 D1-4 期初有 AJE 2
    assert bad["ok"] is False
    assert bad["message"] == "D1-4 期初调整合计 2.00 不滚入期末，坏账准备变动表把它并入「其他」，请核对"


def test_binding_apply_skips_semantically_equal_value():
    """「采用公式值」等强制写入时，库里值与推送值语义相同（键序 / 数值写法不同）不重写。"""
    from app.services.formula_push.bindings import WorkpaperTarget
    from app.services.formula_push.bindings.tier_a import binding_for

    value = dx.canonical([{"a": 2, "b": 1}])
    target = WorkpaperTarget(rule_id="D1.disc.soe.pledged", policy="editable", addr_id="x",
                             item_id="D1-disc-soe-pledged-rows", formula_value=value, current_value=None)
    entries = {"D1-disc-soe-pledged-rows": '[{"b":1.0,"a":2}]'}
    assert binding_for("D1").apply(entries, target, value) is False
    assert entries["D1-disc-soe-pledged-rows"] == '[{"b":1.0,"a":2}]'
    entries["D1-disc-soe-pledged-rows"] = '[{"a":3}]'
    assert binding_for("D1").apply(entries, target, value) is True and entries["D1-disc-soe-pledged-rows"] == value


def test_canonical_ignores_key_order_and_number_form():
    assert dx.canonical_current("pledged-rows", '[{"b":1.0,"a":2}]') == dx.canonical([{"a": 2, "b": 1}])
    assert dx.canonical_current("writeoff-amount", "3") == "3"


def _contract() -> dict:
    return {
        "_comment": "pytest tests/formula_hub/test_d1_disclosure_extract.py 生成（UPDATE_D1_DISC_CONTRACT=1）；"
                    "vitest d1DisclosureExtractContract.spec.ts 用它跑真 useD1Disclosure + buildD1SyncPayload",
        "responses": {k: v["remark"] for k, v in SOURCES.items()},
        "extracted": {variant: {dx.disc_key(variant, t): dx.disclosure_value(t, SOURCES, variant)[0]
                                for t in dx.TABLES} for variant in dx.VARIANTS},
    }


def test_contract_fixture_is_current():
    fresh = _contract()
    if os.environ.get("UPDATE_D1_DISC_CONTRACT") == "1":
        FIXTURE.write_text(json.dumps(fresh, ensure_ascii=False, indent=2) + "\n", "utf-8")
    assert json.loads(FIXTURE.read_text("utf-8")) == fresh
