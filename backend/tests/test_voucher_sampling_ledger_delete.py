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


def _engine(no: str, amount: str) -> dict:
    from app.services.voucher_identity import VoucherKey, line_fingerprint

    vk = VoucherKey.of(year=2025, company_code="C1", voucher_date="2025-03-05", voucher_type="记", voucher_no=no)
    return {"voucherNo": no, "voucherDate": "2025-03-05", "debitAmount": amount,
            "_gt": {"vk": vk.to_str(), "lfp": line_fingerprint(vk, "1122", "D", amount, 0), "b": "b1",
                    "src": ["engine"]}}


async def test_delete_releases_only_lines_gone_from_the_workpaper():
    """R9.1：删掉的分录在这张底稿里一行都不剩才释放；别的表里还有同一笔的不释放。"""
    import uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from app.services.voucher_sampling_ledger import Collected
    from app.services.voucher_sampling_ledger_delete import DeleteTarget, delete_rows

    wp = str(uuid.uuid4())
    payload = [_engine("1", "100"), _engine("2", "200")]
    other = [_engine("2", "200")]  # 同底稿另一张抽凭表里也有第 2 笔

    def place(entry, c, i, row):
        return Place(wp_id=wp, wp_code="K1", wp_name="", item_id=entry, entry_id=entry, sheet_name="",
                     facts=row_facts(c, i, row), key=row_facts(c, i, row).vk.to_str())

    before = [place("X-a", "", 0, payload[0]), place("X-a", "", 1, payload[1]), place("X-b", "", 0, other[0])]
    after = [place("X-b", "", 0, other[0])]
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(first=lambda: (json.dumps(payload), None)))
    db.commit = AsyncMock()
    writer = MagicMock(upsert=AsyncMock())
    targets = [DeleteTarget(wp, "X-a", "", 0, before[0].facts.fp), DeleteTarget(wp, "X-a", "", 1, before[1].facts.fp)]
    mod = "app.services.voucher_sampling_ledger_delete"
    with patch(f"{mod}.collect", new=AsyncMock(side_effect=[
        Collected(2025, {}, {wp}, before, 0), Collected(2025, {}, {wp}, after, 0)])), \
            patch(f"{mod}._writable", new=AsyncMock(return_value=([wp], []))), \
            patch(f"{mod}._unregister", new=AsyncMock(return_value=1)), \
            patch(f"{mod}.release_line_fps", new=AsyncMock(return_value=1)) as release, \
            patch("app.services.checklist_response_writer.ChecklistResponseWriter.for_workpaper",
                  new=AsyncMock(return_value=writer)):
        out = await delete_rows(db, uuid.uuid4(), MagicMock(id=uuid.uuid4()), targets)
    assert out["deleted"] == 2 and out["released_logs"] == 1
    assert release.await_args.args[1:] == (uuid.UUID(wp), {before[0].facts.fp})
