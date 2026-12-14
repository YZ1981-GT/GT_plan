"""Property 1：PIN 候选覆盖判定（spec d1-formula-center-value-and-binding-closure，任务 3.2）。

被测纯函数在 Parity_Guard（``test_d1_surfaced_catalog_parity.py``）里：``pin_candidates`` / ``pin_coverage``。
这里按文件路径加载该模块（固定注册名 ``_d1_parity_guard``，变异脚本可替换同一模块对象上的函数），
每次调用时经模块属性取函数，替换后立即生效。

**Validates: Requirements 2.1, 2.3, 2.4**
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from hypothesis import example, given, settings
from hypothesis import strategies as st

_GUARD_NAME = "_d1_parity_guard"
_GUARD_PATH = Path(__file__).with_name("test_d1_surfaced_catalog_parity.py")


def _load_guard():
    mod = sys.modules.get(_GUARD_NAME)
    if mod is None:
        spec = importlib.util.spec_from_file_location(_GUARD_NAME, _GUARD_PATH)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[_GUARD_NAME] = mod
        spec.loader.exec_module(mod)
    return mod


guard = _load_guard()

# 小字母表，让 pinned / 豁免键与候选频繁撞上
_IDS = st.sampled_from(["a", "b", "c", "d", "e"])
_CATEGORIES = st.sampled_from(["计算", "logic_check", "取数"])
_WITH_OP = ["A+B", "A−B", "A÷B", "Σ明细", "IF(A>0,A,0)", "MAX(A,B)", "A×0.05", "差异≠0", "甲→乙", "甲 ⇒ 乙"]
_WITHOUT_OP = ["取自 D1-2", "TB 期末余额", "", "附注主表"]
_FORMULAS = st.sampled_from(_WITH_OP + _WITHOUT_OP)

_ENTRY = st.fixed_dictionaries({"id": _IDS, "category": _CATEGORIES, "formula": _FORMULAS})
_META = st.lists(_ENTRY, max_size=8)
_PINNED = st.sets(_IDS, max_size=5)
_EXEMPT = st.dictionaries(_IDS, st.sampled_from(["页面模板表达式，无可钉片段", "算式在后端"]), max_size=3)


def _expected_candidates(meta: list[dict]) -> set[str]:
    """按 R2.1 定义独立计算：分类在两类之内且 formula 含运算符（用守卫同一份 _OPERATOR）。"""
    return {e["id"] for e in meta
            if e["category"] in ("计算", "logic_check") and guard._OPERATOR.search(e["formula"])}


# Feature: d1-formula-center-value-and-binding-closure, Property 1: PIN 候选覆盖判定
@settings(max_examples=5, deadline=None)
@given(meta=_META, pinned=_PINNED, exempt=_EXEMPT)
# 固定例：豁免了已钉住的候选（R2.3 过期豁免）
@example(meta=[{"id": "a", "category": "计算", "formula": "A+B"}], pinned={"a"},
         exempt={"a": "页面模板表达式，无可钉片段"})
# 固定例：豁免了不是候选的 id（R2.4 过期豁免）
@example(meta=[{"id": "a", "category": "取数", "formula": "取自 D1-2"}], pinned=set(),
         exempt={"b": "算式在后端"})
def test_pin_coverage_property(meta, pinned, exempt):
    candidates = guard.pin_candidates(meta)
    assert candidates == _expected_candidates(meta)

    coverage, problems = guard.pin_coverage(candidates, pinned, exempt)

    expected_ok = (candidates <= pinned | set(exempt)) and (set(exempt) <= candidates - pinned)
    assert (problems == []) == expected_ok, (candidates, pinned, exempt, problems)

    expected_cov = len(candidates & pinned) / len(candidates) if candidates else 1.0
    assert coverage == expected_cov
