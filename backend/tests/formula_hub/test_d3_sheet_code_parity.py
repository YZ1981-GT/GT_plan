"""D3 页签解析 · 前后端对拍重放（spec d3-formula-center-onboarding-pilot 任务 2.3，Property 1）。

夹具 ``tests/fixtures/d3_sheet_code_parity.json`` 由前端 vitest ``generateD3SheetCodeParity.spec.ts``
用页面真函数 ``resolveD3SheetCode`` 生成（fast-check 采样 + 固定例，LF、无时间戳）；本文件用同一输入
重放后端 :func:`resolve_d3_sheet_code`，断言逐条相等。任一侧改判定顺序 / 关键字 / 附注规则，另一侧必红。

变异靶（design C1，各自应打红）：后端去掉「国有」判定、附注判定挪到关键字兜底之后、``\\Z`` 改 ``$``。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub.d3_formula_instance import resolve_d3_sheet_code

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d3_sheet_code_parity.json"

CASES = json.loads(FIXTURE.read_text("utf-8"))["cases"]


@pytest.mark.parametrize(
    ("sheet", "expected"),
    [(c["input"], c["expected"]) for c in CASES],
    ids=[f"{i}" for i in range(len(CASES))],
)
def test_resolve_d3_sheet_code_replays_frontend(sheet, expected):
    assert resolve_d3_sheet_code(sheet) == expected


def test_fixture_is_lf_and_nontrivial():
    """夹具恒 LF（.gitattributes eol=lf）、条数与分支覆盖有下限——防夹具被清空 / 换行回流假绿。"""
    raw = FIXTURE.read_bytes()
    assert b"\r\n" not in raw, "夹具必须 LF（.gitattributes 已登记 eol=lf）"
    assert len(CASES) >= 40
    results = {c["expected"] for c in CASES}
    for branch in ("skip", "directory", "D3", "D3A", "D3-1", "D3-5", "附注上市", "附注国企"):
        assert branch in results, f"夹具应覆盖分支 {branch}"