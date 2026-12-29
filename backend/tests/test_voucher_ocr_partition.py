"""凭证识别缓存分区与共用单据结构（spec voucher-evidence-recognition-ai 任务 1）。"""

from app.routers.wp_render_strategies import _confirmation_alt_doc_ocr as alt
from app.services.ocr_fields_partition import build_merged_ocr_cache
from app.services.voucher_doc_schemas import DOCUMENT_SCHEMAS
from app.services.voucher_sampling_ledger_match import FIELDS_SOURCE, Recognized


def test_confirmation_reexports_the_shared_schemas():
    assert alt.DOCUMENT_SCHEMAS is DOCUMENT_SCHEMAS
    assert alt.DOCUMENT_CONTEXTS.keys() == DOCUMENT_SCHEMAS.keys()
    assert set(DOCUMENT_SCHEMAS) == {
        "bank_receipt", "invoice", "shipping", "statement", "contract", "voucher",
    }


def test_two_sources_keep_their_own_partition():
    sampling = {
        "source": FIELDS_SOURCE,
        "voucherNo": "12",
        "voucherDate": "2025-06-30",
        "amounts": ["100.50"],
        "summary": "货款",
        "strictAmount": True,
        "method": "llm",
    }
    first = build_merged_ocr_cache(
        {"match_verdict": "低置信度"},
        fields=sampling, meta={"attempts": 1}, confidence=0.8, source=FIELDS_SOURCE,
    )
    second = build_merged_ocr_cache(
        first,
        fields={"bank": "中国银行"}, meta={"method": "ocr"}, confidence=0.4, source="workpaper_ocr",
    )
    assert second["by_source"][FIELDS_SOURCE]["fields"]["voucherNo"] == "12"
    assert second["by_source"]["workpaper_ocr"]["fields"] == {"bank": "中国银行"}
    assert second["match_verdict"] == "低置信度"
    assert second["bank"] == "中国银行"
    assert second["voucherNo"] == "12"
    rec = Recognized.from_fields(second)
    assert rec is not None
    assert rec.voucher_no == "12"
    assert rec.method == "llm"
    assert rec.strict_amount is True


def test_legacy_top_level_sampling_fields_still_read():
    rec = Recognized.from_fields({
        "source": FIELDS_SOURCE,
        "voucherNo": "记-0012",
        "voucherDate": "2025-01-02",
        "amounts": ["3.00"],
        "strictAmount": False,
        "method": "rule",
    })
    assert rec is not None
    assert rec.voucher_no == "记-0012"
    assert rec.voucher_date == "2025-01-02"
    assert rec.strict_amount is False


def test_alt_doc_partition_is_readable_and_ignores_zero_amount():
    cache = build_merged_ocr_cache(
        {},
        fields={"doc_no": "88", "date": "2025-03-01", "amount": "20.50", "buyer": "甲"},
        meta={}, confidence=0.6, source="alt_doc",
    )
    rec = Recognized.from_fields(cache)
    assert rec is not None
    assert (rec.voucher_no, rec.voucher_date, rec.method) == ("88", "2025-03-01", "alt_doc")
    assert rec.strict_amount is True
    assert str(rec.amounts[0]) == "20.50"

    empty = build_merged_ocr_cache(
        {}, fields={"amount": 0, "buyer": "甲"}, meta={}, confidence=0, source="alt_doc",
    )
    assert Recognized.from_fields(empty) is None


def test_sampling_partition_wins_over_a_later_workpaper_partition():
    sampling = build_merged_ocr_cache(
        {},
        fields={"source": FIELDS_SOURCE, "voucherNo": "7", "voucherDate": "2025-04-01", "amounts": ["9.00"], "method": "llm", "strictAmount": True},
        meta={}, confidence=0.9, source=FIELDS_SOURCE,
    )
    both = build_merged_ocr_cache(
        sampling,
        fields={"doc_no": "应被抽凭分区压住", "date": "2024-01-01", "amount": "1"},
        meta={}, confidence=0.2, source="workpaper_ocr",
    )
    rec = Recognized.from_fields(both)
    assert rec is not None and rec.voucher_no == "7" and rec.method == "llm"
