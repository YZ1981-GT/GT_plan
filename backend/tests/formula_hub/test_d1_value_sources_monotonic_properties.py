"""D1 审定表段值来源：新判定的写入集合只增（spec d1-formula-center-value-and-binding-closure 任务 6.3，Property 5）。

旧判定 = 「全零且审定表无该行则跳过」；新判定（任务 6.1）多了「且不是展开种类」。新判定只会少跳过，
所以对任意 D1 checklist 数据：旧判定写的键新判定都写，且同一键的记录完全相同。

旧判定的取得方式：读生产 ``adjudication_records`` 的源码，在内存里删掉 ``and slug not in expanded``
后在生产模块 globals 的副本里重新执行成参考函数（不复制整段实现，生产改动自动同步到参考实现）。
锚点找不到或不唯一时直接失败，防止参考实现悄悄变成生产函数本身、性质空转。
"""
from __future__ import annotations

import inspect
import json
import re
import textwrap
import uuid
from typing import Any, Callable

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_value_sources as vs
from app.services.formula_hub import linkage_d1 as m

WP = uuid.UUID("00000000-0000-0000-0000-0000000006a3")

#: 新判定比旧判定多出来的那一截（任务 6.1）
_EXPANDED_CLAUSE = re.compile(r"\s+and slug not in expanded(?=\))")


def build_variant(transform: Callable[[str], str]) -> Callable[..., list]:
    """把生产 ``adjudication_records`` 源码经 ``transform`` 改写后，在生产模块 globals 副本里执行。"""
    src = textwrap.dedent(inspect.getsource(vs.adjudication_records))
    ns: dict[str, Any] = dict(vars(vs))  # 副本：不覆盖生产模块里的函数
    exec(compile(transform(src), f"<variant of {vs.__name__}.adjudication_records>", "exec"), ns)
    fn = ns["adjudication_records"]
    assert fn is not vs.adjudication_records
    return fn


def _drop_expanded_clause(src: str) -> str:
    new_src, count = _EXPANDED_CLAUSE.subn("", src)
    assert count == 1, f"生产 adjudication_records 里找不到唯一的展开种类跳过条件（命中 {count} 处），参考实现无法构造"
    return new_src


#: 旧判定：「全零且审定表无该行则跳过」
reference_old = build_variant(_drop_expanded_clause)


def check_monotonic(old_fn, new_fn, responses: dict) -> None:
    old = {r[0]: r for r in old_fn(WP, responses, [])}
    new = {r[0]: r for r in new_fn(WP, responses, [])}
    missing = sorted(set(old) - set(new))
    assert not missing, f"新判定少写了旧判定写过的键：{missing[:5]}"
    for k, rec in old.items():
        assert new[k] == rec, f"同一键记录不同：{k}\n旧={rec}\n新={new[k]}"


# ── 数据生成 ────────────────────────────────────────────────────────────────────

_CAT_ROWS = {  # rowId → 种类名
    "fixed-bank": "银行承兑汇票", "fixed-commercial": "商业承兑汇票", "fixed-finance": "财务公司承兑汇票",
    "dynamic-lc": "信用证", "dynamic-x1": "国内保理票据",
}
_SLUGS = ("bank", "commercial", "c-finance", "c-lc", "c-x1", "c-ghost")  # c-ghost：审定表有行、D1-2 没有
_NOTE_TYPES = ("银行承兑汇票", "商业承兑汇票", "财务公司承兑汇票", "信用证", "", "不存在的种类")
_BD_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "currentProvision", "currentRecovery",
              "currentReversal", "currentWriteOff", "currentOther", "currentAje", "currentRje")

# 一半概率是 0：全零行才是两种判定分叉的地方
amount = st.one_of(st.just(0), st.just(0), st.integers(-10**8, 10**8).map(lambda x: x / 100))


def _amounts(fields) -> st.SearchStrategy[dict]:
    return st.fixed_dictionaries({f: amount for f in fields})


cat_row = st.sampled_from(sorted(_CAT_ROWS)).flatmap(
    lambda rid: _amounts(m._CAT_INPUT_FIELDS).map(lambda a: {"rowId": rid, "category": _CAT_ROWS[rid], **a}))
adj_row = st.tuples(st.sampled_from(m.EDITABLE_SECTIONS), st.sampled_from(_SLUGS)).flatmap(
    lambda t: _amounts([c for _, c in m.VALUE_FIELD_MAP]).map(
        lambda a: {"rowId": f"{t[0]}-{t[1]}", "label": t[1], "source": "manual", **a}))
bd_row = st.tuples(st.sampled_from(_NOTE_TYPES), st.integers(0, 99)).flatmap(
    lambda t: _amounts(_BD_FIELDS).map(
        lambda a: {"rowId": f"bd-{t[1]}", "label": f"明细{t[1]}", "noteType": t[0], **a}))


@st.composite
def d1_checklist(draw) -> dict:
    items: dict[str, list] = {m.CAT_ROWS_KEY: draw(st.lists(cat_row, max_size=5))}
    for key, row in ((m.ADJ_ROWS_KEY, adj_row), (m.BD_INDIVIDUAL_KEY, bd_row), (m.BD_PORTFOLIO_KEY, bd_row)):
        if draw(st.booleans()):
            items[key] = draw(st.lists(row, max_size=4))
    return {k: {"remark": json.dumps(v, ensure_ascii=False), "conclusion": None} for k, v in items.items()}


# ── 性质与防空转 ────────────────────────────────────────────────────────────────

# Feature: d1-formula-center-value-and-binding-closure, Property 5: 写入集合只增
@settings(max_examples=5, deadline=None)
@given(responses=d1_checklist())
def test_new_judgement_only_adds_keys(responses):
    """**Validates: Requirements 5.2**"""
    check_monotonic(reference_old, vs.adjudication_records, responses)


def test_reference_really_is_the_old_judgement():
    """参考实现确实是旧判定：财务公司承兑坏账全 0、审定表无该行 ⇒ 旧判定不写、新判定写 0。"""
    responses = {m.CAT_ROWS_KEY: {"remark": json.dumps([
        {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 100, "currentIncrease": 80},
        {"rowId": "fixed-finance", "category": "财务公司承兑汇票", "priorUnadjusted": 50},
    ], ensure_ascii=False), "conclusion": None}}
    key = vs.adj_value_key(WP, "bd", "c-finance", "current", "aud")
    assert key not in {r[0] for r in reference_old(WP, responses, [])}
    assert key in {r[0] for r in vs.adjudication_records(WP, responses, [])}
    check_monotonic(reference_old, vs.adjudication_records, responses)
