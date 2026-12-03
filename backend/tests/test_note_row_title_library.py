"""附注行标题库与公式推送按标题补行（spec disclosure-dynamic-rows-from-workpaper R9）。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.services.formula_push import note_writer
from app.services.formula_push.note_row_insert import insert_missing_rows, prune_after_push
from app.services.note_row_title_library import insert_position, match_title, table_titles

BACKEND = Path(__file__).resolve().parents[1]


def test_library_is_in_sync_with_templates():
    p = subprocess.run([sys.executable, str(BACKEND / "scripts" / "gen" / "gen_note_row_title_library.py"), "--check"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={"PYTHONIOENCODING": "utf-8", **__import__("os").environ})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "一致" in p.stdout


def test_cash_table_titles_follow_template_order():
    titles = [t["label"] for t in table_titles("soe", "八、1", "货币资金")]
    assert titles[:4] == ["库存现金", "银行存款", "其他货币资金", "数字货币"]
    assert "合计" in titles
    assert table_titles("soe", "八、1", "不存在的表") == []


def test_match_title_variants():
    titles = table_titles("soe", "八、1", "货币资金")
    assert match_title(titles, ["数字货币"]) == "数字货币"
    assert match_title(titles, ["银行存款_1002"]) == "银行存款"
    assert match_title(titles, ["合计"]) is None, "合计行不按标题补"
    assert match_title(titles, ["应收账款"]) is None


def test_insert_position_keeps_template_order():
    titles = table_titles("soe", "八、1", "货币资金")
    rows = [{"label": "库存现金"}, {"label": "银行存款"}, {"label": "合计", "is_total": True}]
    assert insert_position(rows, titles, "数字货币") == 2, "排在合计之前"
    assert insert_position(rows, titles, "其他货币资金") == 2
    assert insert_position(rows, titles, "其中：存放在境外的款项总额") == 3, "模板里在合计之后"


def _cash_table_data():
    return {
        "_source": "workpaper",
        "sub_table_data": {"货币资金": [
            {"label": "库存现金", "end_amount": 10, "prior_amount": 5},
            {"label": "合计", "end_amount": 10, "prior_amount": 5, "is_total": True},
        ]},
        "_sub_table_columns": {"货币资金": [
            {"key": "label", "is_label": True}, {"key": "end_amount", "format": "amount"},
            {"key": "prior_amount", "format": "amount"},
        ]},
    }


def _row(label, end, prior=0.0):
    return {"label": label, "note_label": label, "ending": end, "ending_resolved": True,
            "opening": prior, "opening_resolved": True}


def test_insert_missing_rows_only_for_nonzero_template_rows():
    td = _cash_table_data()
    table, _ = note_writer.locate_table(td, "货币资金")
    added = insert_missing_rows(
        table, table_data=td, table_name="货币资金", template_type="soe", section="八、1",
        data_rows=[_row("银行存款", 200), _row("其他货币资金", 0), _row("库存现金", 10), _row("自编行", 9)],
        fields=["end_amount", "prior_amount"])
    assert added == ["银行存款"]
    assert [r["label"] for r in td["sub_table_data"]["货币资金"]] == ["库存现金", "银行存款", "合计"]


def test_template_format_tables_are_not_touched():
    td = {"_tables": [{"name": "货币资金", "rows": [{"label": "库存现金", "values": [1, 2]}]}]}
    table, _ = note_writer.locate_table(td, "货币资金")
    assert insert_missing_rows(table, table_data=td, table_name="货币资金", template_type="soe", section="八、1",
                               data_rows=[_row("银行存款", 200)], fields=["end_amount"]) == []
    assert prune_after_push(td, table) == 0


def test_prune_after_push_drops_empty_skeleton_rows():
    td = _cash_table_data()
    td["sub_table_data"]["货币资金"].insert(1, {"label": "数字货币", "end_amount": None, "prior_amount": None})
    table, _ = note_writer.locate_table(td, "货币资金")
    assert prune_after_push(td, table) == 1
    assert table.rows is td["sub_table_data"]["货币资金"], "就地改，推送后续写同一列表"
    assert [r["label"] for r in table.rows] == ["库存现金", "合计"]
