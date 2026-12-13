"""D1 同名种类消歧性质测试（spec d1-formula-center-value-and-binding-closure 任务 12.3，Property 9，R9.2）。

被测：``d1_formula_instance._disambiguate``。断言函数 :func:`_check` 以被测实现为参数，
同一判据既对生产函数断言通过，也对「只给第 2 行起编号」的变异实现断言打红。
"""
from __future__ import annotations

from collections import Counter
from typing import Callable, Iterable

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub.d1_formula_instance import NoteKind, _disambiguate

Impl = Callable[[Iterable[NoteKind]], tuple[NoteKind, ...]]

# 前提：名称字母表不含「（第」。若原名本身形如「信用证（第 1 行）」，与另一组同名「信用证」消歧后的
# 第 1 行撞名，性质②（两两不同）不成立；R9.2 未规定这种情况，属需求边界，本测试不覆盖。
NAMES = ["信用证", "财务公司承兑汇票", "银行承兑汇票", "商业承兑汇票", "国内信用证", "A", "B票"]


def _kinds(names: list[str]) -> list[NoteKind]:
    return [NoteKind(f"s{i}", name) for i, name in enumerate(names)]


def _check(impl: Impl, names: list[str]) -> None:
    kinds = _kinds(names)
    out = impl(kinds)
    # ① 长度、顺序、slug 不变
    assert [k.slug for k in out] == [k.slug for k in kinds]
    # ② 展开名称两两不同
    labels = [k.label for k in out]
    assert len(set(labels)) == len(labels), labels
    # ③④ 唯一名称原样；出现 M≥2 次的依次「（第 1 行）」…「（第 M 行）」
    totals = Counter(names)
    seen: Counter[str] = Counter()
    for name, k in zip(names, out):
        if totals[name] == 1:
            assert (k.label, k.dup_total) == (name, 1), k
            continue
        seen[name] += 1
        assert k.label == f"{name}（第 {seen[name]} 行）", k
        assert (k.dup_total, k.dup_name) == (totals[name], name), k


# Feature: d1-formula-center-value-and-binding-closure, Property 9: 同名种类消歧
@settings(max_examples=5)
@given(st.lists(st.sampled_from(NAMES), min_size=0, max_size=8))
@example(["信用证", "信用证"])
@example(["银行承兑汇票", "信用证", "A", "信用证", "信用证", "B票"])
def test_disambiguate_property(names: list[str]) -> None:
    """**Validates: Requirements 9.2**"""
    _check(_disambiguate, names)


def _mutant_numbers_from_second(kinds: Iterable[NoteKind]) -> tuple[NoteKind, ...]:
    """变异实现：同名的第 1 次出现保持原名，第 2 次起才编号。"""
    kinds = tuple(kinds)
    totals = Counter(k.label for k in kinds)
    seen: Counter[str] = Counter()
    out: list[NoteKind] = []
    for k in kinds:
        seen[k.label] += 1
        if totals[k.label] < 2 or seen[k.label] == 1:
            out.append(k)
        else:
            out.append(NoteKind(k.slug, f"{k.label}（第 {seen[k.label]} 行）", totals[k.label], k.label))
    return tuple(out)


@pytest.mark.parametrize("names", [["信用证", "信用证"], ["A", "信用证", "B票", "信用证", "信用证"]])
def test_mutant_numbering_from_second_row_fails(names: list[str]) -> None:
    _check(_disambiguate, names)
    with pytest.raises(AssertionError):
        _check(_mutant_numbers_from_second, names)
