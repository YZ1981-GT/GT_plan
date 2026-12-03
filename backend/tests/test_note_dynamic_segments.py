"""受限资产类共享表按实际内容出段（spec disclosure-dynamic-rows-from-workpaper R12）。"""
from __future__ import annotations

from app.services.note_dynamic_rows import prune_empty_rows
from app.services.note_dynamic_segments import (
    dynamic_baseline,
    insert_index,
    is_dynamic_segment_table,
)
from app.services.note_shared_table_segments import template_rows
from app.services.wp_disclosure_sync_service import RowScope, _merge_rows_by_scope

TABLE = "所有权和使用权受到限制的资产"
SEC = "八、93"


def _scope(owner: str) -> RowScope:
    return RowScope(table_name=TABLE, owner_row_code=owner)


def _push(existing, owner, rows):
    merged, err = _merge_rows_by_scope(existing, rows, scope=_scope(owner), variant="soe", section_number=SEC)
    assert err is None, err
    return merged


def _labels(rows):
    return [r.get("label") for r in rows]


def test_table_name_whitelist():
    assert is_dynamic_segment_table("所有权和使用权受到限制的资产")
    assert is_dynamic_segment_table("所有权或使用权受到限制的资产（续：上年年末）")
    assert not is_dynamic_segment_table("外币货币性项目")
    assert not is_dynamic_segment_table(None)


def test_baseline_has_no_segment_skeleton():
    tpl = template_rows("soe", SEC, TABLE)
    assert _labels(dynamic_baseline(tpl)) == ["其他"]


def test_segments_are_inserted_in_template_order():
    rows = _push([], "BS-002", [{"label": "货币资金", "end_carrying": 10}])
    assert _labels(rows) == ["货币资金", "其他"]
    rows = _push(rows, "BS-010", [{"label": "存货", "end_carrying": 5}])
    assert _labels(rows) == ["货币资金", "存货", "其他"]
    rows = _push(rows, "BS-005", [{"label": "应收票据", "end_carrying": 3}])
    assert _labels(rows) == ["货币资金", "应收票据", "存货", "其他"]
    rows = _push(rows, "BS-007", [{"label": "应收款项融资", "end_carrying": 1}])
    assert _labels(rows) == ["货币资金", "应收票据", "应收款项融资", "存货", "其他"]


def test_first_segment_goes_before_later_ones():
    rows = _push([], "BS-010", [{"label": "存货", "end_carrying": 5}])
    rows = _push(rows, "BS-002", [{"label": "货币资金", "end_carrying": 10}])
    assert _labels(rows) == ["货币资金", "存货", "其他"]


def test_empty_push_removes_the_segment():
    rows = _push([], "BS-002", [{"label": "货币资金", "end_carrying": 10}])
    rows = _push(rows, "BS-010", [{"label": "存货", "end_carrying": 5}])
    rows = _push(rows, "BS-002", [])
    assert _labels(rows) == ["存货", "其他"]


def test_repush_replaces_only_own_segment():
    rows = _push([], "BS-002", [{"label": "货币资金", "end_carrying": 10}])
    rows = _push(rows, "BS-010", [{"label": "存货", "end_carrying": 5}])
    rows = _push(rows, "BS-002", [{"label": "货币资金", "end_carrying": 99}])
    assert [(r["label"], r.get("end_carrying")) for r in rows[:2]] == [("货币资金", 99), ("存货", 5)]


def test_unowned_tail_row_pruned_when_empty():
    cols = [{"key": "label", "is_label": True}, {"key": "end_carrying", "format": "amount"}]
    rows = _push([], "BS-002", [{"label": "货币资金", "end_carrying": 10}])
    assert _labels(prune_empty_rows(rows, cols)) == ["货币资金"]


def test_unstamped_legacy_rows_keep_old_template_index_path():
    tpl = template_rows("soe", SEC, TABLE)
    legacy = [{"label": r.get("label")} for r in tpl]  # 历史数据：没有 _seg 戳
    assert insert_index(legacy, tpl, "BS-010") is None
    rows = _push(legacy, "BS-010", [{"label": "存货", "end_carrying": 5}])
    assert len(rows) == len(legacy)  # 沿用模板下标窗口整段替换，不另插行
