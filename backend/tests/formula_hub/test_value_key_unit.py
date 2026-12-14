"""值来源键 → 显示单位反查（数据来源面板按笔数 / 比率 / 是否显示，不再把笔数显示成 3.00）。

``formula_value_bindings.unit_for_value_key``：条目前缀找科目 → ``(条目, 字段)`` + row 形状找绑定 → ``unit``。
"""
from __future__ import annotations

import pytest

from app.services.formula_hub import formula_value_bindings as fvb
from app.services.formula_hub.formula_value_bindings import (
    AGGREGATE_ROW,
    Binding,
    SubjectBindings,
    row_pattern_matches,
    split_wp_value_key,
    unit_for_value_key,
)

WP = "449c1fc8-2e64-4d36-956a-ff703fd9ca3d"


def _key(item: str, row: str, field: str) -> str:
    return f"wp:{WP}:{item}:{row}:{field}"


# ── 真实登记（D1 / D2） ──

def test_d1_13_checked_count_is_count_and_amount_is_money():
    assert unit_for_value_key(_key("D1-sampling-vouching-rows", AGGREGATE_ROW, "checkedCount")) == "count"
    assert unit_for_value_key(_key("D1-sampling-vouching-rows", AGGREGATE_ROW, "checkedAmountTotal")) is None


def test_d1_12_pledge_ratio_is_ratio_and_warning_is_bool():
    assert unit_for_value_key(_key("D1-pledge-rows", AGGREGATE_ROW, "pledgeRatio")) == "ratio"
    assert unit_for_value_key(_key("D1-pledge-rows", AGGREGATE_ROW, "isPledgeWarning")) == "bool"


def test_d2_7_counts():
    assert unit_for_value_key(_key("D2-vc-current-rows", AGGREGATE_ROW, "checkedCount")) == "count"
    assert unit_for_value_key(_key("D2-vc-current-rows", AGGREGATE_ROW, "abnormalRate")) is None


def test_each_row_binding_matches_any_row():
    """D1 附注分类表派生列逐行登记（``*``）：比例列 ratio，账面价值列金额。"""
    assert unit_for_value_key(_key("D1-note-class-end-rows", "bank", "ratio")) == "ratio"
    assert unit_for_value_key(_key("D1-note-class-end-rows", "bank", "bookValue")) is None


@pytest.mark.parametrize("key", [
    _key("D1-sampling-vouching-rows", AGGREGATE_ROW, "noSuchField"),  # 字段未登记
    _key("D9-unknown-rows", AGGREGATE_ROW, "checkedCount"),           # 条目不属于任何科目
    f"wp:{WP}:D1-sampling-vouching-rows",                             # 只到条目（无 row / field）
    "tb:001:1121:audited",                                            # 不是底稿值
    "",
])
def test_unbound_or_malformed_key_is_none(key):
    assert unit_for_value_key(key) is None


# ── row 形状（合成登记，覆盖 {k} 模板 / 前缀通配 / 聚合行） ──

def _fake_subject(monkeypatch, *bindings: Binding) -> None:
    sb = SubjectBindings(tuple(bindings))
    monkeypatch.setattr(fvb, "subject_bindings", lambda subject: sb if subject == "D1" else SubjectBindings(()))


def test_template_prefix_and_aggregate_shapes(monkeypatch):
    _fake_subject(
        monkeypatch,
        Binding("m.tpl", "D1-x", "cnt-{k}", "v", unit="count"),
        Binding("m.prefix", "D1-x", "rate-*", "v", unit="ratio"),
        Binding("m.agg", "D1-x", AGGREGATE_ROW, "v", unit="bool"),
    )
    assert unit_for_value_key(_key("D1-x", "cnt-bank", "v")) == "count"
    assert unit_for_value_key(_key("D1-x", "rate-bank", "v")) == "ratio"
    assert unit_for_value_key(_key("D1-x", AGGREGATE_ROW, "v")) == "bool"
    assert unit_for_value_key(_key("D1-x", "other-bank", "v")) is None  # 三种形状都不匹配
    assert unit_for_value_key(_key("D1-x", "cnt-", "v")) is None        # {k} 处为空不算匹配


def test_first_registered_match_wins(monkeypatch):
    _fake_subject(monkeypatch, Binding("m.a", "D1-x", "*", "v"), Binding("m.b", "D1-x", "a-*", "v", unit="count"))
    assert unit_for_value_key(_key("D1-x", "a-1", "v")) is None


def test_row_pattern_matches_shapes():
    assert row_pattern_matches(AGGREGATE_ROW, AGGREGATE_ROW)
    assert not row_pattern_matches(AGGREGATE_ROW, "total")
    assert row_pattern_matches("*", "r1") and not row_pattern_matches("*", AGGREGATE_ROW)
    assert row_pattern_matches("net-*", "net-bank") and not row_pattern_matches("net-*", "gross-bank")
    assert row_pattern_matches("bd-{k}", "bd-bank") and not row_pattern_matches("bd-{k}", "bd-")
    assert row_pattern_matches("{k}", "bank") and not row_pattern_matches("{k}", "")


def test_split_wp_value_key_keeps_colons_in_row():
    assert split_wp_value_key(_key("D1-x", "a:b", "f")) == ("D1-x", "a:b", "f")
    assert split_wp_value_key(f"wp:{WP}:D1-x") is None
    assert split_wp_value_key("tb:001:1121:audited:x") is None
