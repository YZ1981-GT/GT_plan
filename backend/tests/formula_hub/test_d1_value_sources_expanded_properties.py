"""Property 4：展开种类都有值来源记录（spec d1-formula-center-value-and-binding-closure 任务 6.2）。

公式中心按票据种类展开的条目（实例键非「未识别种类」）给出的候选值来源键，必须都能在
``d1_value_sources.adjudication_records`` 的记录键里找到；否则该条计算值显示空、分不清「是 0」与「没算」。

**Validates: Requirements 5.1, 5.3**

变异用例保留在本文件末尾：进程内把跳过条件里的 ``and slug not in expanded`` 删掉（恢复 6.1 之前的旧判定），
性质测试必须打红。不碰磁盘源码（开发服务器热重载读磁盘）。
"""
from __future__ import annotations

import inspect
import json
import re
import uuid

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import d1_value_sources as vs
from app.services.formula_hub import linkage_d1 as m
from app.services.formula_hub.d1_formula_values import UNCLASSIFIED_KEY

WP = uuid.UUID("00000000-0000-0000-0000-0000000006a2")
META = fi.load_meta()
ALL_SHEETS = frozenset(s for e in META for s in (e.get("sheets") or ()))


# ── 构造 checklist ──────────────────────────────────────────────────────────────


def _resp(**items) -> dict:
    return {k: {"remark": json.dumps(v, ensure_ascii=False), "conclusion": None} for k, v in items.items()}


def _cat(row_id: str, label: str, prior: float = 0, inc: float = 0, dec: float = 0) -> dict:
    return {"rowId": row_id, "category": label, "priorUnadjusted": prior, "priorAje": 0, "priorRje": 0,
            "currentIncrease": inc, "currentDecrease": dec, "currentAje": 0, "currentRje": 0}


_ROW_IDS = ["fixed-bank", "fixed-commercial", "fixed-finance", "dynamic-lc", "dynamic-x1", "dynamic-ab_c",
            "dynamic-信用", ""]
_LABELS = ["银行承兑汇票", "商业承兑汇票", "财务公司承兑汇票", "信用证", "其他票据", ""]
# 一半概率取 0：全零行、全零种类要常见
_amount = st.one_of(st.just(0), st.integers(-5000, 5000))
_cat_row = st.fixed_dictionaries({
    "rowId": st.sampled_from(_ROW_IDS), "category": st.sampled_from(_LABELS),
    **{f: _amount for f in ("priorUnadjusted", "priorAje", "priorRje", "currentIncrease", "currentDecrease",
                            "currentAje", "currentRje")},
})
_bd_fields = ("priorUnadjusted", "priorAje", "priorRje", "currentProvision", "currentRecovery", "currentReversal",
              "currentWriteOff", "currentOther", "currentAje", "currentRje")


@st.composite
def _bd_rows(draw, prefix: str):
    n = draw(st.integers(0, 3))
    rows = []
    for i in range(n):
        row = {"rowId": f"{prefix}-{i}", "label": draw(st.sampled_from(_LABELS + ["组合一", "单项甲"]))}
        note = draw(st.one_of(st.none(), st.sampled_from(_LABELS), st.text(alphabet="甲乙票据xyz", max_size=4)))
        if note is not None:
            row["noteType"] = note
        row.update({f: draw(_amount) for f in _bd_fields})
        rows.append(row)
    return rows


_ADJ_ROW_IDS = ["gross-bank", "bd-bank", "gross-commercial", "bd-commercial", "gross-c-finance", "bd-c-finance",
                "gross-c-lc", "bd-c-lc", "bd-c-x1"]
_adj_row = st.fixed_dictionaries({
    "rowId": st.sampled_from(_ADJ_ROW_IDS), "label": st.sampled_from(_LABELS), "source": st.just("manual"),
    **{f: _amount for f in ("priorUnadjusted", "priorAje", "priorRje", "currentUnadjusted", "currentAje",
                            "currentRje")},
})


@st.composite
def d1_responses(draw) -> dict:
    items: dict = {"D1-cat-rows": draw(st.lists(_cat_row, max_size=5))}
    if draw(st.booleans()):
        items[vs.BD_INDIVIDUAL_KEY] = draw(_bd_rows("ind"))
    if draw(st.booleans()):
        items[vs.BD_PORTFOLIO_KEY] = draw(_bd_rows("pf"))
    if draw(st.booleans()):
        items[m.ADJ_ROWS_KEY] = draw(st.lists(_adj_row, max_size=3))
    return _resp(**items)


# ── 判定 ────────────────────────────────────────────────────────────────────────


def _expanded_candidates(responses: dict) -> set[str]:
    """实例服务对非「未识别种类」实例键产出的候选值来源键。

    口径同 :func:`fi.candidate_value_keys`（同一 ``_plan``），只多保留实例键用于过滤；下方断言二者是子集关系。
    """
    snap = fi.InstanceSnapshot(wp_id=str(WP), sheets=ALL_SHEETS, **fi.note_type_facts(responses))
    plan = fi._plan(META, snap, lambda t: [t])
    out = {key for _s, entry, key, _m in plan
           if key and entry.get("instance_key") not in (None, UNCLASSIFIED_KEY)}
    assert out <= fi.candidate_value_keys(META, snap)
    return out


def _missing(responses: dict, records_fn=None) -> set[str]:
    records_fn = records_fn or vs.adjudication_records
    candidates = _expanded_candidates(responses)
    assert candidates, "固定两类票据恒展开，候选键不应为空（防空集假绿）"
    return candidates - {r[0] for r in records_fn(WP, responses, [])}


_FINANCE_NO_BAD_DEBT = _resp(**{"D1-cat-rows": [_cat("fixed-bank", "银行承兑汇票", 100, 80, 30),
                                                _cat("fixed-finance", "财务公司承兑汇票", 50, 10, 0)]})
_DYNAMIC_ALL_ZERO = _resp(**{"D1-cat-rows": [_cat("dynamic-lc", "信用证")]})


# Feature: d1-formula-center-value-and-binding-closure, Property 4: 展开种类都有值来源记录
@settings(max_examples=5, deadline=None)
@given(responses=d1_responses())
@example(responses=_FINANCE_NO_BAD_DEBT)  # 财务公司承兑：有原值、无坏账明细
@example(responses=_DYNAMIC_ALL_ZERO)     # 动态种类整行全零
def test_expanded_kinds_all_have_value_source_records(responses):
    missing = _missing(responses)
    assert not missing, f"展开种类缺值来源记录: {sorted(missing)}"


# ── 变异：恢复旧跳过条件 ────────────────────────────────────────────────────────


def _old_adjudication_records():
    """进程内把 ``and slug not in expanded`` 删掉后重建函数（旧判定：全零且审定表无该行即跳过）。"""
    src = inspect.getsource(vs.adjudication_records)
    mutated, n = re.subn(r"\s*and slug not in expanded", "", src)
    assert n == 1, "变异锚点 `and slug not in expanded` 找不到（或不唯一），判定已改，需同步本用例"
    ns = dict(vs.__dict__)
    exec(compile(mutated, vs.__file__, "exec"), ns)  # noqa: S102 — 测试内变异，源码来自本仓
    return ns["adjudication_records"]


def test_mutation_old_skip_condition_is_caught(monkeypatch):
    old = _old_adjudication_records()
    # 两个固定例在旧判定下都缺记录
    assert {k for k in _missing(_FINANCE_NO_BAD_DEBT, old) if ":bd-c-finance:" in k}
    assert {k for k in _missing(_DYNAMIC_ALL_ZERO, old) if "-c-lc:" in k}
    # 性质测试本身在旧判定下打红
    monkeypatch.setattr(vs, "adjudication_records", old)
    with pytest.raises(AssertionError, match="展开种类缺值来源记录"):
        test_expanded_kinds_all_have_value_source_records()
