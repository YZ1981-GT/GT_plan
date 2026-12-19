"""J/K 循环审定表值来源守卫（spec jk-cycle-formula-second-tier-closure 波次 2，任务 2.9）。

判据：标量透传记录器逐科产出键集断言（带真库形态的 responses 样例，形态同 I/H 系守卫）+
宁缺勿造（空白 / 非数值 / Infinity remark 不记）+ J3 不适用与 D1 分派空 +
K7 prune 特例（不含推送读侧的 K7-1-audited-total）+ K2 动态行键不登记 +
变异反证（改键名 / 删科必红）。口径裁决见 ``tmp_jk_formula_review/KEYS_BASE.md`` / ``PATHS.md``。
"""
from __future__ import annotations

import uuid

from app.services.formula_hub import checklist_jk_sources as src
from app.services.formula_hub import jk_cycle_registry as reg

WP = uuid.UUID(int=9)


def _resp(**items) -> dict:
    return {k: (v if isinstance(v, dict) else {"remark": v, "conclusion": None})
            for k, v in items.items()}


RESPONSES = _resp(
    **{
        "J1-1-tb-amount": "123456.78",
        "J2-1-tb-amount": "0",
        "K1-1-audited-net": "269885933.03",
        "K1-1-audited-baddebt": "12345.67",
        "K1-1-audited-receivable": "269898278.70",
        "K1-1-receivable-r0-unadj": "1000000",
        "K1-1-receivable-r1-unadj": "2000000",
        "K1-1-receivable-r2-unadj": "3000000",
        "K1-1-receivable-r3-unadj": "4000000",
        "K1-1-baddebt-r0-unadj": "100",
        "K1-1-baddebt-r1-unadj": "200",
        "K1-1-baddebt-r2-unadj": "300",
        "K1-1-baddebt-r3-unadj": "400",
        "K2-1-tb-amount": "555",
        "K2-1-hall-adj-ending": "0",
        "K2-1-audited-net": "500",
        "K2-1-audited-receivable": "555",
        "K3-1-tb-amount": "0",
        "K3-1-audited-net": "0",
        "K3-1-audited-receivable": "0",
        "K9-1-tb-amount": "8888.88",
        "K9-1-audited-total": "8888.88",
        "K10-1-tb-amount": "0",
    }
)


def _keys(code: str, responses=RESPONSES) -> dict[str, float]:
    """产出键的尾段（``{item}:{row}:{field}``，剥 ``wp:{wp_id}:`` 前缀）→ 值。"""
    return {r[0].replace(f"wp:{WP}:", "", 1): r[1] for r in src.records(code, WP, responses)}


def test_j1_j2_keys_and_values():
    assert _keys("J1") == {"J1-1-tb-amount:_aggregate:value": 123456.78}
    assert _keys("J2") == {"J2-1-tb-amount:_aggregate:value": 0.0}


def test_k1_all_11_keys_and_values():
    keys = _keys("K1")
    assert len(keys) == 11
    assert keys["K1-1-audited-net:_aggregate:value"] == 269885933.03
    assert keys["K1-1-audited-baddebt:_aggregate:value"] == 12345.67
    assert keys["K1-1-audited-receivable:_aggregate:value"] == 269898278.70
    assert keys["K1-1-receivable-r1-unadj:_aggregate:value"] == 2000000.0


def test_k2_four_keys_and_k10():
    assert set(_keys("K2")) == {
        "K2-1-tb-amount:_aggregate:value",
        "K2-1-hall-adj-ending:_aggregate:value",
        "K2-1-audited-net:_aggregate:value",
        "K2-1-audited-receivable:_aggregate:value",
    }
    assert _keys("K10") == {"K10-1-tb-amount:_aggregate:value": 0.0}


def test_k9_hand_input_key_only_numeric_recorded():
    """K9-1-audited-total 是手输键：数值才记，脏文本不记（PATHS 终裁）。"""
    assert _keys("K9") == {"K9-1-tb-amount:_aggregate:value": 8888.88,
                           "K9-1-audited-total:_aggregate:value": 8888.88}
    dirty = _resp(**{"K9-1-tb-amount": "abc", "K9-1-audited-total": "待核"})
    assert src.records("K9", WP, dirty) == []


def test_j3_not_registered_and_d1_dispatch_empty():
    """J3 不适用（J3_RULING.md）不登记；非 J/K 科目分派空。"""
    assert "J3" not in reg.JK_CYCLE_MODULES
    assert reg.records_for("J3", WP, RESPONSES) == []
    assert reg.prune_items_for("J3") == []
    assert reg.records_for("D1", WP, RESPONSES) == []
    assert reg.prune_items_for("D1") == []


def test_blank_and_dirty_scalar_skipped():
    """宁缺勿造：空白 / 非数值 / Infinity remark 不记（read_number 拦截，不得折成 0）。"""
    responses = _resp(**{"J1-1-tb-amount": "", "J2-1-tb-amount": "Infinity",
                         "K3-1-tb-amount": "not-a-number", "K3-1-audited-net": "NaN"})
    assert src.records("J1", WP, responses) == []
    assert src.records("J2", WP, responses) == []
    assert src.records("K3", WP, responses) == []


def test_empty_responses_empty_output():
    assert src.records("J1", WP, {}) == []
    assert all(src.records(code, WP, {}) == [] for code in reg.jk_codes())


def test_registry_dispatch_matches_module():
    for code in reg.jk_codes():
        assert reg.records_for(code, WP, RESPONSES) == src.records(code, WP, RESPONSES)
        assert reg.prune_items_for(code) == src.prune_items(code)


def test_prune_k7_excludes_push_read_side_key():
    """K7 特例：K7-1-audited-total 是推送读侧声明（真库无此键），prune 不得含它。"""
    items = src.prune_items("K7")
    assert "K7-1-audited-total" not in items
    assert "K7-1-tb-amount" in items


def test_k2_dynamic_row_keys_not_registered():
    """K2 逐行动态键 K2-1-r-{randomId}-* 不登记（rowId 随机后缀不稳定）。"""
    joined = " ".join(item for code in reg.jk_codes() for item in src.prune_items(code))
    assert "K2-1-r-" not in joined
    assert all("-r-" not in item or "receivable-r" in item or "baddebt-r" in item
               for item in src.prune_items("K2"))


def test_mutation_wrong_key_is_detected():
    """变异：键 item 改名 ⇒ 产出键与正确键清单不一致的判据必打红。"""
    original = list(src._SCALARS["J1"])
    try:
        src._SCALARS["J1"] = (("J1-1-tb-AMOUNT-TYPO", "value", "错键"),)
        responses = _resp(**{"J1-1-tb-AMOUNT-TYPO": "123.45"})
        keys = [r[0] for r in src.records("J1", WP, responses)]
        assert keys == [f"wp:{WP}:J1-1-tb-AMOUNT-TYPO:_aggregate:value"]
        fixture = {"J1-1-tb-amount:_aggregate:value"}
        produced = {k.replace(f"wp:{WP}:", "", 1) for k in keys}
        assert produced != fixture
    finally:
        src._SCALARS["J1"] = tuple(original)


def test_mutation_drop_subject_detected():
    """变异：删科 ⇒ 该科产出空、注册表分派空。"""
    original = dict(src._SCALARS)
    try:
        del src._SCALARS["K9"]
        assert src.records("K9", WP, RESPONSES) == []
        assert src.prune_items("K9") == []
    finally:
        src._SCALARS.clear()
        src._SCALARS.update(original)