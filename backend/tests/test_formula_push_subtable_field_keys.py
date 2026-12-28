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


def test_grouped_gross_targets_follow_declared_period_and_measure():
    for name, end, prior in [('在建工程', 'end_book', 'begin_book'), ('债权投资情况', 'end_gross', 'prior_gross'),
                             ('持有待售资产', 'end_gross', 'prior_gross')]:
        cols = [dict(key='label', is_label=True), dict(key=prior, label='账面余额', group='期初数'),
                dict(key='end_net', label='账面价值', group='期末数'), dict(key=end, label='账面余额', group='期末数')]
        row = {prior: 5, end: 10, 'end_net': 8}
        table, _ = note_writer.locate_table(_section(cols, [row], name), name)
        note_writer.write_table_cell(table, row, 'prior_amount', 20)
        note_writer.write_table_cell(table, row, 'end_amount', 30)
        assert row == {prior: 20, end: 30, 'end_net': 8}
        duplicate = [*cols, dict(key='another', label='账面余额', group='期末数')]
        table, _ = note_writer.locate_table(_section(duplicate, [row], name), name)
        assert note_writer.cell_key(table, 'end_amount') is None
        cols[-1]['label'] = '账面价值'
        table, _ = note_writer.locate_table(_section(cols, [row], name), name)
        assert note_writer.cell_key(table, 'end_amount') is None


def test_capital_and_equity_opening_do_not_target_ratio_or_movements():
    cols = [dict(key='label', is_label=True), dict(key='begin_ratio', label='所占比例', group='年初余额'),
            dict(key='begin_amount', label='投资金额', group='年初余额'), dict(key='end_amount', label='投资金额', group='期末余额')]
    table, _ = note_writer.locate_table(_section(cols, [], '实收资本'), '实收资本')
    assert note_writer.cell_key(table, 'prior_amount') == 'begin_amount'
    row = {'values': [9, 4, 13], '_cell_modes': {'0': 'manual'}}
    data = {'name': '长期股权投资分类', 'headers': ['项目', '年初余额', '本期增加', '期末余额'], 'rows': [row],
            'columns': [{'key': key} for key in ['label', 'opening', 'increase', 'closing']]}
    table, _ = note_writer.locate_table({'_tables': [data]}, data['name'], exact=True)
    assert note_writer.read_table_cell(table, row, 'opening') == (True, 9, 'manual')
    assert note_writer.read_table_cell(table, row, 'prior_amount') == (True, 9, 'manual')


def test_soe_k6_asset_total_excludes_liability():
    from decimal import Decimal
    from app.services.formula_push.bindings import get_binding
    from app.services.formula_push.engine import load_push_rules

    binding = get_binding('K6')
    binding._last_tb_data = {code: {'期末余额': Decimal(n), '年初余额': Decimal(n - 1)}
                             for code, n in [('1481', 100), ('2245', 35)]}
    rule = next(r for r in load_push_rules() if r.rule_id == 'K6.note.main')
    rows = binding.note_rows({}, 'soe', rule)
    assert [(r['ending'], r['opening']) for r in rows if r['is_total']] == [(100, 99)]
    assert all(r['ending'] != 35 for r in rows)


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
