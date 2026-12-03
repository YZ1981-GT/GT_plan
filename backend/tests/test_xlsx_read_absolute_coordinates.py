"""xlsx_read_adapter 绝对坐标守卫：细则引擎按 ws.cell(行, 列) 取格，网格必须从 A1 起算。"""
from __future__ import annotations

import ast
from pathlib import Path

import openpyxl

from app.services.xlsx_read_adapter import read_sheet_values


def _offset_book(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["C3"] = "label"
    ws["D4"] = 42
    p = tmp_path / "offset.xlsx"
    wb.save(p)
    return p


def test_absolute_true_keeps_excel_coordinates(tmp_path: Path) -> None:
    grid = read_sheet_values(_offset_book(tmp_path), "S", absolute=True)
    assert grid[2][2] == "label"
    assert grid[3][3] == 42


def test_default_is_still_cropped_and_openpyxl_path_is_absolute(tmp_path: Path) -> None:
    p = _offset_book(tmp_path)
    cropped = read_sheet_values(p, "S")
    assert cropped[0][0] == "label"  # 默认保留裁剪行为，其他调用方依赖它
    ab = read_sheet_values(p, "S", prefer_calamine=False)
    assert ab[2][2] == "label"


def test_fine_rule_engine_reads_with_absolute_coordinates() -> None:
    """细则引擎的 read_sheet_values 调用必须带 absolute=True（AST，不吃注释）。"""
    src = Path(__file__).resolve().parents[1] / "app/services/wp_fine_rule_engine.py"
    calls = [
        n for n in ast.walk(ast.parse(src.read_text(encoding="utf-8")))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "read_sheet_values"
    ]
    assert calls, "防空转：细则引擎里应有 read_sheet_values 调用"
    for c in calls:
        kw = {k.arg: k.value for k in c.keywords}
        assert isinstance(kw.get("absolute"), ast.Constant) and kw["absolute"].value is True
