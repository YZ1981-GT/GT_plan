"""D1 披露告警文字由结构化勾稽派生且与改动前一致（spec d1-formula-center-value-and-binding-closure 任务 8.3，Property 6）。

任务 8.1 把 ``disclosure_warnings`` 改为 ``disclosure_checks`` 中 ``ok == False`` 条目的 ``message``。本文件对任意
D1-4 单项 / 组合行（本期核销、期初调整、各金额、票据种类有 / 无）、D1-16 核销区、D1-2 票据种类与审定表人工覆盖
（使审定表坏账与 D1-4 一致或不一致，含两侧缺一）断言：

① ``disclosure_warnings == [c.message for c in disclosure_checks if not c.ok]``；
② ``disclosure_warnings ==`` 改动前实现（参考副本 ``_d1_disclosure_warnings_ref``，来源提交 8b13ac341）的输出。

变异（任务 8.3 要求）：:func:`test_mutation_warnings_not_derived_turns_property_red` 在进程内把
``disclosure_warnings`` 换成「不经 checks、直接返回参考副本输出且改一个字」的版本，同一性质必须打红。

**Validates: Requirements 6.2**
"""
from __future__ import annotations

import json

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_disclosure_extract as dx
from tests.formula_hub import _d1_disclosure_warnings_ref as ref
from tests.formula_hub.test_d1_disclosure_extract import SOURCES, _r, _without_note_type

# ── 固定例 ──────────────────────────────────────────────────────────────────

#: 核销不一致：D1-4 本期核销 1.5，D1-16 核销区 30,000（其余同 SOURCES，审定表坏账一致）
WRITEOFF_MISMATCH = {**SOURCES, dx.WRITEOFF_KEY: _r([{"id": "wo1", "unitName": "乙公司", "writeoffAmount": 30000}])}
#: 审定表坏账不一致：D1-4 组合行没有票据种类、D1-2 有两类有余额 ⇒ 归不到种类
PROVISION_MISMATCH = _without_note_type()
#: 三条告警同时出现：坏账不一致 + 期初调整 2 不滚入期末 + 核销不一致
ALL_THREE = {**_without_note_type(), dx.WRITEOFF_KEY: WRITEOFF_MISMATCH[dx.WRITEOFF_KEY]}
EMPTY: dict = {}
EXAMPLES = (WRITEOFF_MISMATCH, PROVISION_MISMATCH, ALL_THREE, EMPTY)

# ── 生成器 ──────────────────────────────────────────────────────────────────

_amount = st.one_of(st.just(0), st.integers(min_value=-5_000_000, max_value=5_000_000).map(lambda c: c / 100))
_note_type = st.sampled_from([None, "银行承兑汇票", "商业承兑汇票", "财务公司承兑汇票", "信用证"])
_BD_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "currentProvision", "currentRecovery", "currentReversal",
              "currentWriteOff", "currentOther", "currentAje", "currentRje")
_CATEGORIES = (("fixed-bank", "银行承兑汇票"), ("fixed-commercial", "商业承兑汇票"), ("dynamic-fin", "财务公司承兑汇票"))


def _optional_rows(rows):
    """None = 该键不存在（两侧缺一）；否则行列表（可空）。"""
    return st.one_of(st.none(), rows)


@st.composite
def _bd_rows(draw, prefix: str):
    rows = []
    for i in range(draw(st.integers(min_value=0, max_value=2))):
        row = {"rowId": f"{prefix}-{i}", "label": draw(st.sampled_from(["按单项计提", "按组合计提", "银行承兑组合", ""])),
               **{f: draw(_amount) for f in _BD_FIELDS}}
        if (nt := draw(_note_type)) is not None:
            row["noteType"] = nt
        rows.append(row)
    return rows


@st.composite
def _cat_rows(draw):
    picked = draw(st.lists(st.sampled_from(_CATEGORIES), unique=True, max_size=3))
    return [{"rowId": rid, "category": label, "priorUnadjusted": draw(_amount), "currentIncrease": draw(_amount),
             "currentDecrease": draw(_amount)} for rid, label in picked]


@st.composite
def _adj_rows(draw):
    """审定表人工覆盖：坏账区 / 原值区行带存储值，有 / 无派生快照 ⇒ 显示存储值或派生值。"""
    out = []
    for rid in draw(st.lists(st.sampled_from(["bd-bank", "bd-commercial", "bd-c-fin", "gross-bank"]),
                             unique=True, max_size=3)):
        row = {"rowId": rid, "label": rid, "source": "manual"}
        for field in draw(st.lists(st.sampled_from(["prior-unadj", "current-unadj", "current-aje"]),
                                   unique=True, min_size=1, max_size=3)):
            row[field] = draw(_amount)
        if draw(st.booleans()):
            row["derivedSnapshot"] = {f: draw(_amount) for f in ("prior-unadj", "current-unadj") if draw(st.booleans())}
        out.append(row)
    return out


@st.composite
def _checklist(draw) -> dict:
    individual = draw(_optional_rows(_bd_rows("ind")))
    portfolio = draw(_optional_rows(_bd_rows("pf")))
    d14_rows = (individual or []) + (portfolio or [])
    mode = draw(st.sampled_from(["absent", "free", "mirror"]))  # D1-16：缺 / 任意 / 与 D1-4 本期核销一致
    if mode == "free":
        writeoff = draw(st.lists(st.fixed_dictionaries({"id": st.just("wo"), "unitName": st.just("乙公司"),
                                                        "writeoffAmount": _amount}), max_size=2))
    elif mode == "mirror":
        total = sum(dx.m._n(r.get("currentWriteOff")) for r in d14_rows)
        writeoff = [{"id": "wo", "unitName": "乙公司", "writeoffAmount": total}]
    else:
        writeoff = None
    out: dict = {}
    for key, value in ((dx.BD_INDIVIDUAL_KEY, individual), (dx.BD_PORTFOLIO_KEY, portfolio),
                       (dx.WRITEOFF_KEY, writeoff), (dx.m.CAT_ROWS_KEY, draw(_optional_rows(_cat_rows()))),
                       (dx.m.ADJ_ROWS_KEY, draw(_optional_rows(_adj_rows())))):
        if value is not None:
            out[key] = _r(value)
    return out


# ── 性质 ────────────────────────────────────────────────────────────────────


def _assert_property(responses: dict) -> None:
    warnings = dx.disclosure_warnings(responses)
    assert warnings == [c["message"] for c in dx.disclosure_checks(responses) if not c["ok"]]  # ① 由结构化结果派生
    assert warnings == ref.disclosure_warnings(responses)  # ② 与改动前实现逐字一致


# Feature: d1-formula-center-value-and-binding-closure, Property 6: 告警文字由结构化结果派生且不变
@settings(max_examples=5, deadline=None)
@example(responses=WRITEOFF_MISMATCH)
@example(responses=PROVISION_MISMATCH)
@example(responses=ALL_THREE)
@example(responses=EMPTY)
@given(responses=_checklist())
def test_disclosure_warnings_derived_from_checks_and_unchanged(responses):
    _assert_property(responses)


def test_fixed_examples_cover_intended_warnings():
    """固定例确实覆盖目标情形（否则变异用例可能空转）：按勾稽标识核对哪几项对不上。"""
    def failed(responses):
        return [c["check_id"] for c in dx.disclosure_checks(responses) if not c["ok"]]

    assert failed(WRITEOFF_MISMATCH) == [dx.CHECK_PRIOR_ADJUSTMENT, dx.CHECK_WRITEOFF]
    assert failed(PROVISION_MISMATCH) == [dx.CHECK_PROVISION_GAP, dx.CHECK_PRIOR_ADJUSTMENT]
    assert failed(ALL_THREE) == [dx.CHECK_PROVISION_GAP, dx.CHECK_PRIOR_ADJUSTMENT, dx.CHECK_WRITEOFF]
    assert dx.disclosure_checks(EMPTY) == [] and dx.disclosure_warnings(EMPTY) == []


def test_mutation_warnings_not_derived_turns_property_red(monkeypatch):
    """变异：warnings 不再由 checks 派生（直接用参考副本）并改一个字 ⇒ 同一性质（含固定例）打红。"""
    assert dx.disclosure_warnings.__module__ == dx.__name__  # 现行路径是生产函数

    def mutated(responses):
        out = ref.disclosure_warnings(responses)
        return [out[0][:-1] + "。", *out[1:]] if out else out

    monkeypatch.setattr(dx, "disclosure_warnings", mutated)
    prop = given(responses=_checklist())(_assert_property)
    for ex in EXAMPLES:
        prop = example(responses=ex)(prop)
    prop = settings(max_examples=5, deadline=None, database=None)(prop)
    with pytest.raises(AssertionError):
        prop()


def test_reference_copy_is_not_production():
    """参考副本是独立的函数体（不是对生产函数的转调），否则 ② 恒真。"""
    assert ref.disclosure_warnings is not dx.disclosure_warnings
    assert "disclosure_checks" not in json.dumps(ref.disclosure_warnings.__code__.co_names)
