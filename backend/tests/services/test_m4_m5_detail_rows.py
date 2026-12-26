"""M4-2 / M5-2 明细行落库形态（页面形态为唯一写入，旧 conclusion 形态只读兼容）。"""
from __future__ import annotations

import json

from app.services import m3_detail_rows as m3
from app.services import m4_detail_rows as m4
from app.services import m5_detail_rows as m5


def test_m3_places_named_template_rows_and_keeps_the_existing_key() -> None:
    warnings: list[str] = []
    existing = [(2, m3.blank_row("kept"))]
    placed = m3.merge_import(
        [(2, ["奖励员工回购股份", 8]), (3, ["不在模板里的名字", 1]), (4, ["减资回购股份", 3])],
        existing,
        warnings,
    )
    by_pos = {position: row for position, row in placed}
    assert by_pos[1]["category"] == "减资回购股份"
    assert by_pos[1]["priorOpening"] == 3
    assert by_pos[2]["key"] == "kept"
    assert by_pos[2]["priorOpening"] == 8
    assert by_pos[3]["category"] == "不在模板里的名字"
    assert warnings == []


def test_m4_page_form_restores_in_numeric_order() -> None:
    items = [
        ("M4-2-row-2-data", json.dumps({"key": "k2", "sourceName": "第二行", "beginning": 20})),
        ("M4-2-row-10-data", json.dumps({"key": "k10", "sourceName": "第十行", "segment": "other", "increase": 5})),
        ("M4-2-row-1-data", json.dumps({"key": "k1", "sourceName": "第一行", "beginning": 10})),
    ]
    rows, present = m4.restore_rows(items)
    assert [row["sourceName"] for row in rows] == ["第一行", "第二行", "第十行"]
    assert rows[2]["segment"] == "other"
    assert rows[2]["increase"] == 5
    assert set(rows[0]) == set(m4.STORED_FIELDS)
    assert present == [item_id for item_id, _text in items]


def test_m4_legacy_conclusion_maps_and_page_form_wins() -> None:
    legacy = {
        "category": "其他资本公积",
        "source": "股份支付",
        "begin": "100",
        "increase": 8,
        "decrease": 1,
        "end_balance": 107,
        "reason": "权益结算",
        "linked_wp": "J3",
        "check_status": "已核对",
        "remark": "旧备注",
    }
    warnings: list[str] = []
    rows, present = m4.restore_rows(
        [
            ("M4-2-row-1", json.dumps(legacy, ensure_ascii=False)),
            ("M4-2-row-1-data", json.dumps({"key": "k1", "sourceName": "页面行", "beginning": 3})),
            ("M4-2-row-2", json.dumps({"category": "资本溢价", "source": "出资溢价", "begin": 50})),
        ],
        warnings,
    )
    assert [row["sourceName"] for row in rows] == ["页面行", "出资溢价"]
    assert rows[0]["beginning"] == 3
    assert rows[1]["segment"] == "premium"
    assert rows[1]["refIndex"] == ""
    assert len(present) == 3
    assert any("期末余额" in item and "核对状态" in item for item in warnings)
    premium, other = m4.split_segments([m4.normalize_row(legacy, "k")[0]])  # type: ignore[index]
    assert premium == []
    assert other[0]["source"] == "股份支付"
    assert other[0]["end"] == 107
    assert other[0]["begin"] == 100


def test_m4_same_source_keeps_key() -> None:
    existing = [m4.normalize_row({"key": "kept", "sourceName": "出资溢价", "segment": "other"}, "kept")[0]]  # type: ignore[index]
    merged = m4.merge_import([(2, ["出资溢价", None, 9])], existing)
    assert merged[0]["key"] == "kept"
    assert merged[0]["segment"] == "other"
    assert merged[0]["beginning"] == 9
    fresh = m4.merge_import([(2, ["新项目", "其他资本公积", 1])], [])
    assert fresh[0]["key"] == "m4-imp-1"
    assert fresh[0]["segment"] == "other"


def test_m5_legacy_decrease_columns_merge_and_overflow_is_dropped() -> None:
    warnings: list[str] = []
    rows, present = m5.restore_rows(
        [
            ("M5-2-row-2-data", json.dumps({"key": "k2", "itemName": "任意盈余公积", "increaseAmount": 6})),
            (
                "M5-2-row-1",
                json.dumps({
                    "item_name": "法定盈余公积",
                    "begin": 10,
                    "accrual": 4,
                    "capital_transfer": 2,
                    "loss_offset": 3,
                    "end_balance": 9,
                    "reason": "股东会",
                    "remark": "旧",
                }),
            ),
            ("M5-2-row-1-data", json.dumps({"key": "k1", "itemName": "法定盈余公积", "priorOpening": 1})),
            ("M5-2-row-9", json.dumps({"item_name": "超出", "begin": 1})),
        ],
        warnings,
    )
    assert [position for position, _row in rows] == [1, 2]
    assert rows[0][1]["priorOpening"] == 1
    assert rows[0][1]["key"] == "k1"
    assert "转增资本和弥补亏损已合并" in warnings[0] or any("合并" in item for item in warnings)
    assert any("期末余额" in item for item in warnings)
    assert any("没有对应行位" in item for item in warnings)
    assert len(present) == 4


def test_m5_import_places_template_names_and_drops_the_fifth_row() -> None:
    warnings: list[str] = []
    existing = [(1, m5.blank_row("m5-fixed-0"))]
    lines = [
        (2, ["任意盈余公积", 20]),
        (3, ["法定盈余公积", 10]),
        (4, ["任务外的名字", 1]),
        (5, ["其他", 4]),
        (6, ["再多一行", 5]),
    ]
    placed = m5.merge_import(lines, existing, warnings)
    by_pos = {position: row for position, row in placed}
    assert by_pos[1]["itemName"] == "法定盈余公积"
    assert by_pos[1]["key"] == "m5-fixed-0"
    assert by_pos[1]["priorOpening"] == 10
    assert by_pos[2]["itemName"] == "任意盈余公积"
    assert by_pos[2]["priorOpening"] == 20
    assert by_pos[4]["itemName"] == "其他"
    assert 3 in by_pos and by_pos[3]["itemName"] == "任务外的名字"
    assert any("已跳过" in item for item in warnings)
