"""D2 附注同步来源 ↔ 前端离屏同步真实载荷双向对拍（spec formula-hub-data-chain-closure §8.11）。

夹具 ``fixtures/d2_note_sync_parity.json`` 由前端 ``d2NoteSyncParity.spec.ts`` 经 ``d2HeadlessProvider``（与底稿披露 Tab
同一套代码）生成。判据：①每条 note-sync 来源都对得上载荷里的同一格、值相等 ②载荷里每个金额格（同步时去掉全空行之后）
都有来源，例外逐条登记并说明原因 ③例外清单里没有失效条目。任一侧改口径，另一侧必红。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d2_note_sync_sources as s
from app.services.note_dynamic_rows import prune_empty_rows

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d2_note_sync_parity.json"
WP = "wp-d2"
PREFIX = f"wp:{WP}:note-sync:"
#: 载荷里有、来源不记的金额格：{(表, 列)}（行用 * 表示整列），每条写明原因
EXEMPT: dict[tuple[str, str], str] = {}


def _cases():
    return json.loads(FIXTURE.read_text("utf-8"))["cases"]


def _records(case) -> dict[tuple[str, str, str], float]:
    out = {}
    for key, value, _inputs, _label, _rule in s.note_sync_records(WP, case["variant"], case["remarks"],
                                                                  [tuple(x) for x in case["segments"]]):
        if key.startswith(PREFIX):
            rowpart, field = key[len(PREFIX):].rsplit(":", 1)
            table, label = rowpart.split("|", 1)
            out[(table, label, field)] = value
    return out


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_every_record_matches_the_payload_cell(case) -> None:
    sub, columns = case["payload"]["sub_table_data"], case["payload"]["columns"]
    for (table, label, field), value in _records(case).items():
        rows = sub.get(table)
        assert isinstance(rows, list), f"载荷没有表 {table}"
        kept = dict(_identities(prune_empty_rows(rows, columns.get(table) or [])))
        hit = kept.get(label) or next((r for r in rows if str(r.get("label")) == label), None)
        assert hit is not None, f"{table} 没有行 {label}"
        assert field in hit, f"{table}|{label} 没有列 {field}"
        assert value == pytest.approx(float(hit[field] or 0), abs=0.005), f"{table}|{label}:{field}"


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_every_payload_amount_cell_has_a_record(case) -> None:
    records = _records(case)
    sub, columns = case["payload"]["sub_table_data"], case["payload"]["columns"]
    missing = []
    for table, rows in sub.items():
        cols = columns.get(table) or []
        numeric = [c["key"] for c in cols if c.get("format") in ("amount", "percent")]
        for ident, r in _identities(prune_empty_rows(rows, cols)):
            for field in numeric:
                if not isinstance(r.get(field), (int, float)) or (table, field) in EXEMPT:
                    continue
                if (table, ident, field) not in records:
                    missing.append(f"{table}|{ident}:{field}")
    assert not missing, missing


def _identities(rows):
    """附注里留下的行的身份（同名第 n 行记 ``行名#n``），与 ``note_cell_sources`` 查找同一规则。"""
    from app.services.formula_hub.d2_note_sync_lists import row_identities

    return row_identities([{**r, "label": str(r.get("label"))} for r in rows], lambda _r: True)


def test_exemptions_are_still_needed() -> None:
    used = set()
    for case in _cases():
        records = _records(case)
        for table, rows in case["payload"]["sub_table_data"].items():
            for r in rows:
                for field in r:
                    if (table, field) in EXEMPT and (table, str(r.get("label")), field) not in records:
                        used.add((table, field))
    assert set(EXEMPT) <= used, f"失效的例外：{set(EXEMPT) - used}"


def test_fixture_covers_both_variants_and_presets() -> None:
    cases = _cases()
    assert {c["variant"] for c in cases} == {"soe", "listed"}
    assert {len(c["segments"]) for c in cases} >= {4, 6}
