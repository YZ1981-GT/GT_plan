"""页签解析 · 前后端对拍重放（多科目，spec formula-center-subject-rollout 批 1）。

夹具 ``tests/fixtures/sheet_code_parity/{code}.json`` 由前端 vitest ``generateSheetCodeParity.spec.ts`` 用页面真函数
``resolve{C}SheetCode`` 生成（fast-check 采样 + 固定例 + 页签清单默认名，LF、无时间戳）；本文件用同一输入重放后端
``resolve_{code}_sheet_code``，断言逐条相等。任一侧改判定顺序 / 关键字 / 附注规则，另一侧必红。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub.d4_formula_instance import resolve_d4_sheet_code
from app.services.formula_hub.d5_formula_instance import resolve_d5_sheet_code
from app.services.formula_hub.d6_formula_instance import resolve_d6_sheet_code
from app.services.formula_hub.d7_formula_instance import resolve_d7_sheet_code

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sheet_code_parity"

RESOLVERS = {
    "D4": resolve_d4_sheet_code,
    "D5": resolve_d5_sheet_code,
    "D6": resolve_d6_sheet_code,
    "D7": resolve_d7_sheet_code,
}


def _cases(code: str) -> list[dict[str, str]]:
    return json.loads((FIXTURES / f"{code.lower()}.json").read_text("utf-8"))["cases"]


_PARAMS = [(code, c["input"], c["expected"]) for code in RESOLVERS for c in _cases(code)]


@pytest.mark.parametrize(("code", "sheet", "expected"), _PARAMS, ids=[f"{p[0]}-{i}" for i, p in enumerate(_PARAMS)])
def test_backend_resolver_replays_frontend(code, sheet, expected):
    assert RESOLVERS[code](sheet) == expected


@pytest.mark.parametrize("code", sorted(RESOLVERS))
def test_fixture_is_lf_and_nontrivial(code):
    """夹具恒 LF、条数有下限——防夹具被清空 / 换行回流假绿。"""
    raw = (FIXTURES / f"{code.lower()}.json").read_bytes()
    assert b"\r\n" not in raw, "夹具必须 LF（.gitattributes 已登记 eol=lf）"
    cases = _cases(code)
    assert len(cases) >= 40
    results = {c["expected"] for c in cases}
    for branch in ("skip", code, f"{code}A", f"{code}-1", "附注上市", "附注国企"):
        assert branch in results, f"{code} 夹具应覆盖分支 {branch}"
