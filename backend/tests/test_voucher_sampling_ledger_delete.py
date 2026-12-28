"""抽凭台账删除：抽凭表内容里删行（纯函数）。"""

from __future__ import annotations

import json

from app.services.voucher_sampling_ledger import Place
from app.services.voucher_sampling_ledger_delete import drop_rows
from app.services.voucher_sampling_ledger_rows import iter_rows, row_facts


def _row(no: str, day: str = "2025-03-05", amount: str = "100") -> dict:
    return {"voucherNo": no, "voucherDate": day, "debitAmount": amount}


def _places(payload, wanted: set[tuple[str, int]], entry: str = "K1-5") -> list[Place]:
    rows = iter_rows(payload) if not isinstance(payload, dict) or "voucherNo" not in payload else [("", 0, payload)]
    out = []
    for c, i, r in rows:
        if (c, i) in wanted:
            out.append(Place(wp_id="w", wp_code="K1", wp_name="", item_id=entry, entry_id=entry,
                             sheet_name="", facts=row_facts(c, i, r)))
    return out


def test_list_shape_drops_only_targets():
    payload = [_row("1"), _row("2"), _row("3")]
    places = _places(payload, {("", 0), ("", 2)})
    text, n, changed = drop_rows(json.dumps(payload), places, indexed=False)
    assert (n, changed) == (2, 0)
    assert [r["voucherNo"] for r in json.loads(text)] == ["2"]


def test_object_shape_keeps_other_arrays():
    payload = {"occurrenceRows": [_row("1"), _row("2")], "postCollectionRows": [_row("9")], "note": "x"}
    places = _places(payload, {("occurrenceRows", 1)})
    text, n, _ = drop_rows(json.dumps(payload), places, indexed=False)
    out = json.loads(text)
    assert n == 1
    assert [r["voucherNo"] for r in out["occurrenceRows"]] == ["1"]
    assert out["postCollectionRows"] == [_row("9")] and out["note"] == "x"


def test_changed_row_not_deleted():
    payload = [_row("1"), _row("2")]
    places = _places(payload, {("", 1)})
    payload[1]["voucherNo"] = "99"  # 读台账后页面改了这一行
    text, n, changed = drop_rows(json.dumps(payload), places, indexed=False)
    assert (n, changed) == (0, 1)
    assert json.loads(text) == payload


def test_indexed_shape_clears_entry():
    row = _row("7")
    places = _places(row, {("", 0)}, entry="L8-5-row-3")
    assert drop_rows(json.dumps(row), places, indexed=True) == (None, 1, 0)
    row["voucherNo"] = "8"
    assert drop_rows(json.dumps(row), places, indexed=True)[1:] == (0, 1)
