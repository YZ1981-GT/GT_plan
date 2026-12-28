"""抽凭台账组装、正向筛选、导出、填充（spec voucher-sampling-ledger-evidence 任务 3–5，不连库部分）。"""

from __future__ import annotations

import io
import json
from decimal import Decimal
from types import SimpleNamespace

from openpyxl import load_workbook

from app.services.voucher_identity import VoucherKey, line_fingerprint
from app.services.voucher_sampling_ledger import (
    AMBIGUOUS,
    NOT_IN_LEDGER,
    ROW_MISSING,
    assemble,
    collect_places,
    match_vouchers,
    select_batches,
)
from app.services.voucher_sampling_ledger_evidence import fill_payload
from app.services.voucher_sampling_ledger_export import LINE_HEADERS, VOUCHER_HEADERS, build_workbook, export_file_name
from app.services.voucher_sampling_ledger_match import FIELDS_SOURCE


def _vk(no, date="2025-03-05", vtype="记"):
    return VoucherKey.of(year=2025, company_code="C1", voucher_date=date, voucher_type=vtype, voucher_no=no)


def _row(no, batch, account="1122", amount="100.00", date="2025-03-05", **extra):
    vk = _vk(no, date)
    fp = line_fingerprint(vk, account, "D", amount, 0)
    row = {"rowId": f"r-{no}", "voucherDate": date, "voucherNo": no, "debitAmount": float(amount),
           "supportingDoc": "", "checks": [False] * 5,
           "_gt": {"vk": vk.to_str(), "lfp": fp, "ph": "final", "b": batch, "src": ["engine"]}}
    row.update(extra)
    return row


def _target(wp_code, item_id, shape="array", sheet="凭证检查", mirror=False, prefix=""):
    return SimpleNamespace(wp_code=wp_code, item_id=item_id, shape=shape, sheet_name=sheet,
                           mirror_conclusion=mirror, index_prefix=prefix)


WPS = {"D2": {"wp_id": "w-d2", "wp_name": "应收账款"}, "K1": {"wp_id": "w-k1", "wp_name": "销售费用"},
       "L8": {"wp_id": "w-l8", "wp_name": "财务费用"}, "G1": {"wp_id": "w-g1", "wp_name": "交易性金融资产"}}
TARGETS = [
    _target("D2", "D2-vc-current-rows", sheet="本期凭证检查"),
    _target("K1", "K1-12-voucher-check", shape="occurrence"),
    _target("L8", "L8-5-pre-period", shape="indexed", sheet="截止测试（期前）", prefix="L8-5-pre-period-row-"),
    _target("G1", "G1-13-rows", mirror=True),
    _target("H1", "H1-7-rows"),  # 底稿未生成：跳过
]


def _stored():
    return [
        {"wp_id": "w-d2", "item_id": "D2-vc-current-rows", "conclusion": None, "remark": json.dumps([
            _row("0001", "b-new"), _row("0002", "b-old"), {"voucherNo": "", "date": ""},
            {"rowId": "m1", "date": "2025/3/6", "voucherNo": "记-7", "debitAmount": 5},
        ])},
        {"wp_id": "w-k1", "item_id": "K1-12-voucher-check", "conclusion": None, "remark": json.dumps({
            "occurrenceRows": [_row("0001", "b-new", account="6601")],
            "postCollectionRows": [_row("0009", "b-new", date="2026-01-10")],
            "sampling": {"n": 2},
        })},
        {"wp_id": "w-l8", "item_id": "L8-5-pre-period-row-1", "conclusion": None, "remark": json.dumps(_row("0003", "b-old"))},
        {"wp_id": "w-l8", "item_id": "L8-5-pre-period-row-0", "conclusion": None, "remark": json.dumps(_row("0004", "b-new"))},
        {"wp_id": "w-l8", "item_id": "L8-5-pre-period-row-x", "conclusion": None, "remark": json.dumps(_row("0005", "b-new"))},
        {"wp_id": "w-g1", "item_id": "G1-13-rows", "remark": json.dumps([_row("0006", "b-old")]),
         "conclusion": json.dumps([_row("0008", "b-old")])},
    ]


def test_collect_places_reads_every_storage_shape():
    places, skipped = collect_places(TARGETS, WPS, _stored())
    assert skipped == 1
    got = [(p.wp_code, p.entry_id, p.facts.container, p.facts.voucher_no) for p in places]
    assert got == [
        ("D2", "D2-vc-current-rows", "", "0001"), ("D2", "D2-vc-current-rows", "", "0002"),
        ("D2", "D2-vc-current-rows", "", "记-7"),
        ("K1", "K1-12-voucher-check", "occurrenceRows", "0001"),
        ("K1", "K1-12-voucher-check", "postCollectionRows", "0009"),
        ("L8", "L8-5-pre-period-row-0", "L8-5-pre-period-row-0", "0004"),
        ("L8", "L8-5-pre-period-row-1", "L8-5-pre-period-row-1", "0003"),
        ("G1", "G1-13-rows", "", "0008"),  # 镜像结论列的表以结论列为准
    ]
    manual = places[2]
    assert manual.key == "" and manual.facts.voucher_date == "2025-03-06" and manual.facts.source == "manual"


def test_forward_scope_keeps_batch_rows_fp_rows_and_reports_missing():
    places, _ = collect_places(TARGETS, WPS, _stored())
    old_fp = places[1].facts.fp
    gone_fp = line_fingerprint(_vk("0099"), "1122", "D", "1.00", 0)
    hidden_fp = line_fingerprint(_vk("0098"), "1122", "D", "1.00", 0)
    fps = {"w-d2": [old_fp, gone_fp, "坏指纹"], "w-hidden": [hidden_fp]}
    kept = select_batches(places, ["b-new"], fps, WPS)
    nos = [(p.wp_code, p.facts.voucher_no, p.status) for p in kept]
    assert ("D2", "0002", "") in nos                 # 旧行承接了本次样本
    assert ("D2", "0099", ROW_MISSING) in nos        # 日志有、表里没有
    assert all(no != "0098" for _, no, _ in nos)     # 看不到的底稿不补
    assert ("G1", "0008", "") not in nos and ("L8", "0003", "") not in nos


def test_assemble_groups_by_voucher_and_picks_best_recognition():
    places, skipped = collect_places(TARGETS, WPS, _stored())
    places[2].status = AMBIGUOUS
    key1 = _vk("0001").to_str()
    ledger = {key1: {"debit_total": Decimal("100.00"), "credit_total": Decimal("100.00"), "line_count": 2,
                     "summary": "回款", "account_names": {"1122": "应收账款", "6601": "销售费用"}}}
    good = {"source": FIELDS_SOURCE, "voucherNo": "记-1", "voucherDate": "2025-03-05", "amounts": ["100.00"],
            "strictAmount": True}
    bad = {"source": FIELDS_SOURCE, "voucherNo": "2"}
    evidence = {key1: [
        {"id": "a1", "file_name": "x.pdf", "ocr_status": "completed", "wp_ids": ["w-d2"], "recognized": bad},
        {"id": "a2", "file_name": "记-1.pdf", "ocr_status": "completed", "wp_ids": ["w-d2"], "recognized": good},
    ]}
    out = assemble(places, ledger, evidence, skipped=skipped)
    first = out["vouchers"][0]
    assert first["key"] == key1 and first["wp_codes"] == ["D2", "K1"] and len(first["places"]) == 2
    assert first["places"][0]["account_name"] == "应收账款" and first["summary"] == "回款"
    assert first["recognition"]["attachment_id"] == "a2" and first["recognition"]["label"] == "一致"
    assert [a["id"] for a in first["attachments"]] == ["a1", "a2"] and "recognized" not in first["attachments"][0]
    by_no = {v["voucher_no"]: v for v in out["vouchers"]}
    assert by_no["记-7"]["key"] is None and by_no["记-7"]["status"] == AMBIGUOUS
    assert by_no["0002"]["status"] == NOT_IN_LEDGER  # 有凭证键但当前账套查不到
    s = out["summary"]
    assert (s["voucher_count"], s["line_count"], s["skipped_rows"], s["with_attachment"]) == (7, 8, 1, 1)
    assert s["recognized"] == {"consistent": 1, "inconsistent": 0, "undetermined": 0}
    assert {v.key for v in match_vouchers(places)} == {p.key for p in places if p.key}


def test_export_has_two_sheets_matching_the_ledger():
    places, skipped = collect_places(TARGETS, WPS, _stored())
    out = assemble(places, {}, {}, skipped=skipped)
    out["scope"] = "batches"
    wb = load_workbook(io.BytesIO(build_workbook(out, project_name="测试项目")))
    assert wb.sheetnames == ["待调取凭证清单", "抽凭明细"]
    vs, ls = wb["待调取凭证清单"], wb["抽凭明细"]
    assert "本次一键抽凭" in vs["A1"].value
    assert [c.value for c in vs[2]] == list(VOUCHER_HEADERS)
    assert [c.value for c in ls[2]] == list(LINE_HEADERS)
    assert vs.max_row == 2 + len(out["vouchers"]) and ls.max_row == 2 + len(places)
    amount_col = LINE_HEADERS.index("金额") + 1
    assert ls.cell(row=3, column=amount_col).value == 100 and ls.cell(row=3, column=amount_col).number_format == "#,##0.00"
    assert export_file_name('A/B:项目', "all").startswith("AB项目_抽凭台账_")
    assert "本次抽凭台账" in export_file_name("P", "batches")


def test_fill_payload_writes_once_and_skips_moved_rows():
    places, _ = collect_places(TARGETS, WPS, _stored())
    d2 = [p for p in places if p.wp_code == "D2" and p.key]
    stored = _stored()[0]["remark"]
    new, filled, same, none = fill_payload(stored, d2, indexed=False, file_name="f.pdf", text="[电子凭证] f.pdf")
    rows = json.loads(new)
    assert (filled, same, none) == (2, 0, 0) and rows[0]["supportingDoc"] == "[电子凭证] f.pdf"
    assert rows[0]["checks"] == [False] * 5
    again, filled2, same2, _ = fill_payload(new, d2, indexed=False, file_name="f.pdf", text="[电子凭证] f.pdf")
    assert again is None and (filled2, same2) == (0, 2)
    moved = json.dumps([rows[1], rows[0]])  # 页面调换了行顺序：位置上不是同一笔，不写
    assert fill_payload(moved, d2, indexed=False, file_name="g.pdf", text="[电子凭证] g.pdf")[1] == 0
    l8 = [p for p in places if p.entry_id == "L8-5-pre-period-row-0"]
    new_l8, n, _, _ = fill_payload(json.dumps(_row("0004", "b-new")), l8, indexed=True, file_name="h.pdf",
                                   text="[电子凭证] h.pdf")
    assert n == 1 and json.loads(new_l8)["supportingDoc"] == "[电子凭证] h.pdf"
    bare = _row("0004", "b-new")
    del bare["supportingDoc"]
    assert fill_payload(json.dumps(bare), l8, indexed=True, file_name="h.pdf", text="x") == (None, 0, 0, 1)
