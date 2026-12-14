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
    assert [c.value for c in ws[1]] == TABLE_HEADERS
    assert ws.max_row == 3, "两张来源表各一行；读不到来源的企业不出现"
    assert all(row[6] in (None, "") for row in ws.iter_rows(min_row=2, values_only=True)), "空模板不带目标"
    assert ws.column_dimensions["A"].hidden and ws.column_dimensions["F"].hidden
    rows = wb[SHEET_ROWS]
    assert [c.value for c in rows[1]] == ROW_HEADERS and rows.max_row == 5
    assert len(rows.data_validations.dataValidation) == 3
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
