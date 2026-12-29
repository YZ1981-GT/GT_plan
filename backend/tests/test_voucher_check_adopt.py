"""采纳核对建议（spec voucher-evidence-recognition-ai 任务 6，R3.4–R3.6）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.services.voucher_check_adopt import adopt_payload
from app.services.voucher_check_criteria import (
    adopt_suggestions,
    adopted_without_opening,
    count_adopted_without_opening,
    mark_attachment_opened,
)
from app.services.voucher_identity import VoucherKey, line_fingerprint
from app.services.voucher_sampling_ledger import Place, assemble, collect_places
from app.services.voucher_sampling_ledger_rows import row_facts

AT = "2026-01-01T00:00:00+00:00"
ADOPT = "2026-02-01T08:00:00+00:00"
YES_BASIS = {
    "has_attachment": True,
    "recognized": {"voucherDate": "2025-06-01", "amounts": ["100.00"]},
    "compare_complete": True,
}


def _suggestion(verdict: str, why: str = "有审批人") -> dict:
    return {"v": verdict, "why": why, "at": AT}


def _row(ai: dict) -> dict:
    return {
        "approvalOk": "",
        "checks": [False, False, False, False, False],
        "checkItems": [False, False, False, False, False],
        "checksObj": {"check1": False, "check2": False},
        "conclusion": "待核实",
        "_gt": {"vk": "vk", "ai": ai},
    }


def test_check_columns_stay_until_someone_adopts() -> None:
    row = _row({
        "approvalOk": _suggestion("yes"),
        "checks.0": _suggestion("yes", "齐全"),
        "checkItems.1": _suggestion("no", "金额不符"),
    })
    before = json.dumps({
        "approvalOk": row["approvalOk"], "checks": row["checks"], "checkItems": row["checkItems"],
        "conclusion": row["conclusion"],
    }, ensure_ascii=False)
    assert "ai_adopt" not in row["_gt"]
    mark_attachment_opened(row)
    assert json.dumps({
        "approvalOk": row["approvalOk"], "checks": row["checks"], "checkItems": row["checkItems"],
        "conclusion": row["conclusion"],
    }, ensure_ascii=False) == before
    assert row["_gt"]["ai_adopt"]["approvalOk"] == {"opened": True}
    assert "by" not in row["_gt"]["ai_adopt"]["approvalOk"]


def test_single_adopt_writes_suggestion_and_records_who() -> None:
    row = _row({
        "approvalOk": _suggestion("yes"),
        "checks.0": _suggestion("yes", "齐全"),
        "checks.1": _suggestion("no", "没有回单"),
        "checkItems.0": _suggestion("unknown", "缺少日期"),
        "checksObj.check1": _suggestion("yes", "有发票"),
    })
    mark_attachment_opened(row)
    outcome = adopt_suggestions(
        row, ["approvalOk", "checks.0", "checks.1", "checksObj.check1"],
        by="张三", at=ADOPT, mode="one",
    )
    assert outcome["adopted"] == ["approvalOk", "checks.0", "checks.1", "checksObj.check1"]
    assert row["approvalOk"] == "yes"
    assert row["checks"][0] is True
    assert row["checks"][1] is False
    assert row["checks"][2] is False
    assert row["checksObj"]["check1"] is True
    assert row["checksObj"]["check2"] is False
    assert row["checkItems"] == [False, False, False, False, False]
    assert row["conclusion"] == "待核实"
    assert "checks.0" not in row
    assert "checksObj.check1" not in row
    assert row["_gt"]["ai_adopt"]["approvalOk"] == {"by": "张三", "at": ADOPT, "opened": True}
    assert row["_gt"]["ai_adopt"]["checks.1"]["by"] == "张三"
    assert not adopted_without_opening(row)


def test_batch_skips_no_unknown_and_incomplete_basis() -> None:
    cases = [
        ("no", "没有回单", {**YES_BASIS}, "建议为否"),
        ("unknown", "缺少日期", {**YES_BASIS}, "无法判断"),
        ("yes", "有审批人", {**YES_BASIS, "has_attachment": False}, "没有附件"),
        ("yes", "有审批人", {**YES_BASIS, "recognized": {}}, "没有识别字段"),
        ("yes", "只看了一半", {**YES_BASIS, "compare_complete": False}, "比对不齐全"),
        ("yes", "无法判断金额", YES_BASIS, "比对不齐全"),
    ]
    for verdict, why, basis, reason in cases:
        row = _row({"approvalOk": _suggestion(verdict, why)})
        before = json.dumps({"approvalOk": row["approvalOk"], "checks": row["checks"], "conclusion": row["conclusion"]})
        outcome = adopt_suggestions(row, ["approvalOk"], by="张三", at=ADOPT, mode="batch", basis=basis)
        assert json.dumps({"approvalOk": row["approvalOk"], "checks": row["checks"], "conclusion": row["conclusion"]}) == before
        assert outcome["adopted"] == []
        assert any(reason in item["reason"] for item in outcome["skipped"])
        assert "approvalOk" not in row["_gt"].get("ai_adopt", {})

    good = _row({"approvalOk": _suggestion("yes"), "checks.0": _suggestion("no", "没有回单")})
    outcome = adopt_suggestions(
        good, ["approvalOk", "checks.0"], by="张三", at=ADOPT, mode="batch", basis=YES_BASIS,
    )
    assert outcome["adopted"] == ["approvalOk"]
    assert good["approvalOk"] == "yes"
    assert good["checks"][0] is False
    assert good["conclusion"] == "待核实"
    assert good["_gt"]["ai_adopt"]["approvalOk"] == {"by": "张三", "at": ADOPT, "opened": False}
    assert "checks.0" not in good["_gt"]["ai_adopt"]


def test_count_adopted_without_opening_is_per_row() -> None:
    plain = {"_gt": {"ai_adopt": {"approvalOk": {"by": "张三", "at": ADOPT, "opened": False}}}}
    opened = {"_gt": {"ai_adopt": {"approvalOk": {"by": "李四", "at": ADOPT, "opened": True}}}}
    untouched = {"_gt": {"ai": {"approvalOk": _suggestion("yes")}}}
    two_keys = {"_gt": {"ai_adopt": {
        "checks.0": {"by": "张三", "at": ADOPT, "opened": False},
        "checks.1": {"by": "张三", "at": ADOPT, "opened": False},
    }}}
    assert count_adopted_without_opening([plain, opened, untouched, two_keys, "不是行"]) == 2


def _vk(no: str) -> VoucherKey:
    return VoucherKey.of(year=2025, company_code="C1", voucher_date="2025-03-05", voucher_type="记", voucher_no=no)


def test_payload_batch_and_ledger_summary() -> None:
    vk = _vk("0001")
    fp = line_fingerprint(vk, "6601", "D", "100.00", 0)
    body = {
        "rowId": "r-0001", "voucherDate": "2025-03-05", "voucherNo": "0001", "debitAmount": 100,
        "approvalOk": "", "checks": [False, False], "conclusion": "",
        "_gt": {
            "vk": vk.to_str(), "lfp": fp, "src": ["engine"],
            "ai": {
                "approvalOk": _suggestion("yes"),
                "checks.0": _suggestion("no", "没有回单"),
                "checks.1": _suggestion("unknown", "缺少日期"),
            },
        },
    }
    facts = row_facts("occurrenceRows", 0, body)
    assert facts is not None
    place = Place("w", "K1", "销售费用", "K1-12-voucher-check", "K1-12-voucher-check", "凭证检查", facts, key=vk.to_str())
    stored = json.dumps({"occurrenceRows": [body]}, ensure_ascii=False)
    text, results = adopt_payload(
        stored, [place], indexed=False, mode="batch", by="张三", at=ADOPT,
        basis_for=lambda _place, _row: YES_BASIS, keys_for=lambda _place: None,
    )
    assert text is not None
    saved = json.loads(text)["occurrenceRows"][0]
    assert saved["approvalOk"] == "yes"
    assert saved["checks"] == [False, False]
    assert saved["conclusion"] == ""
    assert "checks.0" not in saved
    assert saved["_gt"]["ai_adopt"]["approvalOk"]["by"] == "张三"
    assert {item["key"] for item in results[0]["skipped"]} == {"checks.0", "checks.1"}

    opened = json.loads(json.dumps(saved))
    opened["_gt"]["ai_adopt"]["approvalOk"]["opened"] = False
    target = SimpleNamespace(
        wp_code="K1", item_id="K1-12-voucher-check", shape="occurrence", sheet_name="凭证检查",
        mirror_conclusion=False, index_prefix="",
    )
    places, skipped = collect_places(
        [target],
        {"K1": {"wp_id": "w", "wp_name": "销售费用"}},
        [{"wp_id": "w", "item_id": "K1-12-voucher-check", "conclusion": None,
          "remark": json.dumps({"occurrenceRows": [opened]}, ensure_ascii=False)}],
    )
    assert len(places) == 1 and places[0].adopted_unopened is True
    summary = assemble(places, {}, {}, skipped=skipped)["summary"]
    assert summary["adopted_without_open"] == 1
    assert summary["adopted_without_open_text"] == "没打开过附件就采纳 1 笔"
