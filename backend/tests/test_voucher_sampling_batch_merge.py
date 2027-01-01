"""一键抽凭写入凭证检查表：只换未核对的抽凭行。"""

from __future__ import annotations

import json

import pytest

from app.services.voucher_sampling_batch import apply_ocr_text, merge_occurrence_rows, merge_sheet_rows
from tests._voucher_batch_no_lock import no_editing_lock  # noqa: F401


def _sample(no: str, fp: str, debit: str = "10") -> dict:
    return {
        "voucher_no": no,
        "voucher_date": "2025-06-01",
        "debit_amount": debit,
        "credit_amount": None,
        "summary": "测试",
        "line_fp": fp,
        "voucher_key": f"k-{no}",
        "counterpart_account": "1002",
    }


@pytest.mark.parametrize('fields', [{'checks': {'check1': True}}, {'attachments': ['a.pdf']}, {'accuracyCheck': '通过'}])
def test_replace_protects_nested_checks_and_attachments(fields):
    from app.services.voucher_sampling_ledger_rows import is_checked

    row = {'_gt': {'src': ['engine'], 'ph': 'final', 'lfp': 'old'}, **fields}
    text, stats = merge_sheet_rows(json.dumps([row]), [_sample('记-2', 'fp-2')], shape='array', row_style='k1',
                                   phase='final', batch_id='b2', write_mode='replace')
    assert stats == {'added': 1, 'kept': 1, 'replaced': 0}
    assert json.loads(text)[0] == row
    assert is_checked(row) == ('attachments' not in fields)


@pytest.mark.asyncio
async def test_preview_rolls_back_snapshots_and_does_not_fill(monkeypatch):
    from datetime import date
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4
    from app.routers import voucher_sampling_batch as batch

    tx = SimpleNamespace(rollback=AsyncMock())
    db = SimpleNamespace(begin_nested=AsyncMock(return_value=tx), execute=AsyncMock(), commit=AsyncMock())
    db.execute.side_effect = [Mock(first=lambda: (2025, date(2025, 12, 31))), Mock(first=lambda: (uuid4(),)), Mock(first=lambda: None)]
    monkeypatch.setattr(batch, 'authorize_wp_edit', AsyncMock())
    monkeypatch.setattr(batch, 'project_phase', AsyncMock(return_value='final'))
    from app.services import voucher_sampling_batch_plan as batch_plan

    async def planned(**kwargs):
        return batch_plan.Extracted([_sample('记-1', 'a')], 10, {'population_count': 10}, seed=1,
                                    plan_resolved={'method': 'random'})

    monkeypatch.setattr(batch_plan, 'planned_extract', planned)
    fill = AsyncMock()
    monkeypatch.setattr(batch, 'stage_cutoff_fill', fill)
    result = await batch.preview_batch_target(uuid4(), batch.BatchRunRequest(item_id='K1-12-voucher-check'), db, SimpleNamespace(id=uuid4()))
    assert result['preview'] and result['added'] == 1 and result['population_count'] == 10
    tx.rollback.assert_awaited_once()
    fill.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_batch_default_appends_and_deduplicates():
    from app.routers.voucher_sampling_batch import BatchRunRequest

    request = BatchRunRequest(item_id="D2-vc-current-rows")
    assert request.write_mode == "append"
    for shape in ("occurrence", "array", "e1_pack", "sample_pack", "g10_pack", "g6_rows", "e1_journal"):
        opts = dict(shape=shape, row_style="k1", phase="final", batch_id="b1", write_mode=request.write_mode)
        first = _sample("记-1", "fp-1")
        original, _ = merge_sheet_rows(None, [first], **opts)
        merged, stats = merge_sheet_rows(original, [first, _sample("记-2", "fp-2")], **opts)
        assert stats == {"added": 1, "kept": 1, "replaced": 0}, shape
        assert merged.count('"lfp": "fp-1"') == 1
        assert merged.count('"lfp": "fp-2"') == 1


def test_merge_writes_unchecked_rows_into_empty_sheet():
    text, stats = merge_occurrence_rows(None, [_sample("记-1", "fp-1", "-1535049.81")], phase="final", batch_id="b1")
    payload = json.loads(text)
    row = payload["occurrenceRows"][0]
    assert stats["added"] == 1
    assert row["checks"] == [False, False, False, False, False]
    assert row["debitAmount"] == -1535049.81
    assert row["_gt"]["src"] == ["engine"]
    assert row["_gt"]["ph"] == "final"
    assert "未测" in row["remark"]


def test_merge_replaces_unchecked_engine_rows_and_keeps_checked_and_manual():
    existing = {
        "criteria": {"sampleSize": 3},
        "auditNote": "保留",
        "occurrenceRows": [
            {"id": "old", "voucherNo": "旧", "checks": [False, False, False, False, False],
             "_gt": {"src": ["engine"], "ph": "final", "lfp": "old-fp"}},
            {"id": "done", "voucherNo": "已核", "checks": [True, False, False, False, False],
             "supportingDoc": "", "_gt": {"src": ["engine"], "ph": "final", "lfp": "done-fp"}},
            {"id": "hand", "voucherNo": "手工", "checks": [False, False, False, False, False]},
            {"id": "pre", "voucherNo": "预审", "checks": [False, False, False, False, False],
             "_gt": {"src": ["engine"], "ph": "preliminary", "lfp": "pre-fp"}},
        ],
    }
    text, stats = merge_occurrence_rows(
        json.dumps(existing), [_sample("记-2", "fp-2")], phase="final", batch_id="b2",
    )
    payload = json.loads(text)
    nos = [row["voucherNo"] for row in payload["occurrenceRows"]]
    assert nos == ["已核", "手工", "预审", "记-2"]
    assert payload["criteria"]["sampleSize"] == 3
    assert payload["auditNote"] == "保留"
    assert stats["replaced"] == 1
    assert stats["added"] == 1


def test_merge_refuses_to_overwrite_non_json():
    with pytest.raises(ValueError, match="未改写"):
        merge_occurrence_rows("不是 JSON", [_sample("记-1", "fp-1")], phase="final", batch_id=None)


def test_array_shapes_keep_their_own_fields():
    sample = _sample("记-9", "fp-9", "80")
    d1, _ = merge_sheet_rows(None, [sample], shape="array", row_style="d1", phase="final", batch_id="b")
    assert json.loads(d1)[0]["noteNo"] == "记-9"
    assert json.loads(d1)[0]["existenceCheck"] == ""
    d2, _ = merge_sheet_rows(None, [sample], shape="array", row_style="d2", phase="final", batch_id="b")
    assert json.loads(d2)[0]["voucherNo"] == "记-9"
    assert json.loads(d2)[0]["check1"] == ""
    f4, _ = merge_sheet_rows(None, [sample], shape="array", row_style="f4", phase="final", batch_id="b")
    assert json.loads(f4)[0]["amount"] == 80
    assert json.loads(f4)[0]["isAbnormal"] == ""
    g1, _ = merge_sheet_rows(None, [sample], shape="array", row_style="g1", phase="final", batch_id="b")
    assert json.loads(g1)[0]["check1DocsComplete"] is None


def test_ocr_fills_supporting_doc_without_checking_the_row():
    row = {"supportingDoc": "", "checks": [False, False, False, False, False], "remark": "未测"}
    apply_ocr_text(row, "凭证号记-1 金额100", "发票.pdf")
    assert row["supportingDoc"].startswith("[OCR]")
    assert row["checks"] == [False, False, False, False, False]
    assert "发票.pdf" in row["remark"]
    again = dict(row)
    apply_ocr_text(again, "第二次", "发票.pdf")
    assert again["supportingDoc"].count("[OCR]") == 1
    filled = {"supportingDoc": "已有说明", "checks": [True, False, False, False, False]}
    apply_ocr_text(filled, "新识别", "a.pdf")
    assert filled["supportingDoc"].startswith("已有说明")
    assert filled["checks"][0] is True


def _credit_sample() -> dict:
    return {
        "voucher_no": "记-贷",
        "voucher_date": "2025-06-02",
        "debit_amount": None,
        "credit_amount": "40",
        "summary": "回款",
        "line_fp": "fp-c",
        "voucher_key": "k-c",
        "counterpart_account": "1122",
    }


def test_each_sheet_keeps_its_own_fields_and_leaves_checks_untested():
    sample = _sample("记-9", "fp-9", "80")
    g8, _ = merge_sheet_rows(None, [sample], shape="array", row_style="g8", phase="final", batch_id="b")
    row = json.loads(g8)[0]
    assert row["voucherNo"] == "记-9"
    assert row["check1OriginalComplete"] is None
    assert row["isAbnormal"] is False
    g11, _ = merge_sheet_rows(None, [sample], shape="array", row_style="g11", phase="final", batch_id="b")
    assert json.loads(g11)[0]["creditAmount"] == -80
    assert json.loads(g11)[0]["check1"] is None
    l2, _ = merge_sheet_rows(None, [sample], shape="array", row_style="l2", phase="final", batch_id="b")
    assert json.loads(l2)[0]["date"] == "2025-06-01"
    assert json.loads(l2)[0]["check1"] is False
    h1, _ = merge_sheet_rows(None, [sample], shape="array", row_style="h1", phase="final", batch_id="b")
    assert json.loads(h1)[0]["originalCost"] == 80
    assert json.loads(h1)[0]["conclusion"] == ""
    assert json.loads(h1)[0]["expenseOrCapital"] == ""
    i1, _ = merge_sheet_rows(None, [sample], shape="array", row_style="i1", phase="final", batch_id="b")
    assert json.loads(i1)[0]["entryAmount"] == 80
    assert json.loads(i1)[0]["acquisitionMethod"] == ""
    assert json.loads(i1)[0]["checkConclusion"] == ""
    k12, _ = merge_sheet_rows(None, [_credit_sample()], shape="array", row_style="k12", phase="final", batch_id="b")
    assert json.loads(k12)[0]["creditAmount"] == 40
    assert json.loads(k12)[0]["checks"] == [False, False, False, False, False]
    k13, _ = merge_sheet_rows(None, [sample], shape="array", row_style="k13", phase="final", batch_id="b")
    assert json.loads(k13)[0]["debitAmount"] == 80
    assert json.loads(k13)[0]["expenseItem"] == "测试"


def test_debit_sheet_skips_credit_lines_and_wrapped_object_is_refused():
    text, stats = merge_sheet_rows(
        None, [_credit_sample()], shape="array", row_style="g2_debit", phase="final", batch_id="b", side="debit",
    )
    assert json.loads(text) == []
    assert stats["added"] == 0
    credit, credit_stats = merge_sheet_rows(
        None, [_sample("记-9", "fp-9", "80"), _credit_sample()],
        shape="array", row_style="g2_credit", phase="final", batch_id="b", side="credit",
    )
    rows = json.loads(credit)
    assert credit_stats["added"] == 1
    assert rows[0]["amount"] == 40
    assert rows[0]["check1DocsComplete"] is None
    assert rows[0]["auditConclusion"] == ""
    with pytest.raises(ValueError, match="未改写"):
        merge_sheet_rows(
            json.dumps({"version": 2, "rows": []}),
            [_sample("记-9", "fp-9")],
            shape="array", row_style="g8", phase="final", batch_id="b",
        )


def test_e1_pack_splits_sides_and_keeps_sampling_meta():
    existing = {"sampling": {"sampleSize": 3}, "coverage": {"bookDebitAmount": 9}, "debitRows": [], "creditRows": []}
    text, stats = merge_sheet_rows(
        json.dumps(existing),
        [_sample("记-借", "fp-d", "-12"), _credit_sample()],
        shape="e1_pack", row_style="e1", phase="final", batch_id="b",
    )
    payload = json.loads(text)
    assert payload["sampling"]["sampleSize"] == 3
    assert payload["coverage"]["bookDebitAmount"] == 9
    assert payload["debitRows"][0]["debitAmount"] == -12
    assert payload["debitRows"][0]["isAbnormal"] == ""
    assert payload["creditRows"][0]["creditAmount"] == 40
    assert payload["creditRows"][0]["isProperlyApproved"] == ""
    assert stats["added"] == 2
    with pytest.raises(ValueError, match="未改写"):
        merge_sheet_rows("[]", [_sample("记-1", "fp-1")], shape="e1_pack", row_style="e1", phase="final", batch_id=None)


def test_remaining_sheets_follow_their_own_rows():
    debit = _sample("记-借", "fp-d", "-12")
    credit = _credit_sample()
    d3, _ = merge_sheet_rows(None, [debit], shape="array", row_style="d3", phase="final", batch_id="b")
    assert json.loads(d3)[0]["checkItems"] == [False, False, False, False, False]
    assert json.loads(d3)[0]["isAbnormal"] == ""
    purchase, _ = merge_sheet_rows(None, [debit], shape="array", row_style="f2_purchase", phase="final", batch_id="b")
    assert json.loads(purchase)[0]["amount"] == -12
    assert json.loads(purchase)[0]["invCategory"] == ""
    assert json.loads(purchase)[0]["abnormalOverride"] is None
    material, _ = merge_sheet_rows(None, [credit], shape="array", row_style="f2_material", phase="final", batch_id="b")
    assert json.loads(material)[0]["amount"] == 40
    blanks = [{"id": f"blank-{i}", "date": "", "voucherNo": "", "itemContent": "", "debitAmount": 0,
               "creditAmount": 0, "adjustmentReason": "", "reasonAdequate": ""} for i in range(2)]
    f5, f5_stats = merge_sheet_rows(
        json.dumps(blanks), [debit], shape="array", row_style="f5", phase="final", batch_id="b",
    )
    assert [row["voucherNo"] for row in json.loads(f5)] == ["记-借"]
    assert json.loads(f5)[0]["reasonAdequate"] == ""
    assert f5_stats["added"] == 1
    g10, _ = merge_sheet_rows(
        json.dumps({"version": 2, "rows": []}), [debit], shape="g10_pack", row_style="g10", phase="final", batch_id="b",
    )
    packed = json.loads(g10)
    assert packed["version"] == 2
    assert packed["rows"][0]["check1OriginalComplete"] is None
    assert packed["rows"][0]["isAbnormal"] is False
    h2, _ = merge_sheet_rows(None, [credit], shape="array", row_style="h2_dec", phase="final", batch_id="b")
    assert json.loads(h2)[0]["decreaseType"] == ""
    assert json.loads(h2)[0]["transferToFaAmount"] == 0
    assert json.loads(h2)[0]["otherDecreaseAmount"] == 40
    assert json.loads(h2)[0]["samplingStatus"] == "待检查"
    assert json.loads(h2)[0]["auditConclusion"] == ""
    h6, _ = merge_sheet_rows(None, [credit], shape="array", row_style="h6", phase="final", batch_id="b")
    assert json.loads(h6)[0]["clearingIncome"] == 40
    assert json.loads(h6)[0]["originalCost"] == 0
    k10, _ = merge_sheet_rows(None, [credit], shape="array", row_style="k10", phase="final", batch_id="b")
    assert json.loads(k10)[0]["classificationCorrect"] == "不适用"
    assert json.loads(k10)[0]["checkAmount"] == 40
    i1_dec, _ = merge_sheet_rows(None, [credit], shape="array", row_style="i1_dec", phase="final", batch_id="b")
    assert json.loads(i1_dec)[0]["originalCost"] == 40
    assert json.loads(i1_dec)[0]["disposalMethod"] == ""
    assert json.loads(i1_dec)[0]["conclusion"] == ""

    existing = [{
        "rowId": "done", "voucherNo": "已核", "check1OriginalComplete": True,
        "supportingDocDesc": "", "_gt": {"src": ["engine"], "ph": "final", "lfp": "done-fp"},
    }]
    text, stats = merge_sheet_rows(
        json.dumps(existing), [_sample("记-2", "fp-2")],
        shape="array", row_style="g8", phase="final", batch_id="b",
    )
    rows = json.loads(text)
    assert rows[0]["voucherNo"] == "已核"
    assert rows[1]["voucherNo"] == "记-2"
    assert stats["replaced"] == 0


def test_period_split_and_remaining_hosts_do_not_conclude():
    from app.services.voucher_sampling_batch import BATCH_TARGETS

    current_sample = _sample("记-本", "fp-now")
    later = dict(_sample("记-后", "fp-later"), voucher_date="2026-01-15")
    current, _ = merge_sheet_rows(
        None, [current_sample, later], shape="array", row_style="d3", phase="final", batch_id="b",
        period="current", period_end="2025-12-31",
    )
    post, _ = merge_sheet_rows(
        None, [current_sample, later], shape="array", row_style="d3", phase="final", batch_id="b",
        period="post", period_end="2025-12-31",
    )
    assert [row["voucherNo"] for row in json.loads(current)] == ["记-本"]
    assert [row["voucherNo"] for row in json.loads(post)] == ["记-后"]
    h4, _ = merge_sheet_rows(None, [current_sample], shape="array", row_style="h4_add", phase="final", batch_id="b")
    assert json.loads(h4)[0]["checks"]["check1"] is False
    assert json.loads(h4)[0]["voucherResult"] == "已抽凭"
    assert json.loads(h4)[0]["conclusion"] == ""
    staff, _ = merge_sheet_rows(None, [current_sample], shape="array", row_style="i2_staff", phase="final", batch_id="b")
    assert json.loads(staff)[0]["conclusion"] == "待核实"
    assert "认定" not in json.loads(staff)[0]["conclusion"]
    targeted, _ = merge_sheet_rows(None, [current_sample], shape="array", row_style="targeted", phase="final", batch_id="b")
    assert json.loads(targeted)[0]["check1"] == ""
    assert json.loads(targeted)[0]["projectName"] == ""
    assert json.loads(targeted)[0]["isAbnormal"] == ""
    assert "K10-5-check-rows" not in {item.item_id for item in BATCH_TARGETS}
    assert "D3-vc-post-rows" in {item.item_id for item in BATCH_TARGETS}
    assert "J1-8-post-period" in {item.item_id for item in BATCH_TARGETS}
    by_item = {item.item_id: item for item in BATCH_TARGETS}
    assert by_item["G5-12-voucher-check"].post_key == "postPeriodRows"
    assert by_item["K1-12-voucher-check"].post_key == "postCollectionRows"
    assert by_item["N2-11-voucher-check"].post_key == ""
    assert by_item["J1-8-voucher-check"].period == "current"
    assert by_item["J1-8-voucher-check"].debit_key == "postCollectionRows"
    assert by_item["J1-8-voucher-check"].post_key == ""
    assert by_item["J1-8-post-period"].period == "post"


def test_occurrence_splits_post_period_and_keeps_the_rest_of_the_pack():
    current = _sample("记-本", "fp-now")
    later = dict(_sample("记-后", "fp-later"), voucher_date="2026-01-15")
    existing = {"criteria": {"sampleSize": 3}, "auditNote": "保留", "occurrenceRows": [], "postCollectionRows": []}
    text, stats = merge_sheet_rows(
        json.dumps(existing), [current, later],
        shape="occurrence", row_style="k1", phase="final", batch_id="b",
        post_key="postCollectionRows", period_end="2025-12-31",
    )
    payload = json.loads(text)
    assert [row["voucherNo"] for row in payload["occurrenceRows"]] == ["记-本"]
    assert [row["voucherNo"] for row in payload["postCollectionRows"]] == ["记-后"]
    assert payload["criteria"]["sampleSize"] == 3
    assert payload["auditNote"] == "保留"
    assert stats["added"] == 2
    undated, _ = merge_sheet_rows(
        json.dumps(existing), [current, later],
        shape="occurrence", row_style="k1", phase="final", batch_id="b",
        post_key="postCollectionRows",
    )
    packed = json.loads(undated)
    assert [row["voucherNo"] for row in packed["occurrenceRows"]] == ["记-本", "记-后"]
    assert packed["postCollectionRows"] == []


def test_j1_keeps_post_period_out_of_the_payroll_pack():
    credit = _credit_sample()
    debit = _sample("记-发", "fp-pay", "30")
    later = dict(_credit_sample(), voucher_no="记-后", line_fp="fp-later", voucher_date="2026-02-01")
    text, stats = merge_sheet_rows(
        None, [credit, debit, later],
        shape="occurrence", row_style="k1", phase="final", batch_id="b",
        period="current", period_end="2025-12-31", debit_key="postCollectionRows",
    )
    payload = json.loads(text)
    assert [row["voucherNo"] for row in payload["occurrenceRows"]] == ["记-贷"]
    assert [row["voucherNo"] for row in payload["postCollectionRows"]] == ["记-发"]
    assert stats["added"] == 2
    post, post_stats = merge_sheet_rows(
        None, [credit, debit, later],
        shape="array", row_style="k1", phase="final", batch_id="b",
        period="post", period_end="2025-12-31",
    )
    assert [row["voucherNo"] for row in json.loads(post)] == ["记-后"]
    assert post_stats["added"] == 1


def test_party_category_and_names_follow_the_sheet():
    customer = dict(
        _sample("记-客", "fp-c", "80"),
        party_name="甲公司", party_aux_type="客户", account_code="100201",
    )
    d3, _ = merge_sheet_rows(None, [customer], shape="array", row_style="d3", phase="final", batch_id="b")
    assert json.loads(d3)[0]["customerName"] == "甲公司"
    staff = dict(customer, party_aux_type="职员", party_name="张三")
    d2, _ = merge_sheet_rows(None, [staff], shape="array", row_style="d2", phase="final", batch_id="b")
    assert json.loads(d2)[0]["customerName"] == ""
    ambiguous = dict(customer, party_ambiguous=True)
    text, _ = merge_occurrence_rows(None, [ambiguous], phase="final", batch_id="b")
    assert json.loads(text)["occurrenceRows"][0]["debtorName"] == ""
    named, _ = merge_occurrence_rows(None, [customer], phase="final", batch_id="b")
    assert json.loads(named)["occurrenceRows"][0]["debtorName"] == "甲公司"
    cash = dict(_sample("记-现", "fp-cash"), account_code="1001")
    other = dict(_credit_sample(), account_code="101201")
    pack, _ = merge_sheet_rows(
        None, [cash, other], shape="e1_pack", row_style="e1", phase="final", batch_id="b",
    )
    body = json.loads(pack)
    assert body["debitRows"][0]["accountCategory"] == "cash"
    assert body["creditRows"][0]["accountCategory"] == "other"
    purchase = dict(customer, party_aux_type="供应商")
    f2, _ = merge_sheet_rows(None, [purchase], shape="array", row_style="f2_purchase", phase="final", batch_id="b")
    assert json.loads(f2)[0]["party"] == "甲公司"
    assert json.loads(f2)[0]["invCategory"] == ""
    blocked = dict(_sample("记-摊", "fp-i4"), account_name="长期待摊费用")
    i4, _ = merge_sheet_rows(None, [blocked], shape="array", row_style="targeted", phase="final", batch_id="b")
    assert json.loads(i4)[0]["projectName"] == ""
    research = dict(_sample("记-研", "fp-i6"), account_name="研发费用")
    i6, _ = merge_sheet_rows(None, [research], shape="array", row_style="targeted", phase="final", batch_id="b")
    assert json.loads(i6)[0]["projectName"] == ""
    detail = dict(_sample("记-项", "fp-i3"), account_name="生产线改造")
    i3, _ = merge_sheet_rows(None, [detail], shape="array", row_style="targeted", phase="final", batch_id="b")
    assert json.loads(i3)[0]["projectName"] == "生产线改造"
    asset = dict(
        _sample("记-房", "fp-h3"),
        party_name="乙公司", party_aux_type="往来单位",
        counterpart_account="1604", counterpart_account_name="在建工程",
    )
    h3, _ = merge_sheet_rows(None, [asset], shape="array", row_style="h3_cost", phase="final", batch_id="b")
    assert json.loads(h3)[0]["assetName"] == "乙公司"
    coded = dict(_sample("记-码", "fp-code", "12"), counterpart_account="1604", counterpart_account_name="1604")
    fair, _ = merge_sheet_rows(None, [coded], shape="array", row_style="h3_fair", phase="final", batch_id="b")
    assert json.loads(fair)[0]["assetName"] == "测试"


def test_remaining_hosts_use_their_own_sheets():
    from app.services.voucher_sampling_batch import BATCH_TARGETS

    current = _sample("记-本", "fp-now")
    later_debit = dict(_sample("记-后借", "fp-ld", "30"), voucher_date="2026-01-15")
    later_credit = dict(_credit_sample(), voucher_no="记-后贷", line_fp="fp-lc", voucher_date="2026-01-15")
    period, _ = merge_sheet_rows(
        None, [current, later_debit, later_credit],
        shape="array", row_style="d7", phase="final", batch_id="b",
        period="d7_period", period_end="2025-12-31",
    )
    post, _ = merge_sheet_rows(
        None, [current, later_debit, later_credit],
        shape="array", row_style="d7_post", phase="final", batch_id="b",
        side="debit", period="post", period_end="2025-12-31",
    )
    assert [row["voucherNo"] for row in json.loads(period)] == ["记-本", "记-后贷"]
    assert "creditAmount" in json.loads(period)[0]
    assert [row["voucherNo"] for row in json.loads(post)] == ["记-后借"]
    assert "creditAmount" not in json.loads(post)[0]
    assert json.loads(post)[0]["isAbnormal"] is False
    existing = {"sampling": {"sampleSize": 2}, "samples": [], "statNote": "保留"}
    packed, _ = merge_sheet_rows(
        json.dumps(existing), [dict(current, account_name="合同履约成本", counterpart_account_name="银行存款")],
        shape="sample_pack", row_style="f2_56", phase="final", batch_id="b",
    )
    body = json.loads(packed)
    assert body["sampling"]["sampleSize"] == 2
    assert body["statNote"] == "保留"
    assert body["samples"][0]["allocMonth"] == "2025-06-01"
    assert body["samples"][0]["accountDetail"] == "合同履约成本"
    assert body["samples"][0]["isAbnormal"] == ""
    g6, _ = merge_sheet_rows(
        None, [current, later_debit], shape="g6_rows", row_style="g6", phase="final", batch_id="b",
        period_end="2025-12-31",
    )
    periods = {row["voucherNo"]: row["period"] for row in json.loads(g6)}
    assert periods == {"记-本": "occurrence", "记-后借": "post"}
    assert json.loads(g6)[0]["checkOriginal"] == ""
    h10, _ = merge_sheet_rows(None, [current], shape="array", row_style="h10", phase="final", batch_id="b")
    assert json.loads(h10)[0]["auditConclusion"] == ""
    assert json.loads(h10)[0]["approvalProcess"] == ""
    material, _ = merge_sheet_rows(
        None, [dict(current, account_name="研发支出")], shape="array", row_style="i2_material", phase="final", batch_id="b",
    )
    assert json.loads(material)[0]["projectName"] == ""
    assert json.loads(material)[0]["conclusion"] == ""
    ids = {item.item_id for item in BATCH_TARGETS}
    for item_id in (
        "D2-vc-post-rows", "F1-vc-post-rows", "D7-7-period-rows", "D7-7-post-rows",
        "F2-56-rows", "F3-7-subsequent-rows", "G3-4-subsequent-rows", "G6-15-rows",
        "G7-18-rows", "H8-12-rows", "H10-check-rows", "I2-8-rows", "I2-11-rows", "I2-12-rows",
    ):
        assert item_id in ids
    assert "K10-5-check-rows" not in ids
    g4, _ = merge_sheet_rows(
        None, [current, _credit_sample()], shape="array", row_style="g4", phase="final", batch_id="b",
    )
    g4_rows = json.loads(g4)
    assert [row["section"] for row in g4_rows] == ["debit", "credit"]
    assert g4_rows[0]["isAbnormal"] is True
    assert g4_rows[0]["checkOriginalComplete"] is False
    again, stats = merge_sheet_rows(g4, [current], shape="array", row_style="g4", phase="final", batch_id="b2")
    assert stats["replaced"] == 2
    assert [row["voucherNo"] for row in json.loads(again)] == ["记-本"]
    d6_now, _ = merge_sheet_rows(
        None, [current, later_debit], shape="array", row_style="d6", phase="final", batch_id="b",
        period="current", period_end="2025-12-31",
    )
    assert [row["voucherNo"] for row in json.loads(d6_now)] == ["记-本"]
    assert json.loads(d6_now)[0]["isAbnormal"] == "否"
    walk, _ = merge_sheet_rows(
        None, [_credit_sample()], shape="array", row_style="d4_walk", phase="final", batch_id="b",
    )
    item = json.loads(walk)[0]
    assert item["voucher"]["number"] == "记-贷"
    assert item["voucher"]["amount"] == 40
    assert item["conclusion"] == ""
    h1, _ = merge_sheet_rows(None, [_credit_sample()], shape="array", row_style="h1_dec", phase="final", batch_id="b")
    assert json.loads(h1)[0]["originalCost"] == 40
    assert json.loads(h1)[0]["isAbnormal"] == "N"
    assert json.loads(h1)[0]["conclusion"] == ""
    ids = {item.item_id for item in BATCH_TARGETS}
    for item_id in ("G4-13-rows", "D4-14-transactions", "D6-6-block1-rows", "D6-6-block2-rows", "H1-8-rows"):
        assert item_id in ids
    assert "K10-5-check-rows" not in ids


def test_detail_litigation_amort_and_cutoff_follow_the_page():
    from app.services.voucher_sampling_batch import BATCH_TARGETS

    note = dict(
        _sample("记-票", "fp-d5", "80"),
        counterpart_account="1121", counterpart_account_name="应收票据",
        account_name="应收票据",
    )
    named = dict(note, counterpart_account_name="丙公司")
    d5, _ = merge_sheet_rows(None, [named], shape="array", row_style="d5", phase="final", batch_id="b")
    row = json.loads(d5)[0]
    assert row["category"] == "应收票据"
    assert row["itemName"] == "丙公司"
    assert row["periodIncrease"] == 80
    assert row["periodDecrease"] == 0
    assert row["endAudited"] == 80
    assert row["eclStage"] == ""
    assert row["remark"] == "抽凭: 记-票"
    same_code, _ = merge_sheet_rows(
        None, [dict(note, counterpart_account_name="1121")],
        shape="array", row_style="d5", phase="final", batch_id="b",
    )
    assert json.loads(same_code)[0]["itemName"] == "1121"

    case, _ = merge_sheet_rows(
        None, [dict(_credit_sample(), account_name="预计负债")],
        shape="array", row_style="k5", phase="final", batch_id="b",
    )
    litigation = json.loads(case)[0]
    assert litigation["caseName"] == "回款"
    assert litigation["amount"] == 40
    assert litigation["stage"] == ""
    assert litigation["lossLikelihood"] == ""
    assert litigation["estimatedLoss"] == 0
    assert litigation["recognition"] == ""
    assert litigation["voucherRef"] == "记-贷"
    assert "待结合律师意见" in litigation["remark"]
    debit_case, _ = merge_sheet_rows(
        None, [dict(_sample("记-借", "fp-k5d", "10"), credit_amount=0)],
        shape="array", row_style="k5", phase="final", batch_id="b",
    )
    assert json.loads(debit_case)[0]["amount"] == 10
    assert json.loads(debit_case)[0]["voucherRef"] == "记-借"
    kept = [{
        "rowId": "old", "caseName": "旧案", "stage": "一审", "amount": 1, "voucherRef": "记-旧",
        "lossLikelihood": "", "estimatedLoss": 0, "remark": "抽凭引擎回填，待结合律师意见判断败诉可能性",
        "_gt": {"src": ["engine"], "ph": "final", "lfp": "old-fp"},
    }]
    merged, stats = merge_sheet_rows(
        json.dumps(kept), [_credit_sample()], shape="array", row_style="k5", phase="final", batch_id="b",
    )
    assert stats["replaced"] == 0
    assert json.loads(merged)[0]["stage"] == "一审"
    assert json.loads(merged)[1]["voucherRef"] == "记-贷"

    supplier = dict(_sample("记-摊", "fp-k8"), party_name="丁公司", party_aux_type="供应商")
    amort, _ = merge_sheet_rows(None, [supplier], shape="array", row_style="k8_amort", phase="final", batch_id="b")
    contract = json.loads(amort)[0]
    assert contract["projectName"] == "测试"
    assert contract["counterparty"] == "丁公司"
    assert contract["contractAmount"] == 0
    assert contract["startDate"] == ""
    assert contract["conclusion"] == ""
    assert contract["voucherIndex"] == "凭证 记-摊 / 2025-06-01"
    staff = dict(supplier, party_aux_type="职员", party_name="张三")
    empty_party, _ = merge_sheet_rows(None, [staff], shape="array", row_style="k8_amort", phase="final", batch_id="b")
    assert json.loads(empty_party)[0]["counterparty"] == ""

    cutoff, _ = merge_sheet_rows(None, [_sample("记-截", "fp-cut")], shape="array", row_style="cutoff", phase="final", batch_id="b")
    cut = json.loads(cutoff)[0]
    assert cut["recordDate"] == "2025-06-01"
    assert cut["amount"] == 10
    assert cut["documentDate"] == ""
    assert cut["documentAmount"] == 0
    assert cut["belongPeriod"] == ""
    assert cut["recordPeriod"] == "2025-06"
    assert "conclusion" not in cut
    k8cut, _ = merge_sheet_rows(None, [_sample("记-费", "fp-k8c")], shape="array", row_style="k8_cutoff", phase="final", batch_id="b")
    fee = json.loads(k8cut)[0]
    assert fee["bookDate"] == "2025-06-01"
    assert fee["sourceVoucherNo"] == ""
    assert fee["sourceAmount"] == 0
    assert fee["conclusion"] == ""
    assert fee["accountCode"] == "6601"

    deriv_blank = [{
        "id": "blank", "seq": 1, "date": "", "voucherNo": "", "businessContent": "",
        "debitAmount": 0, "creditAmount": 0, "conclusion": "",
    }]
    deriv, _ = merge_sheet_rows(
        json.dumps(deriv_blank),
        [dict(_sample("记-衍", "fp-g1"), account_code="1101", account_name="交易性金融资产",
              counterpart_account="1002", counterpart_account_name="银行存款")],
        shape="array", row_style="g1_deriv", phase="final", batch_id="b",
    )
    tool = json.loads(deriv)
    assert len(tool) == 1
    assert tool[0]["detailAccount"] == "1101 交易性金融资产"
    assert tool[0]["counterAccount"] == "1002 银行存款"
    assert tool[0]["conclusion"] == ""

    sample_row, _ = merge_sheet_rows(None, [_sample("记-处", "fp-g7")], shape="array", row_style="g7_sample", phase="final", batch_id="b")
    picked = json.loads(sample_row)[0]
    assert picked["source"] == "抽凭"
    assert picked["conclusion"] == ""
    assert picked["remark"] == ""
    assert picked["debitAmount"] == 10

    flow = {"bank": "工行", "accountNo": "001", "statementLines": [{"id": "s1"}], "bookToBank": [{"id": "c1"}], "journalLines": []}
    journal, _ = merge_sheet_rows(
        json.dumps(flow), [_sample("记-流", "fp-e1j")],
        shape="e1_journal", row_style="e1_journal", phase="final", batch_id="b",
    )
    packed = json.loads(journal)
    assert packed["bank"] == "工行"
    assert packed["statementLines"] == [{"id": "s1"}]
    assert packed["bookToBank"] == [{"id": "c1"}]
    assert packed["journalLines"][0]["voucherNo"] == "记-流"
    assert packed["journalLines"][0]["counterparty"] == ""
    assert packed["journalLines"][0]["counterAccount"] == "1002"
    with pytest.raises(ValueError, match="未改写"):
        merge_sheet_rows("[]", [_sample("记-流", "fp-e1j")], shape="e1_journal", row_style="e1_journal", phase="final", batch_id="b")

    ids = {item.item_id for item in BATCH_TARGETS}
    for item_id in (
        "D5-2-rows", "K5-6-rows", "K8-5-amort-rows", "K8-6-rows", "I2-13-rows", "I6-5-rows",
        "G1-14-vouchers", "G7-10-voucher-samples", "G7-11-voucher-samples", "G7-12-voucher-samples",
        "E1-bank-flow-pack",
    ):
        assert item_id in ids
    by_item = {item.item_id: item for item in BATCH_TARGETS}
    assert by_item["G7-11-voucher-samples"].mirror_conclusion is True
    assert by_item["G1-14-vouchers"].mirror_conclusion is False
    assert "K10-5-check-rows" not in ids
    assert "L8-5-pre-period-row-0" not in ids


def test_k3_backward_cutoff_and_l8_follow_the_page():
    from app.services.voucher_sampling_batch import BATCH_TARGETS, plan_indexed_writes

    sample = dict(
        _sample("记-挂", "fp-k3"),
        party_name="甲公司", party_aux_type="供应商",
        counterpart_account="1002", counterpart_account_name="银行存款",
    )
    anchors = [
        {"rowId": "lo-1", "counterparty": "甲公司"},
        {"rowId": "lo-2", "counterparty": "乙公司"},
    ]
    matched, _ = merge_sheet_rows(
        None, [sample], shape="array", row_style="k3_voucher", phase="final", batch_id="b", anchors=anchors,
    )
    row = json.loads(matched)[0]
    assert row["targetRowId"] == "lo-1"
    assert row["counterparty"] == "甲公司"
    assert row["counterpartAccountName"] == "银行存款"
    assert row["checkResult"] == ""
    assert row["debitAmount"] == 10
    ambiguous = anchors + [{"rowId": "lo-3", "counterparty": "甲公司"}]
    loose, _ = merge_sheet_rows(
        None, [sample], shape="array", row_style="k3_voucher", phase="final", batch_id="b", anchors=ambiguous,
    )
    assert json.loads(loose)[0]["targetRowId"] == ""
    kept = [{
        "rowId": "old", "targetRowId": "lo-1", "counterparty": "甲公司", "voucherNo": "记-旧",
        "checkResult": "已核对合同", "debitAmount": 1, "creditAmount": 0,
        "_gt": {"src": ["engine"], "ph": "final", "lfp": "old-fp"},
    }]
    again, stats = merge_sheet_rows(
        json.dumps(kept), [sample], shape="array", row_style="k3_voucher", phase="final", batch_id="b", anchors=anchors,
    )
    assert stats["replaced"] == 0
    assert json.loads(again)[0]["checkResult"] == "已核对合同"

    backward, _ = merge_sheet_rows(
        None, [_sample("记-单", "fp-back")], shape="array", row_style="cutoff", phase="final", batch_id="b",
    )
    cut = json.loads(backward)[0]
    assert cut["documentDate"] == ""
    assert cut["documentAmount"] == 0
    assert cut["recordDate"] == "2025-06-01"

    later = dict(_sample("记-后", "fp-l8"), voucher_date="2026-01-08", counterpart_account_name="银行存款")
    current_row, _ = merge_sheet_rows(
        None, [_sample("记-前", "fp-l8a"), later], shape="array", row_style="l8_cutoff", phase="final", batch_id="b",
        period="current", period_end="2025-12-31",
    )
    post_row, _ = merge_sheet_rows(
        None, [_sample("记-前", "fp-l8a"), later], shape="array", row_style="l8_cutoff", phase="final", batch_id="b",
        period="post", period_end="2025-12-31",
    )
    assert [item["voucherNo"] for item in json.loads(current_row)] == ["记-前"]
    assert json.loads(current_row)[0]["paymentNo"] == ""
    assert json.loads(current_row)[0]["voucherAmount"] == 10
    assert json.loads(current_row)[0]["counterAccount"] == "1002"
    assert [item["voucherNo"] for item in json.loads(post_row)] == ["记-后"]
    filled = dict(json.loads(current_row)[0], paymentNo="支-1", paymentAmount=10)
    kept_doc, doc_stats = merge_sheet_rows(
        json.dumps([filled]), [_sample("记-新", "fp-new")],
        shape="array", row_style="l8_cutoff", phase="final", batch_id="b",
    )
    assert doc_stats["replaced"] == 0
    assert json.loads(kept_doc)[0]["paymentNo"] == "支-1"
    writes, deletes = plan_indexed_writes(
        "L8-5-pre-period-row-",
        json.loads(current_row),
        ["L8-5-pre-period-row-0", "L8-5-pre-period-row-1", "L8-5-post-period-row-0", "其他"],
    )
    assert [item_id for item_id, _text in writes] == ["L8-5-pre-period-row-0"]
    assert deletes == ["L8-5-pre-period-row-1"]
    ids = {item.item_id for item in BATCH_TARGETS}
    for item_id in (
        "K3-5-row-vouchers", "K3-6-row-vouchers", "I2-14-rows", "I6-6-rows", "K8-7-rows",
        "L8-5-pre-period", "L8-5-post-period",
    ):
        assert item_id in ids
    assert "K10-5-check-rows" not in ids
    by_item = {item.item_id: item for item in BATCH_TARGETS}
    assert by_item["L8-5-post-period"].period == "post"
    assert by_item["L8-5-post-period"].index_prefix == "L8-5-post-period-row-"
