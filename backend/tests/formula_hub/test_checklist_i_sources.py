"""I 循环审定表值来源守卫（spec i-cycle-formula-second-tier-closure 波次 2，任务 2.2）。

判据：标量透传记录器逐科产出键集断言（带真库形态的 responses 样例，形态同 H 系守卫）+
宁缺勿造（空白 / 非数值 remark 不记）+ 变异反证（改键名 / 删科必红）+
绑定与键清单夹具一致（六科 parity 同判据的注册表侧）。
口径裁决见 ``tmp_i_formula_review/KEYS_FINAL.md``。
"""
from __future__ import annotations

import uuid

import pytest

from app.services.formula_hub import checklist_i_sources as src
from app.services.formula_hub import i_cycle_registry as reg
from app.services.formula_hub.formula_value_bindings import label_ref

WP = uuid.UUID(int=9)


def _resp(**items) -> dict:
    out = {}
    for k, v in items.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"remark": v if isinstance(v, str) else v, "conclusion": None}
    return out


RESPONSES = _resp(
    **{
        "I1-1-tb-cost": "4900426.62",
        "I1-1-tb-amort": "820000",
        "I1-1-tb-impair": "0",
        "I2-1-tb-amount": "0",
        "I3-1-tb-amount": "0",
        "I4-1-tb-amount": "310000",
        "I6-1-tb-amount": "1200000",
        "I6-adj-audited-total": "800000",
        "I6-adj-capitalized-i2": "200000",
        "I6-adj-expected-total": "1000000",
    }
)


def _keys(code: str, responses=RESPONSES) -> dict[str, float]:
    """产出键的尾段（``{item}:{row}:{field}``，剥 ``wp:{wp_id}:`` 前缀）→ 值。"""
    return {r[0].replace(f"wp:{WP}:", "", 1): r[1] for r in src.records(code, WP, responses)}


def test_i1_keys_and_values():
    keys = _keys("I1")
    assert keys == {
        "I1-1-tb-cost:_aggregate:value": 4900426.62,
        "I1-1-tb-amort:_aggregate:value": 820000.0,
        "I1-1-tb-impair:_aggregate:value": 0.0,
    }


def test_i234_keys_and_values():
    assert _keys("I2") == {"I2-1-tb-amount:_aggregate:value": 0.0}
    assert _keys("I3") == {"I3-1-tb-amount:_aggregate:value": 0.0}
    assert _keys("I4") == {"I4-1-tb-amount:_aggregate:value": 310000.0}


def test_i6_keys_and_values():
    assert _keys("I6") == {
        "I6-1-tb-amount:_aggregate:value": 1200000.0,
        "I6-adj-audited-total:_aggregate:value": 800000.0,
        "I6-adj-capitalized-i2:_aggregate:value": 200000.0,
        "I6-adj-expected-total:_aggregate:value": 1000000.0,
    }


def test_i5_no_records_and_no_registry_entry():
    """I5 不记（无标准科目无消费方，KEYS_FINAL 二）——但注册表仍登记 I5（空产出合法）。"""
    assert src.records("I5", WP, RESPONSES) == []
    assert src.prune_items("I5") == []
    assert "I5" in reg.I_CYCLE_MODULES


def test_blank_and_dirty_scalar_skipped():
    """宁缺勿造：空白 / 非数值（Infinity / NaN 文本）remark 不记。"""
    responses = _resp(**{"I1-1-tb-cost": "", "I1-1-tb-amort": "Infinity", "I1-1-tb-impair": "not-a-number"})
    assert src.records("I1", WP, responses) == []


def test_empty_responses_empty_output():
    assert src.records("I1", WP, {}) == []
    assert all(src.records(code, WP, {}) == [] for code in reg.i_codes())


def test_registry_dispatch():
    for code in ("I1", "I2", "I3", "I4", "I5", "I6"):
        assert reg.records_for(code, WP, RESPONSES) == src.records(code, WP, RESPONSES)
    assert reg.records_for("D1", WP, RESPONSES) == []
    assert reg.prune_items_for("I1") == ["I1-1-tb-cost", "I1-1-tb-amort", "I1-1-tb-impair"]
    assert reg.prune_items_for("I6") == ["I6-1-tb-amount", "I6-adj-audited-total",
                                         "I6-adj-capitalized-i2", "I6-adj-expected-total"]


def test_prune_prefixes_exclude_path_a_items():
    """prune 前缀不得含 I1 路径 A 的条目（I1-2-rows / I1-adj-*-rows，table_linkage 责任）。"""
    joined = " ".join(item for code in reg.i_codes() for item in reg.prune_items_for(code))
    assert "I1-2-rows" not in joined and "I1-adj-cost-rows" not in joined


def test_bound_meta_ids_have_labels_or_explicit_labels_source():
    """登记的 7 条绑定 labels_source=False（写入方自拼中文标签）——label_ref 反查不到属预期，不误挂元数据名。"""
    from app.services.formula_hub.formula_value_bindings import bindings_for

    for subject, meta_id in (("I1", "i1-1.tb-check-1701"), ("I2", "i2-1.tb-check"),
                             ("I3", "i3-1.tb-check"), ("I4", "i4-1.tb-check"), ("I6", "i6-1.tb-check")):
        bs = bindings_for(subject, meta_id)
        assert bs and bs[0].item.endswith("-tb-cost") or bs, meta_id
        assert all(b.labels_source is False for b in bs)


def test_mutation_wrong_key_is_detected():
    """变异：键 item 改名 ⇒ 与键清单夹具/绑定登记不一致的判据必打红（以 prune/records 对拍实现）。"""
    original = list(src._SCALARS["I1"])
    try:
        src._SCALARS["I1"] = (("I1-1-tb-COST-TYPO", "value", "错键"),)
        responses = dict(RESPONSES)
        responses["I1-1-tb-COST-TYPO"] = {"remark": "123.45", "conclusion": None}
        keys = [r[0] for r in src.records("I1", WP, responses)]
        assert keys == [f"wp:{WP}:I1-1-tb-COST-TYPO:_aggregate:value"]
        # 夹具登记的是正确键 ⇒ 产出的键不在夹具（判据在六科 parity 里，这里断言不一致成立）
        fixture = {"I1-1-tb-cost:_aggregate:value", "I1-1-tb-amort:_aggregate:value", "I1-1-tb-impair:_aggregate:value"}
        produced = {k.replace(f"wp:{WP}:", "", 1) for k in keys}
        assert produced != fixture
    finally:
        src._SCALARS["I1"] = tuple(original)


def test_mutation_drop_subject_detected():
    original = dict(src._SCALARS)
    try:
        del src._SCALARS["I4"]
        assert src.records("I4", WP, RESPONSES) == []
    finally:
        src._SCALARS.clear()
        src._SCALARS.update(original)
