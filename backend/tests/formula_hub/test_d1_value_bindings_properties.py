"""D1 值绑定两视图互逆（spec d1-formula-center-value-and-binding-closure 任务 4.3，Property 2）。

``label_ref``（``(条目, 字段)`` → ``(元数据 id, 段号)``）与 ``bindings_for``（元数据 id → 绑定）都从同一张绑定表派生。
性质测试对随机绑定表传 ``bindings=`` 现建索引，示例用例对模块级 ``BINDINGS`` 走缺省路径。
"""
from __future__ import annotations

import dataclasses

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub.d1_value_bindings import Binding

_META_IDS = ("m-a", "m-b", "m-c")
_ITEMS = ("i-a", "i-b", "i-c")
_FIELDS = ("f-a", "f-b", "f-c")
_ROWS = (vb.AGGREGATE_ROW, "gross-{k}", vb.EACH_ROW)

_binding = st.builds(
    Binding,
    meta_id=st.sampled_from(_META_IDS),
    item=st.sampled_from(_ITEMS),
    row=st.sampled_from(_ROWS),
    field=st.sampled_from(_FIELDS),
    part=st.none() | st.integers(min_value=0, max_value=2),
    labels_source=st.booleans(),
)


def _unique_label_sources(bindings: list[Binding]) -> tuple[Binding, ...]:
    """构造前提：``labels_source`` 条目的 ``(item, field)`` 唯一（重复者改成 labels_source=False，仍留在表里）。"""
    seen: set[tuple[str, str]] = set()
    out = []
    for b in bindings:
        if b.labels_source:
            if (b.item, b.field) in seen:
                b = dataclasses.replace(b, labels_source=False)
            else:
                seen.add((b.item, b.field))
        out.append(b)
    return tuple(out)


_tables = st.lists(_binding, max_size=12).map(_unique_label_sources)


def assert_views_inverse(table: tuple[Binding, ...], *, use_default: bool = False) -> None:
    kw = {} if use_default else {"bindings": table}
    label_pairs = {(b.item, b.field) for b in table if b.labels_source}
    for b in table:
        if b.labels_source:
            assert vb.label_ref(b.item, b.field, **kw) == (b.meta_id, b.part)
        assert b in vb.bindings_for(b.meta_id, **kw)
    items = {b.item for b in table} | set(_ITEMS)
    fields = {b.field for b in table} | set(_FIELDS)
    for pair in ((i, f) for i in items for f in fields if (i, f) not in label_pairs):
        assert vb.label_ref(*pair, **kw) is None


# Feature: d1-formula-center-value-and-binding-closure, Property 2: 值绑定两视图互逆
@settings(max_examples=5)
@given(table=_tables)
def test_property_views_inverse_on_any_table(table):
    """**Validates: Requirements 3.1**"""
    assert_views_inverse(table)


def test_views_inverse_on_real_bindings():
    """真实登记表：缺省路径与显式传表结果相同，三条性质都成立。"""
    assert_views_inverse(vb.BINDINGS, use_default=True)
    assert_views_inverse(vb.BINDINGS)
    assert vb.label_ref("D1-entry-rows", "creditTotal") == ("d1-5.debit-credit-total", 1)
    # labels_source=False 的审定表段不参与反查
    assert vb.label_ref(vb.ADJ_ROWS_KEY, "current-unadj") is None
