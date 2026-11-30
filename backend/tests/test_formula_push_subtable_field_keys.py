"""公式推送写子表（sub_table_data）时，规则字段 end_amount / prior_amount 必须落到该表真实的列键。

回归背景（2026-11-30 浏览器实测）：底稿披露表各用自己的业务键（``current_amount`` / ``end_carrying`` /
``endBalance``…），推送却直接写 ``row["end_amount"]`` —— 该键不在列定义里，编辑器与报表附注列都不显示，
推送回执「未变化 30,091,205.58」而附注 八、66 管理费用 合计显示 0（本项目 39 张表同形）。
"""
from __future__ import annotations

from app.services.formula_push import note_writer


def _section(columns, rows, name="管理费用"):
    return {
        "_source": "workpaper",
        "sub_table_data": {name: rows},
        "_sub_table_columns": {name: columns},
    }


EXPENSE_COLS = [
    {"key": "label", "label": "项目", "is_label": True},
    {"key": "current_amount", "label": "本期发生额"},
    {"key": "prior_amount", "label": "上期发生额"},
]


def test_profit_loss_table_maps_end_amount_to_current_amount():
    rows = [
        {"label": "职工薪酬", "current_amount": 0, "prior_amount": 0},
        {"label": "合计", "is_total": True, "current_amount": 0, "prior_amount": 0, "end_amount": 30091205.58},
    ]
    table, reason = note_writer.locate_table(_section(EXPENSE_COLS, rows), "管理费用")
    assert reason is None
    assert note_writer.cell_key(table, "end_amount") == "current_amount"
    assert note_writer.cell_key(table, "prior_amount") == "prior_amount"  # 本就是列键 ⇒ 原样

    total = table.rows[1]
    ok, current, _ = note_writer.read_table_cell(table, total, "end_amount")
    assert (ok, current) == (True, 0)  # 读的是显示的那列，不是残留键
    note_writer.write_table_cell(table, total, "end_amount", 30091205.58)
    assert total["current_amount"] == 30091205.58
    assert "end_amount" not in total  # 此前误写的残留键一并去掉


def test_balance_table_maps_both_periods():
    cols = [
        {"key": "label", "label": "项目", "is_label": True},
        {"key": "end_carrying", "label": "期末账面价值"},
        {"key": "begin_carrying", "label": "期初账面价值"},
    ]
    rows = [{"label": "固定资产", "end_carrying": None, "begin_carrying": None},
            {"label": "合计", "is_total": True, "end_carrying": None, "begin_carrying": None}]
    table, _ = note_writer.locate_table(_section(cols, rows, "固定资产"), "固定资产")
    assert table.field_keys == {"end_amount": "end_carrying", "prior_amount": "begin_carrying"}
    note_writer.write_table_cell(table, table.rows[0], "end_amount", 100.0)
    note_writer.write_table_cell(table, table.rows[0], "prior_amount", 80.0)
    assert (table.rows[0]["end_carrying"], table.rows[0]["begin_carrying"]) == (100.0, 80.0)
    assert note_writer.total_formula(table.rows, 1, note_writer.cell_key(table, "end_amount"), table.value_keys) == 100.0


def test_ambiguous_columns_are_not_guessed():
    """「收入 / 成本」两组没有唯一的期末金额列 ⇒ 不写、给出原因（不按位置猜）。"""
    cols = [
        {"key": "label", "label": "项目", "is_label": True},
        {"key": "endRevenue", "label": "收入"}, {"key": "endCost", "label": "成本"},
        {"key": "priorRevenue", "label": "收入"}, {"key": "priorCost", "label": "成本"},
    ]
    rows = [{"label": "合计", "is_total": True, "endRevenue": 0}]
    table, _ = note_writer.locate_table(_section(cols, rows, "营业收入、营业成本"), "营业收入、营业成本")
    assert note_writer.cell_key(table, "end_amount") is None
    ok, _, _ = note_writer.read_table_cell(table, table.rows[0], "end_amount")
    assert ok is False
    assert table.column_note and "不按位置猜" in table.column_note
    note_writer.write_table_cell(table, table.rows[0], "end_amount", 1.0)
    assert "end_amount" not in table.rows[0]


def test_table_already_keyed_by_rule_fields_is_unchanged():
    cols = [{"key": "label", "label": "项目", "is_label": True},
            {"key": "end_amount", "label": "期末余额"}, {"key": "prior_amount", "label": "期初余额"}]
    table, _ = note_writer.locate_table(_section(cols, [{"label": "合计", "is_total": True}], "应收账款"), "应收账款")
    assert table.field_keys == {}
    assert note_writer.cell_key(table, "end_amount") == "end_amount"
