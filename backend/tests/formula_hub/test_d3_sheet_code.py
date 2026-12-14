"""D3 页签名解析：后端移植与前端契约逐条一致（spec d3-formula-center-onboarding-pilot 任务 2.2，R1.4 / R1.5）。

用例表照搬前端 ``__tests__/useD3SheetRouting.spec.ts``（``resolveD3SheetCode``）的输入输出；
``JS_SEMANTICS`` 是 JS 正则 / trim 语义（``$`` 不认串尾换行、``\\s*$`` 吃掉尾随空格）的移植边界，
期望值由 node 对前端真函数实跑得出（2026-12-14，_fe_probe）。
"""
from __future__ import annotations

import pytest

from app.services.formula_hub.d3_formula_instance import resolve_d3_sheet_code

FRONTEND_TABLE = [
    # D3 主入口
    ("D3", "D3"),
    ("预收账款D3", "D3"),
    # 尾部编码优先
    ("预收账款审定表D3-1", "D3-1"),
    ("预收账款明细表D3-2", "D3-2"),
    ("预收账款审计程序表D3A", "D3A"),
    # 附注披露路由（含任务 2.1 修的「国有」）
    ("附注披露信息（上市公司）", "附注上市"),
    ("附注披露信息（国企）", "附注国企"),
    ("附注披露信息（国有企业）", "附注国企"),
    # 模糊关键字兜底
    ("账龄1年以上检查表", "D3-5"),
    ("关联关系及交易检查表", "D3-6"),
    # 跳过页、目录、空名
    ("GT_Custom", "skip"),
    ("底稿目录", "directory"),
    ("", "D3"),
    (None, "D3"),
]

# node 实跑前端真函数得出的边界期望（JS `$` 不认串尾换行；`\s*$` 连换行一起吃掉；trim 后判主入口）
JS_SEMANTICS = [
    ("审定表D3-1\n", "D3-1"),          # 尾部编码正则命中（`-\d+` 后 `\s*\Z` 吃掉换行）
    ("明细D3-2 ", "D3-2"),             # 尾随空格被 `\s*$` 吃掉
    ("D3-1 \n", "D3-1"),
    ("  GT_Custom  ", "skip"),         # skip 判定先 trim
    ("GT_Custom\n", "skip"),
    ("预收账款D3\n", "D3"),            # trim 后以 D3 结尾
    ("X D3Y", "X D3Y"),                # D3 不在尾、也不匹配 `^D3\s`（trim 后 "D3Y" 不含空格）⇒ 原名
    ("D3-A", "D3-A"),                  # 编码正则只认 D3A / D3-n
    ("D31", "D31"),
    ("D3-8", "D3-8"),                  # 合法编码形状，即使标签表没有这张表也照发
    ("预收账款D3-2备注", "D3-2"),      # 尾部编码不中（备注在尾），关键字 includes('D3-2') 兜底
    ("底稿目录D3", "directory"),       # 目录判定先于主入口
    ("D3-1审定表", "D3-1"),            # 尾部无编码 ⇒ 关键字兜底
    ("D3A说明", "D3A说明"),            # D3A 不在尾部 ⇒ 原名透传
    ("检查D3-7", "D3-7"),
    ("凭证抽查表", "D3-7"),
    ("长期挂账", "D3-5"),
    ("关联方往来", "D3-6"),
    ("审定表", "D3-1"),
    ("明细表D3-2x", "D3-2"),           # trim 后 `D3$` 不中（尾是 x），关键字「明细表」兜底
    ("D3 x", "D3"),                    # `^D3\s`（trim 后）
    ("  D3", "D3"),                    # trim 后全等
    ("D3-01", "D3-01"),                # `-\d+` 允许前导 0
]


@pytest.mark.parametrize(("sheet", "expected"), FRONTEND_TABLE + JS_SEMANTICS)
def test_resolve_d3_sheet_code_matches_frontend(sheet, expected):
    assert resolve_d3_sheet_code(sheet) == expected


def test_disclosure_guoyou_and_guoyou_quo_are_same_key():
    """任务 2.1（Q2 / G4）：「国企」与「国有」都落到附注国企，与 resolveD3SheetLabel、D2 一致。"""
    assert resolve_d3_sheet_code("附注披露信息（国企）") == resolve_d3_sheet_code("附注披露信息（国有企业）") == "附注国企"


def test_main_entry_key_removed_from_label_map_still_routes():
    """标签表删主入口键（任务 2.1）后，"D3" 仍由路由判为主入口，不因表里没键而变。"""
    assert resolve_d3_sheet_code("D3") == "D3"


def test_every_label_map_default_routes_back_to_its_key():
    """往返性质（R1.3）：每个标签键的默认 sheet 名经路由回到自己的键（前端 spec 同步钉死）。"""
    from pathlib import Path

    import re as _re

    labels = (
        Path(__file__).resolve().parents[3]
        / "audit-platform" / "frontend" / "src" / "components" / "workpaper"
        / "composables" / "d3SheetLabels.ts"
    ).read_text(encoding="utf-8")
    body = _re.search(r"D3_SHEET_LABEL_MAP[^=]*=\s*\{(.*?)\n\}", labels, _re.S).group(1)
    keys = [next(g for g in m.groups() if g) for m in _re.finditer(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([^\s:'\"]+))\s*:", body, _re.M)]
    defaults = _re.findall(r":\s*'([^']+)'", body)
    assert keys, "读不到 D3_SHEET_LABEL_MAP 键"
    for key, default in zip(keys, defaults):
        assert resolve_d3_sheet_code(default) == key, f"默认名 {default!r} 应路由回 {key!r}"