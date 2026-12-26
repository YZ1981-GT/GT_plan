"""M6-2 / M8-2 明细行落库形态（页面形态为唯一写入，旧导入形态只读兼容）。"""
from __future__ import annotations

import json

import pytest

from app.services import m6_detail_rows as m6
from app.services import m8_detail_rows as m8


def test_m6_page_form_restores_in_numeric_order() -> None:
    items = [
        ("M6-2-row-2-data", json.dumps({"key": "k2", "itemName": "本年净利润", "unadjustedAmount": 20})),
        ("M6-2-row-10-data", json.dumps({"key": "k10", "itemName": "第十行", "unadjustedAmount": 100})),
        ("M6-2-row-1-data", json.dumps({"key": "k1", "itemName": "上年年末余额", "unadjustedAmount": 10})),
    ]
    rows, present = m6.restore_rows(items)
    assert [row["itemName"] for row in rows] == ["上年年末余额", "本年净利润", "第十行"]
    assert rows[0]["category"] == "retained-beginning"
    assert rows[1]["category"] == "net-profit"
    assert [row["unadjustedAmount"] for row in rows] == [10, 20, 100]
    assert set(rows[0]) == set(m6.STORED_FIELDS)
    assert present == [item_id for item_id, _remark in items]


def test_m6_legacy_per_cell_form_merges_into_page_rows() -> None:
    """旧导入形态一格一个条目，按行号归并成页面行。"""
    items = [
        ("M6-2-row1-项目", "上年年末余额"),
        ("M6-2-row1-未审数", "100"),
        ("M6-2-row1-AJE调整", "5"),
        ("M6-2-row2-项目", "本年净利润"),
        ("M6-2-row2-未审数", "80"),
        ("M6-2-row1-期初未分配利润", "999"),  # 旧宽表列，页面没有对应字段，忽略
    ]
    rows, present = m6.restore_rows(items)
    assert len(rows) == 2
    assert rows[0]["itemName"] == "上年年末余额"
    assert rows[0]["unadjustedAmount"] == 100
    assert rows[0]["ajeAmount"] == 5
    assert rows[0]["category"] == "retained-beginning"
    assert rows[1]["itemName"] == "本年净利润"
    assert len(present) == 6


def test_m6_page_form_wins_over_legacy_on_same_position() -> None:
    items = [
        ("M6-2-row1-项目", "旧名称"),
        ("M6-2-row-1-data", json.dumps({"key": "k1", "itemName": "页面名称", "unadjustedAmount": 7})),
    ]
    rows, _present = m6.restore_rows(items)
    assert len(rows) == 1
    assert rows[0]["itemName"] == "页面名称"
    assert rows[0]["unadjustedAmount"] == 7


def test_m6_legacy_wide_columns_are_reported() -> None:
    """旧宽表里页面没有对应列的表头要在 warnings 里点名，不能静默丢。"""
    items = [
        ("M6-2-row1-项目", "上年年末余额"),
        ("M6-2-row1-未审数", "100"),
        ("M6-2-row1-期初未分配利润", "999"),
        ("M6-2-row1-本年净利润", "888"),
    ]
    warnings: list[str] = []
    rows, _present = m6.restore_rows(items, warnings)
    assert rows[0]["itemName"] == "上年年末余额"
    assert rows[0]["unadjustedAmount"] == 100
    assert len(warnings) == 1
    assert "期初未分配利润" in warnings[0]
    assert "本年净利润" in warnings[0]


def test_m6_new_row_is_categorized_existing_row_keeps_category() -> None:
    existing = [m6.normalize_row(
        {"key": "kept", "itemName": "其他调整事项", "category": "adjustment"}, "kept",
    )]
    merged = m6.merge_import(
        [(2, ["其他调整事项", 1, 0, 0, "", "", ""]), (3, ["期末未分配利润", 2, 0, 0, "", "", ""])],
        existing,
    )
    # 已有行保持原类别；新行按名称归类
    assert merged[0]["category"] == "adjustment"
    assert merged[1]["category"] == "retained-end"


def test_m6_import_keeps_existing_row_identity_by_name() -> None:
    existing = [m6.normalize_row(
        {"key": "kept", "itemName": "本年净利润", "category": "net-profit", "isFormula": False, "source": "试算表"},
        "kept",
    )]
    merged = m6.merge_import([(2, ["本年净利润", 50, 0, 0, "索1", "备注", None])], existing)
    assert merged[0]["key"] == "kept"
    assert merged[0]["category"] == "net-profit"
    assert merged[0]["source"] == "试算表"
    assert merged[0]["unadjustedAmount"] == 50
    assert merged[0]["refIndex"] == "索1"


def test_m6_export_cells_follow_page_columns() -> None:
    row = m6.blank_row("k")
    row.update(itemName="项目甲", unadjustedAmount=1, ajeAmount=2, rjeAmount=3, refIndex="索", remark="备", source="手填")
    assert m6.export_cells(row) == ["项目甲", 1, 2, 3, "索", "备", "手填"]
    assert len(m6.export_cells(row)) == len(m6.PAGE_HEADERS)


def test_m8_legacy_snake_case_shifts_to_zero_based_page_index() -> None:
    """旧导入从 1 起写 snake_case，读回时减 1 对齐页面下标并转 camelCase。"""
    items = [
        ("M8-2-row-1-data", json.dumps({"name": "一般风险准备", "unadj_begin": 100, "unadj_increase": 20, "remark": "旧"})),
        ("M8-2-row-2-data", json.dumps({"name": "信用风险准备", "unadj_begin": 50})),
    ]
    rows, present = m8.restore_rows(items)
    assert [row["itemName"] for row in rows] == ["一般风险准备", "信用风险准备"]
    assert rows[0]["beginning"] == 100
    assert rows[0]["increase"] == 20
    assert rows[0]["remark"] == "旧"
    assert set(rows[0]) == set(m8.STORED_FIELDS)
    assert present == ["M8-2-row-1-data", "M8-2-row-2-data"]


def test_m8_page_form_wins_over_legacy_on_same_index() -> None:
    """同一下标上页面形态优先：旧导入的第 1 行（下标 0）被页面的第 0 行覆盖。"""
    items = [
        ("M8-2-row-1-data", json.dumps({"name": "旧导入", "unadj_begin": 1})),
        ("M8-2-row-0-data", json.dumps({"key": "k0", "itemName": "页面第 0 行", "beginning": 9})),
    ]
    rows, _present = m8.restore_rows(items)
    assert [row["itemName"] for row in rows] == ["页面第 0 行"]
    assert rows[0]["beginning"] == 9


def test_m8_blank_name_row_is_dropped() -> None:
    """项目名为空的行不导入，避免空行变成一条空白明细。"""
    merged = m8.merge_import([(2, ["一般风险准备", 1]), (3, ["", 9]), (4, [None, 9])], [])
    assert [row["itemName"] for row in merged] == ["一般风险准备"]


def test_m8_import_round_trips_page_columns() -> None:
    existing = [m8.normalize_row({"key": "kept", "itemName": "一般风险准备", "docReference": "依据甲"}, "kept")]
    merged = m8.merge_import([(2, ["一般风险准备", 100, 20, 5, 1, 2, 3, 4, 5, 6, None, "索", "备"])], existing)
    assert merged[0]["key"] == "kept"
    assert merged[0]["beginning"] == 100
    assert merged[0]["increase"] == 20
    assert merged[0]["decrease"] == 5
    assert merged[0]["docReference"] == "依据甲"  # 文件没填这一列，沿用已有值
    assert merged[0]["refIndex"] == "索"
    assert m8.export_cells(merged[0])[0] == "一般风险准备"


@pytest.mark.parametrize("bad", ["{坏", "", None])
def test_m6_bad_payloads_are_skipped(bad: str | None) -> None:
    rows, present = m6.restore_rows([("M6-2-row-1-data", bad), ("M6-2-row-2-data", '{"itemName": "乙"}')])
    assert [row["itemName"] for row in rows] == ["乙"]
    assert present == (["M6-2-row-1-data", "M6-2-row-2-data"] if bad else ["M6-2-row-2-data"])
