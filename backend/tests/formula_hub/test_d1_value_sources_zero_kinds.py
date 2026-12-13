"""D1 审定表段：展开种类全 0 也写值来源（spec d1-formula-center-value-and-binding-closure 任务 6.1，R5.1 / R5.2）。

公式中心按 ``linkage_d1.read_categories`` 展开票据种类；该种类坏账全 0 时页面显示 0，值来源也要有 0 的记录，
否则公式中心分不清「是 0」与「没算」。
"""
from __future__ import annotations

import json
import uuid

from app.services.formula_hub import d1_value_sources as vs
from app.services.formula_hub import linkage_d1 as m

WP = uuid.UUID("00000000-0000-0000-0000-0000000006a1")
_FIELDS = ("prior-unadj", "prior-aud", "current-unadj", "current-aud")


def _resp(**items) -> dict:
    return {k: {"remark": json.dumps(v, ensure_ascii=False), "conclusion": None} for k, v in items.items()}


def _cat(row_id: str, label: str, prior: float = 0, inc: float = 0, dec: float = 0) -> dict:
    return {"rowId": row_id, "category": label, "priorUnadjusted": prior, "priorAje": 0, "priorRje": 0,
            "currentIncrease": inc, "currentDecrease": dec, "currentAje": 0, "currentRje": 0}


def _keys(section: str, slug: str) -> dict[str, str]:
    return {f: vs.adj_value_key(WP, section, slug, *f.split("-")) for f in _FIELDS}


def _values(responses: dict) -> dict[str, float]:
    return {r[0]: r[1] for r in vs.adjudication_records(WP, responses, [])}


def test_finance_bad_debt_all_zero_is_recorded_as_zero():
    """财务公司承兑有原值、没有坏账明细：坏账段四字段记 0（旧判定因「全 0 且审定表无此行」跳过）。"""
    responses = _resp(**{"D1-cat-rows": [_cat("fixed-bank", "银行承兑汇票", 100, 80, 30),
                                         _cat("fixed-finance", "财务公司承兑汇票", 50, 10, 0)]})
    assert "c-finance" in {c["slug"] for c in m.read_categories(responses)}
    assert not m.read_adj_rows(responses)  # 审定表没有持久行：只能靠展开种类写入
    values = _values(responses)
    bd = _keys("bd", "c-finance")
    assert {f: values.get(k) for f, k in bd.items()} == {f: 0 for f in _FIELDS}
    # 全 0 的调整格照旧不记（只写未审 / 审定）
    assert vs.adj_value_key(WP, "bd", "c-finance", "current", "aje") not in values
    gross = _keys("gross", "c-finance")
    assert [values[gross[f]] for f in _FIELDS] == [50, 50, 60, 60]


def test_dynamic_kind_all_zero_writes_both_sections():
    """动态种类整行全 0 仍会展开（read_categories 只过滤模板预置行）⇒ 原值段、坏账段都记 0。"""
    responses = _resp(**{"D1-cat-rows": [_cat("dynamic-lc", "信用证")]})
    assert "c-lc" in {c["slug"] for c in m.read_categories(responses)}
    values = _values(responses)
    for section in ("gross", "bd"):
        assert {f: values.get(k) for f, k in _keys(section, "c-lc").items()} == {f: 0 for f in _FIELDS}


def test_unexpanded_preset_row_is_not_written():
    """模板预置的财务公司承兑行没数 ⇒ 不展开（公式中心也没有这条）⇒ 不写，写入与展开同源。"""
    responses = _resp(**{"D1-cat-rows": [_cat("fixed-bank", "银行承兑汇票", 100, 80, 30),
                                         _cat("fixed-finance", "财务公司承兑汇票")]})
    assert "c-finance" not in {c["slug"] for c in m.read_categories(responses)}
    values = _values(responses)
    assert not any(":gross-c-finance:" in k or ":bd-c-finance:" in k for k in values)
