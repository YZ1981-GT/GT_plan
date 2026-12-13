"""D1 公式中心勾稽状态映射性质测试（spec d1-formula-center-value-and-binding-closure 任务 8.4，Property 7）。

``attach_check`` 对勾稽绑定登记的元数据 id 输出 ``check_status = {ok, diff, at}``：``ok`` / ``diff`` 取映射中对应
勾稽标识的结果，映射缺该标识 ⇒ ``ok`` / ``diff`` 为 None，``at`` 等于运行完成时间；不在绑定里的 id 不输出；
``checks`` 为 None（运行记录读取失败）不输出。条目其他字段一律不被修改。

**Validates: Requirements 6.3, 6.4**
"""
from __future__ import annotations

import copy

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.formula_hub.d1_formula_values import attach_check
from app.services.formula_hub.d1_value_bindings import CHECK_BINDINGS

_ID_CHARS = "abc"
_NON_BOUND_PREFIX = "unbound-"

_amount = st.one_of(
    st.integers(min_value=-10**9, max_value=10**9),
    st.floats(min_value=-1e9, max_value=1e9, allow_nan=False, allow_infinity=False),
)
_at = st.one_of(st.none(), st.datetimes().map(lambda d: d.isoformat()))
_entry = st.dictionaries(
    st.sampled_from(["id", "row_name", "formula", "category", "current_value", "value_key"]),
    st.one_of(st.none(), st.text(max_size=8), _amount),
    max_size=6,
)


def _result(check_id: str):
    return st.fixed_dictionaries({
        "check_id": st.just(check_id),
        "ok": st.booleans(),
        "diff": _amount,
        "message": st.text(max_size=12),
    })


@st.composite
def _case(draw):
    """(绑定表或 None=真实 CHECK_BINDINGS, 实际生效绑定, checks 映射, 待测元数据 id 列表)。

    每个样例对绑定里的全部 id 与若干非绑定 id 逐个调用，样例数只有 5 也能覆盖「命中 / 缺标识 / 非绑定」。
    """
    if draw(st.booleans()):
        passed = None
        bindings = dict(CHECK_BINDINGS)
    else:
        bindings = draw(st.dictionaries(
            st.text(alphabet=_ID_CHARS, min_size=1, max_size=3),
            st.text(alphabet=_ID_CHARS, min_size=1, max_size=2),
            min_size=1, max_size=4,
        ))
        passed = bindings
    universe = sorted(set(bindings.values()) | {"x-extra", "y-extra"})
    chosen = draw(st.lists(st.sampled_from(universe), unique=True, max_size=len(universe)))  # 可为空
    checks = {cid: draw(_result(cid)) for cid in chosen}
    non_bound = draw(st.lists(st.text(alphabet=_ID_CHARS, max_size=3), min_size=1, max_size=3))
    meta_ids = sorted(bindings) + [_NON_BOUND_PREFIX + s for s in non_bound]
    return passed, bindings, checks, meta_ids


def _assert_mapping(entry, meta_id, bindings, checks, at, passed):
    before = copy.deepcopy(entry)
    out = attach_check(entry, meta_id, checks, at, check_bindings=passed)
    assert out is entry
    rest = {k: v for k, v in out.items() if k != "check_status"}
    assert rest == before  # 条目其他字段不被修改

    if meta_id not in bindings:
        assert "check_status" not in out  # 不在绑定里：不输出
        return
    hit = checks.get(bindings[meta_id])
    status = out["check_status"]
    assert set(status) == {"ok", "diff", "at"}
    assert status["at"] == at
    if hit is None:
        assert status["ok"] is None and status["diff"] is None
    else:
        assert status["ok"] is hit["ok"]
        assert status["diff"] == hit["diff"]


# Feature: d1-formula-center-value-and-binding-closure, Property 7: 勾稽状态映射
@settings(max_examples=5)
@given(case=_case(), at=_at, entry=_entry)
def test_attach_check_maps_check_results(case, at, entry):
    passed, bindings, checks, meta_ids = case
    for mapping in (checks, {}):  # 抽到的映射 + 空映射（无运行 / 旧记录无 checks）
        for meta_id in meta_ids:
            _assert_mapping(copy.deepcopy(entry), meta_id, bindings, mapping, at, passed)


# Feature: d1-formula-center-value-and-binding-closure, Property 7: 勾稽状态映射（checks=None 不输出）
@settings(max_examples=5)
@given(case=_case(), at=_at, entry=_entry)
def test_attach_check_none_checks_adds_nothing(case, at, entry):
    passed, _bindings, _checks, meta_ids = case
    for meta_id in meta_ids:
        target = copy.deepcopy(entry)
        out = attach_check(target, meta_id, None, at, check_bindings=passed)
        assert out is target
        assert out == entry
