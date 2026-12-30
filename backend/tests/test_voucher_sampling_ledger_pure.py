"""抽凭台账纯函数：行解析、文件名匹配、识别比对、填充（spec voucher-sampling-ledger-evidence 任务 1、2）。"""

from __future__ import annotations

import json
from decimal import Decimal

from app.services.voucher_identity import VoucherKey, line_fingerprint
from app.services.voucher_sampling_ledger_match import (
    CONSISTENT,
    INCONSISTENT,
    UNDETERMINED,
    LedgerVoucher,
    Recognized,
    compare,
    describe,
    from_llm,
    match_file,
    norm_no,
    parse_file_name,
    verdict,
)
from app.services.voucher_sampling_ledger_rows import (
    FILLED,
    NO_COLUMN,
    SAME,
    evidence_text,
    fill_evidence,
    is_checked,
    iter_rows,
    parse_payload,
    row_facts,
    same_voucher_row,
)

VK = VoucherKey.of(year=2025, company_code="C1", voucher_date="2025-03-05", voucher_type="记", voucher_no="0012")
FP = line_fingerprint(VK, "1122", "D", "1200.50", 0)


def _engine_row(**extra):
    row = {"rowId": "r1", "voucherDate": "2025-03-05", "voucherNo": "0012", "businessContent": "销售回款",
           "debitAmount": 1200.5, "checks": [False] * 5, "supportingDoc": "",
           "_gt": {"vk": VK.to_str(), "lfp": FP, "ph": "final", "b": "batch-1", "src": ["engine"]}}
    row.update(extra)
    return row


def test_iter_rows_reads_arrays_and_every_row_list_inside_objects():
    assert [(c, i) for c, i, _ in iter_rows([{"a": 1}, "x", {"b": 2}])] == [("", 0), ("", 2)]
    payload = {"occurrenceRows": [{"a": 1}], "postCollectionRows": [{"b": 1}, {"c": 1}],
               "sampling": {"n": 1}, "statNote": "", "tags": ["x"]}
    assert [(c, i) for c, i, _ in iter_rows(payload)] == [
        ("occurrenceRows", 0), ("postCollectionRows", 0), ("postCollectionRows", 1)]
    assert iter_rows(None) == [] and iter_rows("x") == []
    assert parse_payload("{bad") is None and parse_payload(json.dumps([1])) == [1]


def test_engine_row_uses_key_and_fingerprint():
    facts = row_facts("", 0, _engine_row())
    assert facts.vk == VK and facts.fp == FP
    assert (facts.account_code, facts.side, facts.amount) == ("1122", "D", "1200.50")
    assert (facts.batch_id, facts.phase, facts.source, facts.checked) == ("batch-1", "final", "engine", False)
    assert facts.summary == "销售回款" and facts.row_id == "r1"


def test_manual_rows_fall_back_to_fields_and_nested_voucher():
    manual = row_facts("", 1, {"id": "m1", "date": "2025/3/5", "voucherNo": "记-12", "creditAmount": "88.00"})
    assert manual.vk is None and manual.voucher_date == "2025-03-05" and manual.voucher_no == "记-12"
    assert row_facts("", 0, {"voucherNo": "1", "date": "2025年12月1日"}).voucher_date == "2025-12-01"
    assert row_facts("", 0, {"voucherNo": "1", "date": "备注"}) is None
    assert (manual.side, manual.amount, manual.source) == ("C", "88.00", "manual")
    nested = row_facts("", 0, {"id": "d4", "voucher": {"date": "2025-06-15", "number": "N1", "amount": 9}})
    assert (nested.voucher_no, nested.voucher_date, nested.side, nested.amount) == ("N1", "2025-06-15", "X", "9.00")
    assert row_facts("", 0, {"voucherNo": "1"}) is None
    assert row_facts("", 0, {"voucherDate": "2025-01-01"}) is None


def test_checked_status_counts_marks_and_conclusions_only():
    assert not is_checked({"checks": [False], "check1": "", "existenceCheck": "", "conclusion": "待核实"})
    assert is_checked({"checks": [True]})
    assert is_checked({"check3": "✓"})
    assert is_checked({"accuracyCheck": "Y"})
    assert is_checked({"conclusion": "无异常"})


def test_fill_writes_support_column_once_and_never_ticks_checks():
    row = _engine_row()
    text = evidence_text("记-12.pdf", "凭证号 记-12", "一致")
    assert fill_evidence(row, "记-12.pdf", text) == FILLED
    assert row["supportingDoc"] == "[电子凭证] 记-12.pdf；识别：凭证号 记-12；与账面：一致"
    assert row["checks"] == [False] * 5
    assert fill_evidence(row, "记-12.pdf", text) == SAME
    assert row["supportingDoc"].count("[电子凭证]") == 1
    kept = {"supportDoc": "原有说明", "ocrAttachment": ""}
    fill_evidence(kept, "a.pdf", evidence_text("a.pdf", "", ""))
    assert kept["supportDoc"] == "原有说明\n[电子凭证] a.pdf" and kept["ocrAttachment"] == "a.pdf"
    remark_only = {"remark": "一键抽凭写入"}
    fill_evidence(remark_only, "b.pdf", "[电子凭证] b.pdf")
    assert remark_only["remark"].endswith("[电子凭证] b.pdf")
    d7 = {"supportDocs": "", "remark": ""}
    fill_evidence(d7, "d.pdf", "[电子凭证] d.pdf")
    assert d7 == {"supportDocs": "[电子凭证] d.pdf", "remark": ""}
    listed = {"attachments": [], "supportingDocs": ["x"]}
    assert fill_evidence(listed, "c.pdf", "[电子凭证] c.pdf") == NO_COLUMN
    assert listed == {"attachments": [], "supportingDocs": ["x"]}  # 不在行上新增页面不认识的字段
    hours = {"attachmentIndex": "附1", "conclusion": ""}
    assert fill_evidence(hours, "e.pdf", "[电子凭证] e.pdf") == FILLED and hours["attachmentIndex"] == "附1；e.pdf"
    assert fill_evidence(hours, "e.pdf", "[电子凭证] e.pdf") == SAME
    amort = {"ocrAttachment": "", "conclusion": ""}
    fill_evidence(amort, "f.pdf", "[电子凭证] f.pdf")
    assert amort == {"ocrAttachment": "f.pdf", "conclusion": ""}


def test_every_batch_row_style_has_a_place_for_evidence_or_is_reported():
    """一键抽凭写出的每种行：有说明栏 / 备注 / 附件索引的才写，其余明确报「没有说明栏」，不新增字段。"""
    from app.services.voucher_sampling_batch import BATCH_TARGETS
    from app.services.voucher_sampling_rows import build_sample_row

    sample = {"voucher_key": VK.to_str(), "line_fp": FP, "voucher_no": "0012", "voucher_date": "2025-03-05",
              "debit_amount": "1200.50", "credit_amount": "0", "summary": "回款", "account_code": "1122", "id": "x"}
    no_column = set()
    for style in sorted({t.row_style for t in BATCH_TARGETS} | {"e1_debit", "e1_credit", "g6", "g10"}):
        row = build_sample_row(dict(sample), style=style, phase="final", batch_id="b", index=0)
        assert row_facts("", 0, row) is not None, f"{style} 行认不出凭证"
        keys = set(row)
        result = fill_evidence(row, "x.pdf", "[电子凭证] x.pdf")
        assert set(row) == keys, f"{style} 新增了字段"
        if result == NO_COLUMN:
            no_column.add(style)
    # 这些表的页面没有支持性文件说明、备注或附件索引栏；行内附件仍按凭证键挂着
    # （E1-21 / E1-22 的 note 字段页面表格不显示，写进去看不到，按没有栏位报）
    assert no_column == {"cutoff", "d4_walk", "e1_cutoff", "e1_journal", "f2_56", "f5", "g1_deriv", "h4_add",
                         "h4_dec", "h6", "l8_cutoff"}


def test_same_voucher_row_guards_against_shifted_rows():
    place = row_facts("", 0, _engine_row())
    assert same_voucher_row(row_facts("", 0, _engine_row()), place)
    assert not same_voucher_row(row_facts("", 0, _engine_row(rowId="r2")), place)
    assert not same_voucher_row(None, place)


def _v(no, date="2025-03-05", vtype="记"):
    vk = VoucherKey.of(year=2025, company_code="C1", voucher_date=date, voucher_type=vtype, voucher_no=no)
    return LedgerVoucher(vk.to_str(), date, vtype, no, f"{date} {vtype}-{no}")


def test_file_name_hint_strips_dates_before_reading_numbers():
    hint = parse_file_name("2025-03-05 记-0012.pdf")
    assert hint.date == "2025-03-05" and "记" in hint.types and "12" in hint.tokens and "3" not in hint.tokens
    assert parse_file_name("20250305_FY0012.png", {"FY"}).date == "2025-03-05"
    assert parse_file_name("2025年3月 记字第12号.pdf").month == "2025-03"
    assert parse_file_name("3月记12.pdf").month == "-03"
    assert norm_no("0012") == "12" and norm_no("gtw01cd") == "GTW01CD" and norm_no("000") == "0"


def test_match_file_narrows_by_date_month_and_type():
    vouchers = [_v("0012"), _v("12", "2025-04-02"), _v("0012", vtype="收"), _v("0013")]
    assert match_file("记-12.pdf", vouchers).status == "ambiguous"
    hit = match_file("2025-03-05 记-0012.pdf", vouchers)
    assert hit.status == "matched" and hit.voucher_key == vouchers[0].key
    assert match_file("2025年4月 记12.pdf", vouchers).voucher_key == vouchers[1].key
    wrong_day = match_file("2025-03-06 记-12.pdf", vouchers)
    assert wrong_day.status == "unmatched" and len(wrong_day.candidates) == 3
    assert match_file("合同.pdf", vouchers).status == "unmatched"
    assert match_file("收-12 2025-03-05.pdf", vouchers).voucher_key == vouchers[2].key


def test_compare_and_verdict():
    rec = from_llm({"voucherNo": "记字第12号", "voucherDate": "2025-03-05", "debitTotal": "1,200.50"})
    result = compare(rec, VK, [Decimal("1200.50")])
    assert result == {"voucher_no": CONSISTENT, "voucher_date": CONSISTENT, "amount": CONSISTENT}
    assert verdict(result) == CONSISTENT
    wrong = compare(from_llm({"voucherNo": "13", "debitTotal": 5}), VK, [Decimal("1200.50")])
    assert wrong["voucher_no"] == INCONSISTENT and wrong["amount"] == INCONSISTENT and verdict(wrong) == INCONSISTENT
    loose = Recognized(amounts=[Decimal("7")], strict_amount=False)
    assert verdict(compare(loose, VK, [Decimal("1200.50")])) == UNDETERMINED
    shown, against = describe(rec, result)
    assert "凭证号 记字第12号" in shown and "1,200.50" in shown and against == "一致"
    _, bad = describe(from_llm({"voucherNo": "13"}), compare(from_llm({"voucherNo": "13"}), VK, []))
    assert bad == "不一致（凭证号不符）"
    assert Recognized.from_fields(rec.as_fields()).voucher_no == "记字第12号"
    assert Recognized.from_fields({"source": "sampling_ledger", "voucherNo": ""}) is None
    assert Recognized.from_fields({"voucherNo": "12", "date": "2025-03-05"}) is None  # 别的识别端点写的字段


def test_rule_fallback_amount_is_reference_only():
    """R9.2：规则回退收的是全文数字；单价碰巧等于账面金额、合计不等时不判一致（实测 R3）。"""
    from app.services.voucher_sampling_ledger_match import from_text

    text = "记账凭证 记-12 2025-03-05 摘要 采购钢材 数量 10 单价 12,345.67 合计 123,456.70"
    rec = from_text(text)
    assert rec.strict_amount is False and Decimal("12345.67") in rec.amounts
    result = compare(rec, VK, [Decimal("12345.67")])  # 账面某行金额 = 单价
    assert result["amount"] == UNDETERMINED
    shown, _ = describe(rec, result)
    assert "仅作参考" in shown and "12,345.67" not in shown
    # 合计栏识别出的金额（大模型）照常判一致 / 不一致
    strict = from_llm({"debitTotal": "123,456.70"})
    assert compare(strict, VK, [Decimal("123456.70")])["amount"] == CONSISTENT
    assert compare(strict, VK, [Decimal("12345.67")])["amount"] == INCONSISTENT


async def test_recognition_goes_through_masked_trust_zone_entry():
    """R9.3：识别调用走脱敏、按信任区选路由的 chat_completion_result；旧直连入口不再调用。"""
    from unittest.mock import AsyncMock, patch

    from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
    from app.services.voucher_sampling_ledger_evidence import _recognize_text

    ok = LLMInvocationResult(status=LLMInvocationStatus.success,
                             text='```json\n{"voucherNo": "记-12", "voucherDate": "2025-03-05", "debitTotal": "1,200.50"}\n```')
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=ok)) as masked, \
            patch("app.services.llm_client.chat_completion", new=AsyncMock(side_effect=AssertionError)) as direct:
        rec = await _recognize_text("凭证全文")
    assert rec.method == "llm" and rec.voucher_no == "记-12" and rec.amounts == [Decimal("1200.50")]
    kw = masked.await_args.kwargs
    assert kw["client_data"] is True and kw["task_mask_policy"] == "strict"
    assert kw["allowed_trust_zones"] == frozenset({"local_device", "firm_private"})
    assert direct.await_count == 0

    failed = LLMInvocationResult(status=LLMInvocationStatus.unavailable, error_code="no_route")
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=failed)):
        rec = await _recognize_text("记账凭证 记-12 2025-03-05 合计 1,200.50")
    assert rec.method == "rule" and rec.strict_amount is False  # 不可用时退回规则解析，金额只作参考
