"""大 sheet 引擎选择守卫：≥50 万行**不得**回退 openpyxl（2026-12-02）。

## 缺陷

`pipeline._choose_excel_iter` 曾在 `sheet_row_estimate >= _CALAMINE_PARSE_MAX_ROWS`
（50 万）时回退 `openpyxl`。而 openpyxl ``read_only`` 信任 xlsx 的
``<dimension ref>`` —— 该元数据被写成 ``A1`` 时只读到 **1 行**。

意味着：**行数 ≥ 50 万 + dimension 谎报 = 导入 1 行、静默无报错**。
实测样本：陕西华氏 72.9 MB / 497,711 行，dimension = ``A1``。

## 守卫

AST 静态断言 `_choose_excel_iter`：
1. 大 sheet 分支**不得**返回 `iter_excel_rows_from_path`（openpyxl）；
2. 无论如何都必须返回 `iter_excel_rows_from_path_calamine`（calamine 忽略 dimension）。

用 AST 而非文本匹配 —— 注释里提到 `iter_excel_rows_from_path` 是正常的
（解释「为什么不再回退」），文本匹配会误判。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

# backend/tests/ledger_import/xxx.py → parents[2] = backend/
PIPELINE = (Path(__file__).resolve().parents[2]
            / "app" / "services" / "ledger_import" / "pipeline.py")


def _find_func(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"pipeline.py 里找不到 {name}")


def _returned_names(func: ast.FunctionDef) -> list[str]:
    """函数体内所有 `return <Name>` 的 Name（忽略 `return None` / 表达式）。"""
    out: list[str] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Name):
            out.append(node.value.id)
    return out


@pytest.fixture(scope="module")
def choose_func() -> ast.FunctionDef:
    tree = ast.parse(PIPELINE.read_text(encoding="utf-8"), filename=str(PIPELINE))
    return _find_func(tree, "_choose_excel_iter")


def _returns_openpyxl_outside_flag_guard(func: ast.FunctionDef) -> list[int]:
    """返回 openpyxl 解析器、且**不在** `if not use_calamine_global` 分支里的行号。

    「flag off 时退回 openpyxl」是合规的（用户显式关闭 calamine）；
    「行数 ≥ 阈值时回退 openpyxl」才是缺陷（dimension 谎报会静默丢行）。
    """
    # 收集 flag-off 保护块内所有 Return 的行号
    flag_guarded: set[int] = set()
    for node in ast.walk(func):
        if not isinstance(node, ast.If):
            continue
        test_src = ast.unparse(node.test)
        if "use_calamine_global" in test_src:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return):
                    flag_guarded.add(sub.lineno)

    bad: list[int] = []
    for node in ast.walk(func):
        if (isinstance(node, ast.Return) and isinstance(node.value, ast.Name)
                and node.value.id == "iter_excel_rows_from_path"
                and node.lineno not in flag_guarded):
            bad.append(node.lineno)
    return bad


def test_large_sheet_never_falls_back_to_openpyxl(choose_func):
    """🔴 核心断言：**除 flag off 降级外**，任何分支都不许返回 openpyxl 解析器。

    修复前它在大 sheet 分支 `return iter_excel_rows_from_path`（openpyxl），
    配合 dimension 谎报会静默只导入 1 行
    （实测：陕西华氏 72.9 MB / 497,711 行只读到 1 行）。
    """
    bad = _returns_openpyxl_outside_flag_guard(choose_func)
    assert not bad, (
        f"`_choose_excel_iter` 在 flag-off 保护块之外返回了 openpyxl（行号 {bad}）—— "
        "大 sheet + <dimension> 谎报时 openpyxl read_only 只读到 1 行，导入静默丢数据"
    )


def test_calamine_is_the_only_parser_returned(choose_func):
    """反向断言：calamine 分支必须真的存在（防止整个函数被改成恒返 openpyxl）。"""
    names = _returned_names(choose_func)
    assert "iter_excel_rows_from_path_calamine" in names, (
        f"`_choose_excel_iter` 不再返回 calamine 解析器：{names}"
    )


def test_function_still_branches_on_flag(choose_func):
    """flag 关闭时仍可退回 openpyxl（这是合规的：flag off = 用户显式选择）。"""
    src = ast.unparse(choose_func)
    assert "use_calamine_global" in src, (
        "`_choose_excel_iter` 不再检查 use_calamine_global —— flag off 的降级路径没了"
    )
