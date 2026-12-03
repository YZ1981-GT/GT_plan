"""同步进附注的表格按实际内容出行（app.services.note_dynamic_rows；spec disclosure-dynamic-rows-from-workpaper R8）。"""
from __future__ import annotations

import copy

from app.services.note_dynamic_rows import (
    is_movement_table,
    prune_empty_rows,
    prune_note_table_data,
    row_has_content,
)


def _cols(*keys: str) -> list[dict]:
    return [{"key": "label", "is_label": True}] + [{"key": k, "format": "amount"} for k in keys]


AGING_COLS = _cols("end_balance", "prior_balance")
AGING = [
    {"label": "1年以内（含1年）", "end_balance": 100, "prior_balance": 0},
    {"label": "1至2年", "end_balance": 0, "prior_balance": None},
    {"label": "2至3年", "end_balance": None, "prior_balance": None},
    {"label": "3年以上", "end_balance": 0, "prior_balance": 30},
    {"label": "合计", "end_balance": 100, "prior_balance": 30, "is_total": True},
]


def test_categorical_table_drops_empty_rows_keeps_total_and_order():
    out = prune_empty_rows(AGING, AGING_COLS)
    assert [r["label"] for r in out] == ["1年以内（含1年）", "3年以上", "合计"]
    assert AGING[1]["label"] == "1至2年", "不改入参"


def test_table_without_amount_columns_is_untouched():
    """纯文字表（名单 / 说明）只有行名也是内容；列定义缺失时同样不动。"""
    rows = [{"label": "客户A"}, {"label": "客户B", "note": ""}]
    assert prune_empty_rows(rows, [{"key": "label"}, {"key": "note"}]) == rows
    assert prune_empty_rows(AGING) == AGING


def test_movement_detection_only_reads_label_start():
    assert is_movement_table([{"label": "1.期初余额"}, {"label": "（1）外购"}])
    assert is_movement_table([{"label": "加：本期归属于母公司所有者的净利润"}])
    assert is_movement_table([{"label": "一、期初余额"}])
    assert not is_movement_table([{"label": "购入摊销年限大于税法规定的资产"}, {"label": "可抵扣亏损"}])
    assert not is_movement_table([{"label": "1年以内（含1年）"}, {"label": "减：坏账准备"}])


def test_movement_table_is_kept_whole():
    rows = [
        {"label": "上年年末余额", "amount": 10},
        {"label": "本期计提", "amount": 0},
        {"label": "本期转回", "amount": None},
        {"label": "期末余额", "amount": 10},
    ]
    assert is_movement_table(rows)
    assert prune_empty_rows(rows, _cols("amount")) == rows


def test_header_kept_only_when_section_keeps_rows():
    rows = [
        {"label": "一、国家资本", "begin": None},
        {"label": "中央国有资本", "begin": 500},
        {"label": "地方国有资本", "begin": 0},
        {"label": "二、集体资本", "begin": None},
        {"label": "集体资本—甲", "begin": 0},
        {"label": "合计", "begin": 500, "is_total": True},
    ]
    assert [r["label"] for r in prune_empty_rows(rows, _cols("begin"))] == ["一、国家资本", "中央国有资本", "合计"]


def test_empty_subtotal_of_empty_segment_is_dropped():
    rows = [
        {"label": "一、递延所得税资产", "end_tax": None},
        {"label": "资产减值准备", "end_tax": 100},
        {"label": "可抵扣亏损", "end_tax": None},
        {"label": "小计", "end_tax": 100},
        {"label": "二、递延所得税负债", "end_tax": None},
        {"label": "购入摊销年限大于税法规定的资产", "end_tax": None},
        {"label": "小计", "end_tax": None},
    ]
    assert [r["label"] for r in prune_empty_rows(rows, _cols("end_tax"))] == ["一、递延所得税资产", "资产减值准备", "小计"]


def test_marker_rows_are_kept_but_do_not_keep_headers():
    rows = [
        {"label": "一、外币项目", "amt": None},
        {"label": "美元", "amt": 0},
        {"label": "……", "row_type": "expandable"},
        {"label": "合计", "amt": 0, "is_total": True},
    ]
    assert [r["label"] for r in prune_empty_rows(rows, _cols("amt"))] == ["……", "合计"]


def test_text_content_counts_and_label_column_does_not():
    cols = [{"key": "company", "label": "单位名称"}, {"key": "amount", "format": "amount"}, {"key": "nature"}]
    rows = [
        {"company": "其他应收款单位1", "amount": 0, "nature": ""},
        {"company": "甲公司", "amount": 0, "nature": "保证金"},
    ]
    assert [r["company"] for r in prune_empty_rows(rows, cols)] == ["甲公司"]
    assert not row_has_content({"label": "x", "a": "-", "b": "0.00", "_meta": 5})


def test_all_empty_leaves_only_total():
    rows = [{"label": "原材料", "a": 0}, {"label": "库存商品", "a": None}, {"label": "合计", "a": 0, "is_total": True}]
    assert [r["label"] for r in prune_empty_rows(rows, _cols("a"))] == ["合计"]


def test_prune_note_table_data_only_touches_named_tables_and_skips_row_scoped():
    td = {
        "sub_table_data": {"账龄": copy.deepcopy(AGING), "分段": copy.deepcopy(AGING), "旧表": copy.deepcopy(AGING)},
        "_sub_table_columns": {"账龄": AGING_COLS, "分段": AGING_COLS, "旧表": AGING_COLS},
    }
    removed = prune_note_table_data(td, {"账龄", "分段"}, skip={"分段"})
    assert removed == {"账龄": 2}
    assert len(td["sub_table_data"]["分段"]) == 5 and len(td["sub_table_data"]["旧表"]) == 5
    assert prune_note_table_data({}, {"x"}) == {}


def test_sync_from_workpaper_prunes_empty_rows_and_reports_them():
    """写入口接线：Tab 同步与离屏刷新共用的 ``sync_from_workpaper`` 落库前去掉全空行、回报 ``pruned_rows``。"""
    import uuid

    from tests.integration.test_disclosure_sync import FakeDB, _run_sync_cols

    db = FakeDB()
    result = _run_sync_cols(
        db, project_id=uuid.uuid4(), wp_id=uuid.uuid4(), section_id="五-1-2 应收账款",
        sub_table_data={"账龄": copy.deepcopy(AGING)}, sub_table_columns={"账龄": AGING_COLS},
    )
    note = next(iter(db.notes.values()))
    assert [r["label"] for r in note.table_data["sub_table_data"]["账龄"]] == ["1年以内（含1年）", "3年以上", "合计"]
    assert result["pruned_rows"] == {"账龄": 2}
