"""D2 页签名解析：后端移植与前端契约逐条一致（spec formula-center-generalization-and-coverage 任务 14.1，R7.1）。

用例表照搬前端 ``composables/__tests__/d2SheetRouting.spec.ts``（``normalizeD2SheetName``）的输入输出；
末尾三条是 JS 正则语义（``$`` 不认串尾换行、``\\d`` 只认 ASCII、尾随空格不算编码）的移植边界，
期望值由 node 对同一正则实跑得出。
"""
from __future__ import annotations

import pytest

from app.services.formula_hub.d2_formula_instance import resolve_d2_sheet_code

FRONTEND_TABLE = [
    # 披露 sheet 优先于 wp_code 后缀
    ("附注披露信息（国企）D2-1", "附注国企"),
    ("附注披露信息(上市公司）D2-1", "附注上市"),
    ("附注披露信息(国企)", "附注国企"),
    ("附注披露信息(上市公司)", "附注上市"),
    ("附注披露信息（国有企业）", "附注国企"),
    ("附注披露信息（国有企业）D2-1", "附注国企"),
    # 非披露 sheet 仍按 wp_code 后缀分发
    ("审定表D2-1", "D2-1"),
    ("明细表D2-2", "D2-2"),
    ("坏账准备明细表D2-3", "D2-3"),
    ("调整分录汇总表D2-4", "D2-4"),
    ("应收账款实质性程序表D2A", "D2A"),
    ("底稿目录", "目录"),
    ("截止测试", "截止测试"),
    # 缺省与未知 sheet 的兜底
    (None, "D2"),
    ("", "D2"),
    ("D2 应收账款", "D2"),
    ("GT_Custom", "GT_Custom"),
]

JS_REGEX_EDGES = [
    ("审定表D2-1\n", "审定表D2-1\n"),
    ("审定表D2-\u0661", "审定表D2-\u0661"),
    ("明细D2-2 ", "明细D2-2 "),
]


@pytest.mark.parametrize(("sheet", "expected"), FRONTEND_TABLE + JS_REGEX_EDGES)
def test_resolve_d2_sheet_code_matches_frontend(sheet, expected):
    assert resolve_d2_sheet_code(sheet) == expected


def test_disclosure_keys_are_known_html_sheets():
    """前端用例「披露键落在 GtD2 已知 HTML sheet 集合内」：两种披露页签都落到附注键。"""
    assert resolve_d2_sheet_code("附注披露信息（国企）D2-1") in {"附注上市", "附注国企"}
    assert resolve_d2_sheet_code("附注披露信息(上市公司）D2-1") in {"附注上市", "附注国企"}
