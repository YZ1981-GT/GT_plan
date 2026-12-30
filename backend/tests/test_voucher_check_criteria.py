"""核对项判据（spec voucher-evidence-recognition-ai 任务 5，R3.1–R3.3）。"""

from __future__ import annotations

import inspect
import json

from app.services.voucher_check_criteria import (
    NA,
    build_ai_suggestions,
    judge_accounting,
    judge_authorization,
    judge_counterparty,
    judge_cutoff,
    judge_original_complete,
    load_criteria_map,
    write_row_ai,
)
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS
from app.services.voucher_sampling_ledger import Place
from app.services.voucher_sampling_ledger_evidence import _fill_rows, fill_payload, recognize_voucher
from app.services.voucher_sampling_ledger_rows import row_facts

AT = "2026-01-01T00:00:00+00:00"


def test_each_criterion_has_a_yes_and_a_no() -> None:
    yes_docs = {
        "documents": [{"type": "invoice", "amount": "113.00"}],
        "attachment_count": 2,
        "voucher_attachment_count": 2,
    }
    assert judge_original_complete(yes_docs, {})[0] == "yes"
    assert judge_original_complete({"documents": [{"type": "contract"}]}, {})[0] == "no"
    assert judge_original_complete(
        {"documents": [{"type": "bank_receipt"}], "attachment_count": 1, "voucher_attachment_count": 3},
        {},
    )[0] == "no"

    assert judge_authorization({"approver": "张三"}, {})[0] == "yes"
    assert judge_authorization({"approver": ""}, {})[0] == "no"
    assert judge_authorization({}, {})[0] == "unknown"

    matched = {"debit_total": "100.00", "account_code": "1122", "side": "D"}
    book = {"account_code": "1122", "side": "D", "amount": "100.00", "debit_total": "100.00"}
    assert judge_accounting(matched, book)[0] == "yes"
    assert judge_accounting(
        {"debit_total": "80.00", "account_code": "2202", "side": "C"}, book,
    )[0] == "no"

    assert judge_counterparty({"buyer": "甲公司"}, {"counterparty": "甲公司"})[0] == "yes"
    assert judge_counterparty({"payee": "乙公司"}, {"counterparty": "甲公司"})[0] == "no"

    assert judge_cutoff({"document_date": "2025-12-20"}, {"voucher_date": "2025-12-01"})[0] == "yes"
    assert judge_cutoff({"document_date": "2026-01-02"}, {"book_date": "2025-12-31"})[0] == "no"


def test_amount_uses_totals_not_unit_price_or_quantity() -> None:
    book = {"amount": "100.00", "debit_total": "100.00"}
    only_price = judge_accounting({"unit_price": "100.00", "quantity": "2", "amount": "100.00"}, book)
    assert only_price[0] == "unknown"
    assert "单价" in only_price[1]

    conflict = judge_accounting({"unit_price": "100.00", "qty": "1", "invoice_total": "80.00"}, book)
    assert conflict[0] == "no"

    agreed = judge_accounting(
        {"unit_price": "10", "quantity": "8", "invoice_total": "100.00", "receipt_amount": "100.00"},
        book,
    )
    assert agreed[0] == "yes"


def test_mapping_covers_every_batch_row_style_and_skips_styles_without_checks() -> None:
    overrides = {v for k, v in load_criteria_map()["item_styles"].items() if not k.startswith("_")}
    styles = {target.row_style for target in BATCH_TARGETS} | {"e1_debit", "e1_credit"} | overrides
    mapped = load_criteria_map()["styles"]
    assert set(mapped) == styles
    na = [style for style, spec in mapped.items() if spec == NA]
    assert na
    assert build_ai_suggestions("d5", {"approver": "张三"}, {"counterparty": "甲公司"}, at=AT) == {}
    assert build_ai_suggestions("e1_debit", {"debit_total": "1"}, {"amount": "1"}, at=AT) == {}


def test_suggestions_keep_check_columns_and_round_trip_shape() -> None:
    row = {
        "check1": "",
        "checks": [False, False, False, False, False],
        "supportingDoc": "",
        "_gt": {"vk": "vk", "why": "key"},
    }
    before = json.dumps({"check1": row["check1"], "checks": row["checks"]}, ensure_ascii=False)
    suggestions = build_ai_suggestions(
        "k1",
        {
            "documents": [{"type": "invoice"}],
            "attachment_count": 1,
            "voucher_attachment_count": 1,
            "approver": "李四",
            "debit_total": "100.00",
            "account_code": "1122",
            "side": "D",
            "buyer": "甲公司",
            "document_date": "2025-06-01",
        },
        {
            "account_code": "1122",
            "side": "D",
            "amount": "100.00",
            "debit_total": "100.00",
            "counterparty": "甲公司",
            "voucher_date": "2025-06-15",
        },
        at=AT,
    )
    assert write_row_ai(row, suggestions) is True
    assert json.dumps({"check1": row["check1"], "checks": row["checks"]}, ensure_ascii=False) == before
    assert set(suggestions) == {"checks.0", "checks.1", "checks.2", "checks.3", "checks.4"}
    for item in suggestions.values():
        assert set(item) == {"v", "why", "at"}
        assert item["v"] in {"yes", "no", "unknown"}
        assert item["at"] == AT
    assert suggestions["checks.0"]["v"] == "yes"
    assert suggestions["checks.4"]["v"] == "yes"
    assert suggestions["checks.3"]["v"] == "yes"
    assert row["_gt"]["why"] == "key"
    assert "ai_adopt" not in row["_gt"]
    assert write_row_ai(row, {}) is False


def test_fill_payload_writes_ai_metadata_without_ticking_checks() -> None:
    stored_row = {
        "rowId": "r1",
        "voucherNo": "记-1",
        "voucherDate": "2025-06-01",
        "supportingDoc": "",
        "check1": "",
        "checks": [False, False, False, False, False],
        "_gt": {"lfp": "fp-1", "src": ["engine"]},
    }
    facts = row_facts("", 0, stored_row)
    assert facts is not None
    place = Place("wp", "K1", "其他应收款", "K1-12-voucher-check", "K1-12-voucher-check", "凭证检查", facts)

    def suggestions_for(_place: Place) -> dict:
        return build_ai_suggestions(
            "k1",
            {"debit_total": "50.00", "account_code": "1221", "side": "D"},
            {"amount": "50.00", "debit_total": "50.00", "account_code": "1221", "side": "D"},
            at=AT,
        )

    text, filled, _same, _none = fill_payload(
        json.dumps([stored_row], ensure_ascii=False),
        [place],
        indexed=False,
        file_name="a.pdf",
        text="[电子凭证] a.pdf",
        suggestions_for=suggestions_for,
    )
    assert filled == 1 and text is not None
    saved = json.loads(text)[0]
    assert saved["checks"] == [False, False, False, False, False]
    assert saved["check1"] == ""
    assert saved["_gt"]["ai"]["checks.2"]["v"] == "yes"
    assert "[电子凭证] a.pdf" in saved["supportingDoc"]

    rows_src = inspect.getsource(_fill_rows)
    assert "ChecklistResponseWriter" in rows_src
    assert "suggestions_for" in rows_src
    assert "writer.upsert" in rows_src
    assert "suggestions_for" in inspect.getsource(recognize_voucher)
