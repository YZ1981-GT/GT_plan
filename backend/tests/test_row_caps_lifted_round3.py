"""第三轮放开的三处行数上限：自定义底稿显示扫描 / 批量建项导入 / C24 分录（spec disclosure-dynamic-rows-from-workpaper R10）。"""
from __future__ import annotations

import openpyxl

from app.services import batch_project_workbook as bpw
from app.services import custom_workpaper_projection as cwp


def _sheet(rows: int, *, pad_to: int | None = None):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(1, rows + 1):
        ws.cell(row=r, column=1, value=f"行{r}")
        ws.cell(row=r, column=2, value=r)
    if pad_to:
        ws.cell(row=pad_to, column=1).number_format = "0.00"  # 格式把 max_row 撑大，但没有数据
    return ws


def test_custom_projection_reads_beyond_500_rows():
    grid = cwp._extract_identity_grid(_sheet(1200))
    assert grid["max_row"] == 1200
    assert "A1200" in grid["cells"]


def test_custom_projection_trims_formatting_only_tail():
    ws = _sheet(30, pad_to=300000)
    assert ws.max_row == 300000
    grid = cwp._extract_identity_grid(ws)
    assert grid["max_row"] == 30, "格式撑出来的空尾巴不能当数据，也不能因此卡住"


def test_batch_import_limit_is_unbounded_but_template_range_finite():
    from app.core.import_limits import IMPORT_ROW_LIMIT

    assert bpw.MAX_IMPORT_ROWS == IMPORT_ROW_LIMIT
    assert 0 < bpw.TEMPLATE_RANGE_ROWS < 100000
