"""公式中心多科目值绑定视图性质测试（spec formula-center-generalization-and-coverage 任务 3.2，C4，R3.1 / R3.4）。

随机生成 2~3 个科目的绑定登记，临时替换 ``formula_subjects.SUBJECTS``，经生产路径
``subject_bindings`` → ``formula_subjects.resolve`` → ``_indexes`` 断言两个视图与跨科目撞键检查。

缓存处理：
- ``formula_subjects.resolve`` 带 ``lru_cache``：每个例子把登记对象挂到本模块一个**唯一**属性名
  （``_CURRENT_{序号}_{科目}``）上，登记路径不同 ⇒ 不会命中上一例的缓存；属性由 monkeypatch 撤销。
- ``formula_value_bindings._INDEX_CACHE``：每例用 monkeypatch 换成新的空字典，例子结束还原原字典，
  不污染其他测试（它本身也按登记对象身份失效，双保险）。
"""
from __future__ import annotations

import itertools
import sys

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub import formula_value_bindings as fvb
from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

_THIS = sys.modules[__name__]
_SEQ = itertools.count()

CODES = ("PA", "PB", "PC")
META_IDS = ("m1", "m2", "m3", "m4")
ITEMS = ("X-1", "X-2", "X-3")
FIELDS = ("a", "b")
ROWS = ("_aggregate", "{k}", "r-{k}", "*", "net-*")

_binding = st.builds(
    Binding,
    meta_id=st.sampled_from(META_IDS),
    item=st.sampled_from(ITEMS),
    row=st.sampled_from(ROWS),
    field=st.sampled_from(FIELDS),
    part=st.none() | st.integers(min_value=0, max_value=2),
    labels_source=st.booleans(),
)


def _unique_labels(bindings: list[Binding]) -> tuple[Binding, ...]:
    """前提：科目内 labels_source 条目的 (条目, 字段) 唯一 ⇒ 重复者降为 labels_source=False。"""
    seen: set[tuple[str, str]] = set()
    out = []
    for b in bindings:
        key = (b.item, b.field)
        if b.labels_source and key in seen:
            b = Binding(b.meta_id, b.item, b.row, b.field, b.part, b.label, False, b.unit)
        elif b.labels_source:
            seen.add(key)
        out.append(b)
    return tuple(out)


_subjects = st.lists(st.sampled_from(CODES), min_size=2, max_size=3, unique=True).flatmap(
    lambda codes: st.tuples(*(
        st.tuples(st.just(c), st.lists(_binding, min_size=1, max_size=6).map(_unique_labels))
        for c in codes
    ))
)

#: 保证至少一例有 ≥2 个交集项（其中一个三科目共有），防止随机例子都不撞键时撞键断言空转
_OVERLAP_EXAMPLE = (
    ("PA", (Binding("m1", "X-1", "_aggregate", "a"), Binding("m2", "X-2", "*", "b"))),
    ("PB", (Binding("m3", "X-1", "{k}", "a", part=1), Binding("m4", "X-2", "net-*", "b", labels_source=False))),
    ("PC", (Binding("m1", "X-1", "r-{k}", "a"), Binding("m2", "X-3", "*", "a"))),
)


def _expected_collisions(subjects: dict[str, tuple[Binding, ...]]) -> list[tuple[str, str, tuple[str, ...]]]:
    """按定义独立计算：两两科目 (条目, 字段) 集合的交集全集，每项附全部拥有它的科目。"""
    keysets = {code: {(b.item, b.field) for b in bs} for code, bs in subjects.items()}
    shared: set[tuple[str, str]] = set()
    for a, b in itertools.combinations(keysets, 2):
        shared |= keysets[a] & keysets[b]
    return sorted(
        (item, fld, tuple(sorted(c for c, ks in keysets.items() if (item, fld) in ks)))
        for item, fld in shared
    )


# Feature: formula-center-generalization-and-coverage, Property 5: 多科目值绑定视图
@settings(max_examples=5, deadline=None)
@given(_subjects)
@example(_OVERLAP_EXAMPLE)
def test_multi_subject_binding_views(subjects_spec):
    """**Validates: Requirements 3.1, 3.4**"""
    subjects = dict(subjects_spec)
    n = next(_SEQ)
    with pytest.MonkeyPatch.context() as mp:
        registry = {}
        for code, bindings in subjects.items():
            attr = f"_CURRENT_{n}_{code}"
            mp.setattr(_THIS, attr, SubjectBindings(bindings), raising=False)
            registry[code] = fs.SubjectSpec(code=code, sheet_resolver="", shared_sheets="",
                                            bindings=f"{__name__}:{attr}")
        mp.setattr(fs, "SUBJECTS", registry)
        mp.setattr(fvb, "_INDEX_CACHE", {})

        for code, bindings in subjects.items():
            labelled = {(b.item, b.field) for b in bindings if b.labels_source}
            for b in bindings:
                # 视图二：元数据 id → 绑定（含该绑定，且保持登记顺序）
                assert b in fvb.bindings_for(code, b.meta_id)
                if b.labels_source:
                    # 视图一：(条目, 字段) → (元数据 id, 段号)
                    assert fvb.label_ref(code, b.item, b.field) == (b.meta_id, b.part)
            for meta_id in META_IDS:
                assert fvb.bindings_for(code, meta_id) == tuple(b for b in bindings if b.meta_id == meta_id)
            # 科目之间互不串：别的科目登记的标签键在本科目查不到
            for other, other_bindings in subjects.items():
                for b in other_bindings:
                    if other != code and (b.item, b.field) not in labelled:
                        assert fvb.label_ref(code, b.item, b.field) is None

        assert fvb.cross_subject_collisions(subjects) == _expected_collisions(subjects)
