"""合并附注明细映射工作台来源读取（spec consol-note-mapping-workbench 任务 2）。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.consol_note_workbench_source import (
    _entity_sections,
    _source_tables,
    _wanted_sections,
    normalize_table_key,
    subject_entries,
    table_rows,
)


@pytest.mark.parametrize(("raw", "expected_same_as"), [
    ("（1）按账龄披露应收账款", "按账龄披露应收账款"),
    ("(1) 按账龄披露应收账款", "按账龄披露应收账款"),
    ("1、按账龄披露应收账款", "按账龄披露应收账款"),
    ("一、按账龄披露 应收账款", "按账龄披露应收账款"),
    ("（一）1.按账龄披露应收账款", "按账龄披露应收账款"),
])
def test_normalize_table_key_strips_numbering_and_spaces(raw, expected_same_as):
    assert normalize_table_key(raw) == normalize_table_key(expected_same_as)
    assert normalize_table_key(raw)


def test_normalize_table_key_keeps_distinct_names_distinct():
    assert normalize_table_key("按账龄披露") != normalize_table_key("按坏账计提方法分类披露")
    assert normalize_table_key("") == "" and normalize_table_key(None) == ""


def test_table_rows_groups_occurrence_amount_and_skips_placeholders():
    rows = table_rows({"rows": [
        {"label": "按单项计提坏账准备", "values": ["100", "90"]},
        {"label": "其中：", "values": []},
        {"label": "甲公司", "values": ["60", ""]},
        {"label": "按组合计提坏账准备", "values": ["200", "180"]},
        {"label": "其中：", "values": []},
        {"label": "甲公司", "values": ["X.XX", "5"]},
        {"label": "", "values": ["1"]},
        {"label": "可扩行", "row_type": "expandable", "values": []},
        ["合计", "300", "270"],
    ]})
    labels = [r["label"] for r in rows]
    assert labels == ["按单项计提坏账准备", "其中：", "甲公司", "按组合计提坏账准备", "其中：", "甲公司", "合计"]
    jia = [r for r in rows if r["label"] == "甲公司"]
    assert [r["occurrence"] for r in jia] == [0, 1]
    assert jia[0]["group"] != jia[1]["group"], "同名行按所在分组区分"
    assert jia[0]["amount"] == 60 and jia[1]["amount"] == 5, "取第一个数值单元格，占位符不算"
    assert rows[-1]["row_type"] == "total"


def _note(section="八、5", title="应收账款", tables=None, **kw):
    return SimpleNamespace(note_section=section, section_title=title, is_empty=kw.get("is_empty", False),
                           is_stale=kw.get("is_stale", False), last_sync_source=None,
                           sort_order=0, table_data={"_tables": tables or []})


def test_source_tables_keys_and_ordinals_for_same_named_tables():
    note = _note(tables=[
        {"name": "（1）按账龄披露应收账款", "headers": ["账龄", "期末"], "rows": [["1年以内", "10"]]},
        {"name": "组合计提项目", "rows": [["A", "1"]]},
        {"name": "组合计提项目", "rows": [["B", "2"]]},
    ])
    items = _source_tables(note)
    # 表清单（tables）：键与 ordinal 口径不变
    tables = [t for t in items if t.get("_kind") != "heading"]
    assert [(t["name"], t["ordinal"]) for t in tables] == [
        ("（1）按账龄披露应收账款", 0), ("组合计提项目", 0), ("组合计提项目", 1)]
    assert tables[0]["table_key"] == normalize_table_key("按账龄披露应收账款")
    assert tables[0]["headers"] == ["账龄", "期末"]
    # 树形条目（items）：多表章节每张表前有标题行（R1.2 各级标题层级）
    assert [(i.get("_kind"), i.get("title") or i.get("name")) for i in items] == [
        ("heading", "（1）按账龄披露应收账款"), ("table", "（1）按账龄披露应收账款"),
        ("heading", "组合计提项目"), ("table", "组合计提项目"),
        ("heading", "组合计提项目"), ("table", "组合计提项目")]


def test_source_tables_single_table_section_has_no_headings():
    """单表章节不插标题行（章节标题即表名，插了是重复噪音）。"""
    note = _note(tables=[{"name": "货币资金", "headers": ["项目", "期末"], "rows": [["现金", "1"]]}])
    items = _source_tables(note)
    assert [i.get("_kind") for i in items] == ["table"]
    assert items[0]["name"] == "货币资金"


def test_entity_sections_status_and_reasons():
    wanted = [("八、5", "应收账款")]
    found, status, reason = _entity_sections([_note(tables=[{"name": "t", "rows": [["a", "1"]]}])], wanted)
    assert status == "found" and not reason and len(found[0]["tables"]) == 1

    assert _entity_sections([], wanted)[1:] == ("missing", "单体附注未生成章节 八、5")
    assert _entity_sections([_note(is_empty=True)], wanted)[1] == "not_applicable"
    assert _entity_sections([_note(is_stale=True)], wanted)[1] == "stale"
    # 按章节标题也能认到（子企业附注模板与合并口径章节号不同）
    assert _entity_sections([_note(section="五、5", tables=[{"name": "t", "rows": []}])], wanted)[1] == "found"


def test_entity_sections_partial_problem_is_reported_with_found():
    wanted = [("八、5", "应收账款"), ("八、6", "")]
    _, status, reason = _entity_sections([_note(tables=[{"name": "t", "rows": []}])], wanted)
    assert status == "found" and "八、6" in reason


def test_wanted_sections_cross_template_uses_std_source():
    entries = [
        {"standalone_note_section": "八、5", "standalone_section_title": "应收账款",
         "standalone_source_by_std": {"listed": {"note_section": "五、5", "section_title": "应收账款"}}},
        {"standalone_note_section": "八、5", "standalone_section_title": "应收账款"},
    ]
    assert _wanted_sections(entries, "soe", "soe") == [("八、5", "应收账款")]
    assert _wanted_sections(entries, "listed", "soe") == [("五、5", "应收账款")]


def test_subject_entries_cover_receivables_in_order():
    entries = subject_entries("soe", "应收账款")
    ids = [e["consol_section_id"] for e in entries]
    assert ids[:2] == ["五-5-1", "五-5-2"] and len(ids) >= 10
    assert all(e["consol_parent"] == "应收账款" for e in entries)
    assert subject_entries("soe", "不存在的科目") == []
