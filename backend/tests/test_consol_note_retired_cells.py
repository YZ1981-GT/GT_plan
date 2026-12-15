"""合并附注「按公式填入」清掉已撤销公式的旧值（spec consol-note-d1-refresh-integrity 任务 14 真实集团发现）。

真实数据：重庆医药集团 五-4-1（应收票据主表）合计行。BS-005 改为净额后种子从「账面余额」列（col 1）移到「账面价值」
列（col 3）、旧种子被物理删除；随后的填入只写 col 3，col 1 留着旧公式写下的 46,475,508.76（含两家已没有试算表的
子企业），记录仍标公式来源 ⇒ 与合并试算 1121 = 20,209,198.18 对不上。本文件用不连库的替身走 ``fill_by_formula`` 真路径。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.models.consol_note_data_models import ConsolNoteData
from app.services.consol_calc_basis import MEASURE_CONSOLIDATED
from app.services.consol_note_formula_service import fill_by_formula, fill_rows, find_table
from app.services.consol_note_retired_cells import retired_cells

SECTION, NODE, TT = "五-4-1", "915000002028293351:consol", "soe"
HEADERS = ["票据种类", "期末数/账面余额", "期末数/坏账准备", "期末数/账面价值", "期初数/账面余额", "期初数/坏账准备",
           "期初数/账面价值"]
STALE = "46475508.76"


class _FakeDb:
    """``fill_by_formula`` 走预计算 + 预取路径时只用到这几个方法（SQLite 方言 ⇒ 不加 PG 咨询锁）。"""

    def __init__(self) -> None:
        self.added: list = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


def _stored_rows(col1: str = STALE) -> list[list[str]]:
    return [["银行承兑汇票", "xx", "xx", "xx", "xx", "xx", "xx"],
            ["商业承兑汇票", "xx", "xx", "xx", "xx", "xx", "xx"],
            ["合  计", col1, "xx", "19046910.15", "xx", "xx", "xx"]]


def _record(col1: str = STALE, *, locked=None) -> ConsolNoteData:
    return ConsolNoteData(
        project_id=uuid.uuid4(), year=2025, section_id=SECTION, node_key=NODE,
        data={"headers": HEADERS, "rows": _stored_rows(col1), "_last_write_source": "formula"},
        is_stale=False, locked_cells=locked,
        last_formula_value={"cells": [{"row_index": 2, "col_index": 1, "value": STALE},
                                      {"row_index": 2, "col_index": 3, "value": "19046910.15"}],
                            "computed_at": "2026-12-01T00:00:00+00:00"},
    )


CELLS = [{"row_index": 2, "col_index": 3, "formula": "REPORT('BS-005')", MEASURE_CONSOLIDATED: "19046910.15"}]


async def _fill(record: ConsolNoteData) -> dict:
    return await fill_by_formula(
        _FakeDb(), record.project_id, 2025, SECTION, node_key=NODE, template_type=TT,
        _precomputed_cells=CELLS, _precomputed_is_root_consol=True,
        _preloaded_records={(SECTION, NODE): record},
    )


def _template_cell(r: int, c: int) -> str:
    row = find_table(TT, SECTION)["rows"][r]
    return str(row[c] if isinstance(row, list) else "")


@pytest.mark.asyncio
async def test_retired_seed_value_is_cleared_to_template():
    record = _record()
    result = await _fill(record)
    total = record.data["rows"][2]
    assert total[3] == "19046910.15"
    assert total[1] == _template_cell(2, 1) != STALE, "已撤销公式的旧值必须清掉，不能冒充本次公式结果"
    assert [(c["row_index"], c["col_index"], c["previous"]) for c in result["cleared"]] == [(2, 1, STALE)]
    assert {(c["row_index"], c["col_index"]) for c in record.last_formula_value["cells"]} == {(2, 3)}


@pytest.mark.asyncio
async def test_value_changed_since_snapshot_is_kept():
    record = _record("100.00")   # 有人 / 别的写入方改过 ⇒ 不是旧公式值，不动
    result = await _fill(record)
    assert record.data["rows"][2][1] == "100.00" and result["cleared"] == []


@pytest.mark.asyncio
async def test_locked_cell_is_kept():
    record = _record(locked=[{"row_index": 2, "col_index": 1}])
    result = await _fill(record)
    assert record.data["rows"][2][1] == STALE and result["cleared"] == []


def test_retired_cells_only_lists_cells_without_live_formula():
    snap = {"cells": [{"row_index": 2, "col_index": 1, "value": STALE}, {"row_index": 2, "col_index": 3, "value": "1"},
                      {"row_index": 0, "col_index": 1, "value": None}]}
    assert retired_cells(snap, CELLS) == {(2, 1): STALE}
    assert retired_cells(None, CELLS) == {}


def test_fill_rows_without_retired_keeps_old_behaviour():
    rows, summary = fill_rows(HEADERS, _stored_rows(), CELLS, set(), find_table(TT, SECTION)["rows"])
    assert rows[2][1] == STALE and summary["cleared"] == []
