"""一键抽凭截止行样式（spec voucher-sampling-subject-rules 任务 6，需求 R3.2 / R4.6 / R4.11 / R4.12）。

- 截止行（cutoff / k8_cutoff / l8_cutoff / d4_cutoff）金额按分录实际发生方取，贷方分录不写 0；
- 及时 / 跨期 / 结论类字段留空，由页面按单据日期判定；
- 行元数据 `_gt.why` 记选取原因，没有原因不写该键；
- D4-17 / D4-18 行与前端共用样例 `fixtures/voucher_sampling_d4_cutoff_rows.json` 一致（前端
  `d4CutoffBatchRowsRoundtrip.spec.ts` 用同一份样例验页面读入再保存不丢字段）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.voucher_sampling_batch import merge_sheet_rows
from app.services.voucher_sampling_batch_targets import target_by_item
from app.services.voucher_sampling_rows import build_sample_row

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "voucher_sampling_d4_cutoff_rows.json"
CUTOFF_STYLES = ("cutoff", "k8_cutoff", "l8_cutoff", "d4_cutoff")
AMOUNT_FIELD = {"cutoff": "amount", "k8_cutoff": "amount", "l8_cutoff": "voucherAmount", "d4_cutoff": "voucherAmount"}


def _line(debit, credit, **extra) -> dict:
    return {"voucher_no": "记-1", "voucher_date": "2025-12-30", "debit_amount": debit, "credit_amount": credit,
            "summary": "收入", "line_fp": "fp-1", "voucher_key": "vk-1", "account_code": "6001", **extra}


def _row(style: str, sample: dict) -> dict:
    return build_sample_row(sample, style=style, phase="final", batch_id="b", index=0)


@pytest.mark.parametrize("style", CUTOFF_STYLES)
@pytest.mark.parametrize(("debit", "credit", "expected"), [
    ("0", "40", 40),          # 贷方分录（收入、冲回、利息收入）原先写成 0
    (None, "40", 40),
    ("25", "0", 25),
    ("-300", "0", -300),      # 红字借方保留符号
    ("0", "-12.5", -12.5),
])
def test_cutoff_amount_follows_the_actual_side(style, debit, credit, expected):
    assert _row(style, _line(debit, credit))[AMOUNT_FIELD[style]] == expected


def test_k8_cutoff_leaves_timely_cross_and_conclusion_blank():
    row = _row("k8_cutoff", _line("0", "88"))
    assert row["isTimely"] is None and row["isCross"] is None and row["conclusion"] == ""
    assert row["sourceDate"] == "" and row["sourceVoucherNo"] == "" and row["sourceAmount"] == 0


@pytest.mark.parametrize("style", CUTOFF_STYLES)
def test_cutoff_rows_write_no_judgement(style):
    row = _row(style, _line("0", "40"))
    for key in ("isTimely", "isCross", "isCutoff"):
        assert row.get(key) is None, (style, key)
    assert str(row.get("conclusion") or "") == ""


def test_d4_rows_match_the_shared_fixture():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    built = [build_sample_row(dict(s), style="d4_cutoff", phase=data["phase"], batch_id=data["batch_id"], index=i)
             for i, s in enumerate(data["samples"])]
    assert built == data["rows"]
    row = built[0]
    assert row["voucherAmount"] == 125000.5 and row["voucherProduct"] == "销售甲产品"
    assert all(row[k] in ("", 0) for k in ("deliveryDate", "deliveryNo", "deliveryProduct", "deliveryQty",
                                           "deliveryAmount"))
    assert row["isCutoff"] is None


def test_meta_why_written_only_when_present():
    assert _row("d4_cutoff", _line("0", "1", why="mus"))["_gt"]["why"] == "mus"
    for sample in (_line("0", "1"), _line("0", "1", why=""), _line("0", "1", why=None)):
        assert "why" not in _row("d4_cutoff", sample)["_gt"]
    assert _row("k1", _line("1", "0", why="key"))["_gt"]["why"] == "key"
    assert "why" not in _row("k1", _line("1", "0"))["_gt"]


def test_d4_targets_follow_the_page():
    for item_id, side in (("D4-17-rows", "pre"), ("D4-18-rows", "post")):
        target = target_by_item(item_id)
        assert (target.wp_code, target.shape, target.row_style, target.kind) == ("D4", "array", "d4_cutoff", "cutoff")
        assert target.cutoff_side == side and target.sub_accounts == ("6001",)


def test_d4_resample_keeps_rows_the_auditor_traced():
    old = json.loads(FIXTURE.read_text(encoding="utf-8"))["rows"]
    traced = dict(old[0], deliveryDate="2026-01-03", deliveryNo="FH-9")
    noted = dict(old[1], remark="已电话确认")
    for kept_row in (traced, noted):
        text, stats = merge_sheet_rows(
            json.dumps([kept_row]), [_line("0", "5", line_fp="fp-new")], shape="array", row_style="d4_cutoff",
            phase="final", batch_id="b2", write_mode="replace",
        )
        rows = json.loads(text)
        assert stats["replaced"] == 0 and rows[0] == kept_row and rows[1]["voucherAmount"] == 5
    untouched, stats = merge_sheet_rows(
        json.dumps([old[0]]), [_line("0", "5", line_fp="fp-new")], shape="array", row_style="d4_cutoff",
        phase="final", batch_id="b2", write_mode="replace",
    )
    assert stats["replaced"] == 1 and [r["_gt"]["lfp"] for r in json.loads(untouched)] == ["fp-new"]
