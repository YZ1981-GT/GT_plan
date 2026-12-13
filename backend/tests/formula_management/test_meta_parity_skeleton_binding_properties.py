"""通用守卫骨架 ``binding_completeness_problems`` 的性质测试（spec formula-center-generalization-and-coverage
任务 8.5，Property 10；R6.4）。

虚构科目 X7 的元数据 id / 值绑定 / 勾稽绑定 / Realtime 登记全部在内存里生成，期望问题集合按集合运算独立算出，
与骨架的输出逐条比对（点名的 id 与问题类别都要对上，无多报、无漏报）。用例名不含「d1」。
"""
from __future__ import annotations

import re
from collections import Counter

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings
from tests.formula_management import meta_parity_skeleton as sk

_SUBJECT = "X7"
_POOL = tuple(f"x7.{c}" for c in "abcdefgh")
_GONE = ("x7.gone1", "x7.gone2")
_REASONS = ("只在前端算", "页面现算", "", "  ")

# 骨架问题文案 → (类别, id)；id 不含空白与全角冒号
_PATTERNS = (
    (re.compile(rf"^{_SUBJECT} 的 (\S+?)：既无值绑定"), "unbound"),
    (re.compile(r"^Realtime_Registry 的 (\S+) 已有值绑定"), "value-bound"),
    (re.compile(r"^Realtime_Registry 的 (\S+) 已有勾稽绑定"), "check-bound"),
    (re.compile(rf"^Realtime_Registry 的 (\S+) 不在 {_SUBJECT} 元数据里"), "not-in-meta"),
    (re.compile(r"^Realtime_Registry 的 (\S+) 没写理由"), "empty-reason"),
)


def _bindings(value_ids: set[str], check_ids: set[str]) -> SubjectBindings:
    return SubjectBindings(tuple(Binding(i, "X7-rows", "_aggregate", f"f{n}") for n, i in enumerate(sorted(value_ids))),
                           {i: f"x7.gap.{i}" for i in sorted(check_ids)})


def _classify(problem: str) -> tuple[str, str]:
    for pattern, kind in _PATTERNS:
        m = pattern.match(problem)
        if m:
            return kind, m.group(1)
    raise AssertionError(f"认不出的问题文案：{problem}")


def _expected(meta: set[str], value: set[str], check: set[str], realtime: dict[str, str]) -> Counter:
    bound, rt = value | check, set(realtime)
    want = Counter(("unbound", i) for i in meta - bound - rt)
    want += Counter(("value-bound", i) for i in rt & value)
    want += Counter(("check-bound", i) for i in (rt & check) - value)
    want += Counter(("not-in-meta", i) for i in rt - meta)
    want += Counter(("empty-reason", i) for i, r in realtime.items() if not r.strip())
    return want


_IDS = st.sets(st.sampled_from(_POOL))
_REALTIME = st.dictionaries(st.sampled_from(_POOL + _GONE), st.sampled_from(_REASONS))


# Feature: formula-center-generalization-and-coverage, Property 10: 绑定完备性判定
@settings(max_examples=5, deadline=None)
@given(meta=_IDS, value=_IDS, check=_IDS, realtime=_REALTIME)
# 固定例：五类问题各出现一次（d 未登记 / a 已有值绑定 / b 已有勾稽绑定 / gone1 失效 / c 理由只有空白）
@example(meta={"x7.a", "x7.b", "x7.c", "x7.d"}, value={"x7.a"}, check={"x7.b"},
         realtime={"x7.a": "r", "x7.b": "r", "x7.c": "  ", "x7.gone1": "r"})
def test_binding_completeness_matches_set_algebra(meta, value, check, realtime):
    """问题集合 = 集合运算算出的期望（逐条点名 id 与类别）；无问题 ⇔ 三组覆盖元数据且 Realtime 登记全部有效。"""
    problems = sk.binding_completeness_problems(_SUBJECT, [{"id": i} for i in sorted(meta)], realtime,
                                                bindings=_bindings(value, check))
    assert Counter(_classify(p) for p in problems) == _expected(meta, value, check, realtime)
    rt = set(realtime)
    ok = (meta <= value | check | rt and not rt & (value | check) and rt <= meta
          and all(r.strip() for r in realtime.values()))
    assert (problems == []) == ok


_ROLE = st.sampled_from(("value", "check", "both", "realtime"))


# Feature: formula-center-generalization-and-coverage, Property 10: 绑定完备性判定（恰好覆盖 ⇒ 空）
@settings(max_examples=5, deadline=None)
@given(roles=st.dictionaries(st.sampled_from(_POOL), _ROLE), reason=st.sampled_from(_REASONS[:2]))
@example(roles={"x7.a": "value", "x7.b": "check", "x7.c": "both", "x7.d": "realtime"}, reason="只在前端算")
def test_binding_completeness_empty_when_exactly_covered(roles, reason):
    value = {i for i, r in roles.items() if r in ("value", "both")}
    check = {i for i, r in roles.items() if r in ("check", "both")}
    realtime = {i: reason for i, r in roles.items() if r == "realtime"}
    assert sk.binding_completeness_problems(_SUBJECT, [{"id": i} for i in sorted(roles)], realtime,
                                            bindings=_bindings(value, check)) == []
