"""识别字段贯通到判据（spec voucher-evidence-recognition-ai R8.1~R8.3，任务 13）。"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.services.voucher_check_criteria import build_ai_suggestions, criteria_from_recognized, ledger_for_sample
from app.services.voucher_evidence_extract import _from_document
from app.services.voucher_sampling_ledger_match import Recognized

AT = "2026-01-01T00:00:00+00:00"
FACTS = SimpleNamespace(account_code="6601.07", side="D", amount="1000.00")


def _ledger(book_date: str = "2025-12-28", counterparty: str = "甲公司") -> dict:
    info = {"debit_total": Decimal("1000.00"), "credit_total": Decimal("1000.00"), "counterparty": counterparty}
    return ledger_for_sample(info, book_date, FACTS)


def _voucher_scan() -> Recognized:
    return _from_document({
        "documentType": "voucher", "voucherNo": "0212", "voucherDate": "2025-12-28",
        "debitTotal": "1000.00", "creditTotal": "1000.00", "reviewer": "李四", "attachmentCount": "2",
        "lines": [
            {"account": "6601.07", "debit": "1000.00", "credit": "0"},
            {"account": "银行存款", "debit": "0", "credit": "1000.00"},  # 名称不是编码，不收
        ],
    })


def _invoice(date: str = "2026-01-05") -> Recognized:
    return _from_document({"documentType": "invoice", "doc_no": "No.88", "date": date, "amount": "1000.00",
                           "counterparty": "甲公司"})


def test_voucher_scan_alone_does_not_prove_cutoff_or_completeness() -> None:
    """陕西华氏实测前现扫：只上传记账凭证时，单据日期被填成凭证日期，截止恒判「是」。"""
    out = build_ai_suggestions("k1", criteria_from_recognized(_voucher_scan()), _ledger(), at=AT)
    assert out["checks.3"]["v"] == "unknown"
    assert out["checks.0"]["v"] == "unknown"  # 没有发票 / 回单可看，不说成「附件里没有」
    assert criteria_from_recognized(_voucher_scan())["document_date"] == ""


def test_voucher_plus_invoice_gives_every_criterion_a_basis() -> None:
    out = build_ai_suggestions("k1", criteria_from_recognized([_voucher_scan(), _invoice()]), _ledger(), at=AT)
    assert out["checks.3"]["v"] == "no" and "2026-01" in out["checks.3"]["why"]  # 发票在期后，记账在期内
    assert out["checks.4"]["v"] == "yes"
    assert out["checks.1"]["v"] == "yes" and "科目" in out["checks.1"]["why"]
    assert out["checks.0"]["v"] == "unknown" and "2 张" in out["checks.0"]["why"]
    g8 = build_ai_suggestions("g8", criteria_from_recognized([_voucher_scan(), _invoice()]), _ledger(), at=AT)
    assert g8["check2Authorization"]["v"] == "yes" and "李四" in g8["check2Authorization"]["why"]


def test_same_period_invoice_passes_cutoff() -> None:
    out = build_ai_suggestions("k1", criteria_from_recognized([_voucher_scan(), _invoice("2025-12-20")]), _ledger(), at=AT)
    assert out["checks.3"]["v"] == "yes"


def test_model_fields_are_kept_and_account_names_dropped() -> None:
    voucher = _voucher_scan()
    assert voucher.doc_type == "voucher" and voucher.reviewer == "李四" and voucher.voucher_attachment_count == 2
    assert voucher.lines == [{"account": "6601.07", "side": "D", "amount": "1000.00"}]
    invoice = _invoice()
    assert (invoice.doc_type, invoice.doc_no, invoice.doc_date, invoice.doc_amount) == ("invoice", "No.88", "2026-01-05", Decimal("1000.00"))
    assert invoice.counterparty == "甲公司"
    assert invoice.voucher_no == "No.88" and invoice.voucher_date == "2026-01-05"  # 匹配凭证的口径不变


def test_cache_round_trip_and_old_cache() -> None:
    for rec in (_voucher_scan(), _invoice()):
        back = Recognized.from_fields(rec.as_fields())
        assert back == rec
    old = Recognized(voucher_no="0212", voucher_date="2025-12-28", amounts=[Decimal("1")], strict_amount=True, method="llm")
    assert set(old.as_fields()) == {"source", "voucherNo", "voucherType", "voucherDate", "amounts", "summary",
                                    "strictAmount", "method"}  # 旧形态逐键不变
    legacy = Recognized.from_fields({"source": "sampling_ledger", "voucherNo": "0212", "voucherDate": "2025-12-28"})
    assert legacy.doc_type == "" and legacy.lines == [] and legacy.voucher_attachment_count is None


def test_alt_doc_cache_counts_as_document() -> None:
    rec = Recognized.from_fields({"by_source": {"alt_doc": {"fields": {
        "source": "alt_doc", "doc_no": "R-1", "date": "2026-01-03", "amount": "1000.00", "counterparty": "甲公司",
    }}}})
    if rec is None:  # 分区结构以 ocr_fields_partition 为准；平铺形态同样要认
        rec = Recognized.from_fields({"source": "alt_doc", "doc_no": "R-1", "date": "2026-01-03", "amount": "1000.00"})
    assert rec.doc_date == "2026-01-03" and rec.doc_no == "R-1"
    assert criteria_from_recognized(rec)["document_date"] == "2026-01-03"


async def test_ledger_recognition_judges_with_every_attachment(monkeypatch) -> None:
    """一张凭证挂了记账凭证扫描件和发票：建议要用两份识别结果，不能只用「最匹配」的那一份。"""
    import app.services.attachment_ocr_writeback as wb
    import app.services.voucher_sampling_ledger_evidence as ev
    from app.services.voucher_identity import VoucherKey

    vk = VoucherKey("2025", "甲", "2025-12-28", "记", "0212")
    place = SimpleNamespace(item_id="K9-8-voucher-check", wp_id="w1", wp_code="K9", entry_id="K9-8-voucher-check",
                            facts=SimpleNamespace(container="occurrenceRows", index=0, side="D", account_code="6601.07",
                                                  amount="1000.00", voucher_no="0212"))
    recs = {"a1": _voucher_scan(), "a2": _invoice()}
    seen: dict = {}

    async def places(*_a, **_k):
        return SimpleNamespace(visible=set(), year=2025), vk.to_str(), [place]

    async def evidence(*_a, **_k):
        return {vk.to_str(): [{"id": i, "file_name": f"{i}.pdf", "wp_ids": ["w1"]} for i in recs]}

    async def ledger(*_a, **_k):
        return {"debit_total": Decimal("1000.00"), "credit_total": Decimal("1000.00"), "counterparty": "甲公司"}

    async def text(_db, attachment_id):
        return f"识别文字 {attachment_id}", "", []

    async def recognize(text_value, **_k):
        return recs[text_value.split()[-1]]

    async def no_writeback(*_a, **_k):
        return None

    async def fill(_db, _pid, _user, places_, **kw):
        seen["suggestions"] = kw["suggestions_for"](places_[0])
        return 1, 0, 0, []

    class Db:
        async def commit(self):
            return None

    monkeypatch.setattr(ev, "_voucher_places", places)
    monkeypatch.setattr(ev, "voucher_evidence", evidence)
    monkeypatch.setattr(ev, "voucher_ledger_facts", ledger)
    monkeypatch.setattr(ev, "_attachment_text", text)
    monkeypatch.setattr(ev, "_recognize_text", recognize)
    monkeypatch.setattr(ev, "_fill_rows", fill)
    monkeypatch.setattr(wb, "writeback_ocr_to_linked_attachment", no_writeback)
    monkeypatch.setattr(ev, "UUID", lambda value: value)
    await ev.recognize_voucher(Db(), "p1", SimpleNamespace(id="u", role="auditor"), voucher_key=vk.to_str())
    got = seen["suggestions"]
    assert got["checks.3"]["v"] == "no"  # 截止用发票日期 2026-01-05，不是凭证日期
    assert got["checks.0"]["v"] == "unknown" and "2 张" in got["checks.0"]["why"]  # 凭证所附张数来自凭证扫描件


# ─── 截止表「填入」（R8.4，任务 14）──────────────────────────────────────────

import pytest  # noqa: E402

from app.services.voucher_check_criteria import NotAdoptable, adopt_suggestions  # noqa: E402
from app.services.voucher_recognized_criteria import build_fill_suggestions, fill_value  # noqa: E402


def _shipping() -> Recognized:
    return _from_document({"documentType": "shipping", "doc_no": "FH-9", "date": "2026-01-03", "amount": "1,200.00"})


def test_cutoff_tables_get_fill_not_verdict() -> None:
    recognized = criteria_from_recognized([_voucher_scan(), _shipping(), _invoice()])
    assert build_ai_suggestions("d4_cutoff", recognized, _ledger(), at=AT) == {}  # 跨期列页面算，不给是 / 否
    d4 = build_fill_suggestions("d4_cutoff", recognized, at=AT)
    assert {k: v["value"] for k, v in d4.items()} == {"deliveryDate": "2026-01-03", "deliveryNo": "FH-9", "deliveryAmount": "1200.00"}
    assert all(v["v"] == "fill" and "发货单" in v["why"] for v in d4.values())
    k8 = build_fill_suggestions("k8_cutoff", recognized, at=AT)
    assert k8["sourceDate"]["value"] == "2026-01-05" and "发票" in k8["sourceDate"]["why"]  # K8 不收发货单


def test_d4_needs_a_delivery_note() -> None:
    """发票日期不是发货日期：只有发票时 D4 不给填入。"""
    recognized = criteria_from_recognized([_voucher_scan(), _invoice()])
    assert build_fill_suggestions("d4_cutoff", recognized, at=AT) == {}
    assert build_fill_suggestions("d4_cutoff", criteria_from_recognized(_voucher_scan()), at=AT) == {}


def test_fill_writes_blank_field_only() -> None:
    sug = {"v": "fill", "value": "1200.00", "why": "识别出发货单金额", "at": AT}
    row = {"deliveryAmount": 0, "deliveryDate": "2026-01-02"}
    assert fill_value(row, "deliveryAmount", sug, "d4_cutoff") == 1200.0 and row["deliveryAmount"] == 1200.0
    with pytest.raises(NotAdoptable, match="已有值"):
        fill_value(row, "deliveryDate", {**sug, "value": "2026-01-03"}, "d4_cutoff")
    assert row["deliveryDate"] == "2026-01-02"
    with pytest.raises(NotAdoptable, match="单据侧字段"):
        fill_value(row, "isCutoff", sug, "d4_cutoff")


def test_fill_adoption_is_one_by_one() -> None:
    def row():
        return {"sourceDate": "", "_gt": {"ai": {"sourceDate": {"v": "fill", "value": "2026-01-05", "why": "识别出发票日期", "at": AT}}}}

    batch = row()
    out = adopt_suggestions(batch, ["sourceDate"], by="张三", at=AT, mode="batch", row_style="k8_cutoff",
                            basis={"has_attachment": True, "recognized": {"voucherDate": "x"}, "compare_complete": True})
    assert out["adopted"] == [] and batch["sourceDate"] == "" and "逐行" in out["skipped"][0]["reason"]
    one = row()
    out = adopt_suggestions(one, ["sourceDate"], by="张三", at=AT, mode="one", row_style="k8_cutoff")
    assert out["adopted"] == ["sourceDate"] and out["written"] == {"sourceDate": "2026-01-05"}
    assert one["_gt"]["ai_adopt"]["sourceDate"]["by"] == "张三"
