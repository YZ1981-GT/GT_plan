"""工作台 Excel 导出 / 导入（spec consol-note-mapping-workbench 任务 7 / R6）。"""
from __future__ import annotations

from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.services.consol_note_table_presets import row_presets, table_presets
from app.services.consol_note_workbench_excel import (
    ROW_HEADERS,
    SHEET_LISTS,
    SHEET_ROWS,
    SHEET_TABLES,
    TABLE_HEADERS,
    ImportFormatError,
    build_workbook,
    parse_workbook,
)
from app.services.consol_note_workbench_source import normalize_table_key, table_rows


def _table(name, rows, ordinal=0):
    return {"table_key": normalize_table_key(name), "ordinal": ordinal, "name": name,
            "headers": ["项目", "期末", "期初"], "rows": table_rows({"rows": rows})}


def _data():
    target = {"consol_section_id": "五-1-1", "title": "货币资金", "standalone_table_name": "货币资金",
              "headers": ["项目", "期末", "期初"], "template_rows": [
                  {"target_row_id": "t1", "canonical_name": "库存现金", "row_type": "data", "aliases": ["现金"],
                   "group": "", "group_label": "", "group_occurrence": 0},
                  {"target_row_id": "t2", "canonical_name": "银行存款", "row_type": "data", "aliases": [],
                   "group": "", "group_label": "", "group_occurrence": 0},
                  {"target_row_id": "t3", "canonical_name": "合计", "row_type": "total", "aliases": [],
                   "group": "", "group_label": "", "group_occurrence": 0}]}
    entities = [
        {"node_key": "A:subsidiary", "company_name": "甲", "template_variant": "soe", "status": "found",
         "sections": [{"note_section": "八、1", "section_title": "货币资金", "tables": [
             _table("货币资金", [["现金", "1"], ["银行存款", "2"], ["合计", "3"]]),
             _table("其他说明", [["x", "1"]])]}]},
        {"node_key": "B:subsidiary", "company_name": "乙", "template_variant": "soe", "status": "missing",
         "sections": []},
    ]
    source = {"consol_parent": "货币资金", "targets": [target], "entities": entities}
    tables = table_presets(source)
    return {**source, "table_mappings": tables, "row_mappings": row_presets(source, tables)}


def _wb(content):
    return load_workbook(BytesIO(content))


def test_blank_export_structure_and_dropdowns():
    wb = _wb(build_workbook(_data(), kind="blank"))
    assert wb.sheetnames == ["说明", SHEET_LISTS, SHEET_TABLES, SHEET_ROWS]
    assert wb[SHEET_LISTS].sheet_state == "hidden"
    ws = wb[SHEET_TABLES]
    assert [c.value for c in ws[1]][:-1] == TABLE_HEADERS
    assert ws[1][-1].value == "来源表结构标识" and ws.column_dimensions["I"].hidden
    assert ws.max_row == 3, "两张来源表各一行；读不到来源的企业不出现"
    assert all(row[6] in (None, "") for row in ws.iter_rows(min_row=2, values_only=True)), "空模板不带目标"
    assert ws.column_dimensions["A"].hidden and ws.column_dimensions["F"].hidden
    rows = wb[SHEET_ROWS]
    assert [c.value for c in rows[1]][:-1] == ROW_HEADERS and rows.max_row == 5
    validators = {str(v.sqref).split("2:")[0]: v.formula1 for v in rows.data_validations.dataValidation}
    assert validators == {"J": "WbTargets", "K": "WbActions",
                          "L": 'INDIRECT(IFERROR(INDEX(WbTargetRanges,MATCH($J2,WbTargets,0)),"WbEmpty"))'}
    assert wb.defined_names["WbTargetRows_1"].attr_text == "'选项清单'!$B$1:$B$3"
    assert "期末" not in str([c.value for c in rows[1]]), "不含金额列"


def test_prefilled_round_trip_has_no_diff():
    data = _data()
    result = parse_workbook(data, build_workbook(data, kind="prefilled"))
    assert result["invalid"] == [] and result["warnings"] == []
    assert result["diff"]["tables"] == {"added": 0, "changed": 0, "removed": 0}
    assert result["diff"]["rows"] == {"added": 0, "changed": 0, "removed": 0}
    assert {(r["source_label"], r["target_row_id"]) for r in result["row_mappings"]} == {
        ("现金", "t1"), ("银行存款", "t2"), ("合计", "t3")}


def _edit(content, sheet, row, column, value):
    wb = _wb(content)
    ws = wb[sheet]
    headers = [c.value for c in ws[1]]
    ws.cell(row=row, column=headers.index(column) + 1).value = value  # cell(value=None) 不会清空
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _append(content, sheet, copy_row):
    wb = _wb(content)
    ws = wb[sheet]
    ws.append([c.value for c in ws[copy_row]])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_reports_invalid_rows_with_reasons_and_changes():
    data = _data()
    content = build_workbook(data, kind="prefilled")
    content = _edit(content, SHEET_ROWS, 3, "目标行", "五-1-1｜1. 库存现金")      # 银行存款 → 库存现金：变更 + 合并映射
    content = _edit(content, SHEET_ROWS, 4, "处理方式", "删除")                 # 无效处理方式
    content = _append(content, SHEET_ROWS, 2)                                     # 与第 2 行重复
    content = _edit(content, SHEET_TABLES, 3, "合并表", "不存在｜表")             # 无效合并表
    result = parse_workbook(data, content)
    reasons = {(i["sheet"], i["row"]): i["reason"] for i in result["invalid"]}
    assert "处理方式" in reasons[(SHEET_ROWS, 4)]
    assert "重复" in reasons[(SHEET_ROWS, 6)]
    assert "不是本科目的合并表" in reasons[(SHEET_TABLES, 3)]
    actions = {r["source_label"]: r["mapping_action"] for r in result["row_mappings"]}
    assert actions == {"现金": "map_merge", "银行存款": "map_merge"}
    assert result["diff"]["rows"]["changed"] == 1 and result["diff"]["rows"]["removed"] == 1
    assert result["warnings"] and "1 行未处理" in result["warnings"][0]["reason"]


def test_import_row_needs_matching_table_mapping():
    data = _data()
    content = _edit(build_workbook(data, kind="prefilled"), SHEET_TABLES, 2, "合并表", None)
    result = parse_workbook(data, content)
    assert result["table_mappings"] == []
    assert {i["reason"] for i in result["invalid"]} == {"该行所在单体表在「表对应」里没有对应到这张合并表"}
    assert result["diff"]["tables"]["removed"] == 1


def test_import_format_errors():
    with pytest.raises(ImportFormatError, match="有效的 Excel"):
        parse_workbook(_data(), b"not an xlsx")
    wb = _wb(build_workbook(_data(), kind="blank"))
    del wb[SHEET_ROWS]
    buf = BytesIO()
    wb.save(buf)
    with pytest.raises(ImportFormatError, match="行对应"):
        parse_workbook(_data(), buf.getvalue())


def test_float_action_roundtrip_and_legacy_fixed_action():
    data = _data()
    rows = [{**r, "mapping_action": "float", "target_row_id": None} if r["source_label"] == "现金" else r
            for r in data["row_mappings"]]
    data["draft"] = {"payload": {"row_mappings": rows}}
    content = build_workbook(data, kind="prefilled")
    assert _wb(content)[SHEET_ROWS]["K2"].value == "浮动保留"
    content = _edit(content, SHEET_ROWS, 3, "处理方式", "映射")
    parsed = parse_workbook(data, content)
    assert not parsed["invalid"]
    assert parsed["diff"]["rows"] == {"added": 0, "changed": 0, "removed": 0}
    assert parsed["row_mappings"][0]["mapping_action"] == "float"
    assert parsed["row_mappings"][0]["target_row_id"] is None
    invalid = parse_workbook(data, _edit(content, SHEET_ROWS, 2, "目标行", "五-1-1｜1. 库存现金"))["invalid"]
    assert [(i["row"], i["reason"]) for i in invalid] == [(2, "浮动保留只适用于明细行，且不能填写目标行")]


def test_blank_compile_from_scratch_without_replacing_presets():
    data = _data()
    content = build_workbook(data, kind="blank")
    content = _edit(content, SHEET_TABLES, 2, "合并表", "五-1-1｜货币资金")
    content = _edit(content, SHEET_ROWS, 2, "合并表", "五-1-1｜货币资金")
    content = _edit(content, SHEET_ROWS, 2, "处理方式", "固定映射")
    content = _edit(content, SHEET_ROWS, 2, "目标行", "五-1-1｜1. 库存现金")
    result = parse_workbook(data, content)
    assert not result["invalid"]
    assert [r["target_row_id"] for r in result["row_mappings"]] == ["t1"]
    assert "2 行未处理" in result["warnings"][0]["reason"]
    assert len(data["row_mappings"]) == 3


def test_saved_empty_arrays_override_presets_and_half_finished_detects_saved_changes():
    data = _data()
    content = build_workbook(data, kind="prefilled")
    empty = parse_workbook(data, build_workbook(data, kind="blank"))
    assert empty["table_mappings"] == empty["row_mappings"] == empty["invalid"] == []
    assert empty["diff"]["tables"]["removed"] == 1 and empty["diff"]["rows"]["removed"] == 3
    data["draft"] = {"payload": {"table_mappings": [], "row_mappings": []}, "version": 2}
    with pytest.raises(ImportFormatError, match="已保存的对应发生变化"):
        parse_workbook(data, content)
    result = parse_workbook(data, build_workbook(data, kind="prefilled"))
    assert result["table_mappings"] == result["row_mappings"] == result["invalid"] == []
    assert result["diff"] == {key: {"added": 0, "changed": 0, "removed": 0} for key in ("tables", "rows")}


@pytest.mark.parametrize("key,value", [("project_id", "Q"), ("year", 2026), ("node_key", "B"),
                                       ("consol_parent", "应收票据")])
def test_current_workbook_cannot_cross_scope(key, value):
    data = {**_data(), "project_id": "P", "year": 2025, "node_key": "A"}
    content = build_workbook(data, kind="blank")
    with pytest.raises(ImportFormatError, match="企业范围或科目"):
        parse_workbook({**data, key: value}, content)


def test_same_visible_target_changed_version_is_rejected():
    data = _data()
    content = build_workbook(data, kind="prefilled")
    data["targets"][0]["template_version_id"] = "new-version"
    with pytest.raises(ImportFormatError, match="模板版本已变化"):
        parse_workbook(data, content)


def _legacy(content):
    book = _wb(content)
    book["说明"].delete_cols(2, 4)
    for sheet in (SHEET_TABLES, SHEET_ROWS):
        book[sheet].delete_cols(book[sheet].max_column)
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def test_legacy_works_but_refuses_ambiguous_source_at_original_excel_row():
    data = _data()
    content = _legacy(build_workbook(data, kind="prefilled"))
    assert not parse_workbook(data, content)["invalid"]
    with pytest.raises(ImportFormatError, match="企业节点已失效"):
        parse_workbook({**data, "scope_valid": False}, content)
    section = data["entities"][0]["sections"][0]
    data["entities"][0]["sections"].append({**section, "note_section": "八、2"})
    result = parse_workbook(data, content)
    assert result["table_mappings"] == result["row_mappings"] == []
    assert [(i["sheet"], i["row"]) for i in result["invalid"]] == [(SHEET_TABLES, 2), *[(SHEET_ROWS, i) for i in (2, 3, 4)]]
    assert all("同名同序号" in i["reason"] for i in result["invalid"])


def test_replaced_source_with_same_table_key_is_not_silently_used():
    data = _data()
    content = build_workbook(data, kind="prefilled")
    table = data["entities"][0]["sections"][0]["tables"][0]
    table["headers"] = ["项目", "本期", "上期"]
    result = parse_workbook(data, content)
    assert result["table_mappings"] == []
    assert "结构已变化" in result["invalid"][0]["reason"]


def test_preview_revision_tracks_confirmed_changes_even_with_saved_draft():
    data = _data()
    data["draft"] = {"payload": {"table_mappings": [], "row_mappings": []}, "version": 7}
    content = build_workbook(data, kind="blank")
    original = parse_workbook(data, content)
    data["confirmed_table_mappings"] = [next(m for m in data["table_mappings"] if m["consol_section_id"])]
    current = parse_workbook(data, content)
    assert original["draft_version"] == current["draft_version"] == 7
    assert original["preview_revision"] != current["preview_revision"]
