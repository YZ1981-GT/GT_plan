"""L 循环审定表值来源守卫（spec l-cycle-formula-second-tier-closure 波次 2，任务 2.5）。

判据：标量透传记录器逐科产出键集断言（带真库形态的 responses 样例，形态同 I/H 系守卫）+
宁缺勿造（空白 / 非数值 remark 不记）+ 变异反证（改键名 / 删科必红）+
L6 双前缀键形态钉死（prune 前缀不得想当然写 L6-L6-1-tb-amount）。
口径裁决见 ``tmp_l_formula_review/KEYS_FINAL.md``（2026-12-18 现扫）。
"""
from __future__ import annotations

import uuid

from app.services.formula_hub import checklist_l_sources as src
from app.services.formula_hub import l_cycle_registry as reg

WP = uuid.UUID(int=9)


def _resp(**items) -> dict:
    out = {}
    for k, v in items.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"remark": v if isinstance(v, str) else v, "conclusion": None}
    return out


#: 真库形态样例（KEYS_FINAL 1.1：L8 宜宾 1328.48 真实值，其余 0；L6 双前缀键）
RESPONSES = _resp(
    **{
        "L1-1-tb-amount": "0",
        "L2-1-tb-amount": "0",
        "L3-1-tb-amount": "0",
        "L4-1-tb-amount": "0",
        "L5-1-tb-amount": "0",
        "L6-L6-1-total-audited": "0",
        "L7-1-tb-amount": "0",
        "L8-1-tb-amount": "1328.48",
    }
)


def _keys(code: str, responses=RESPONSES) -> dict[str, float]:
    """产出键的尾段（``{item}:{row}:{field}``，剥 ``wp:{wp_id}:`` 前缀）→ 值。"""
    return {r[0].replace(f"wp:{WP}:", "", 1): r[1] for r in src.records(code, WP, responses)}


def test_l1_to_l5_keys_and_values():
    for code in ("L1", "L2", "L3", "L4", "L5"):
        assert _keys(code) == {f"{code}-1-tb-amount:_aggregate:value": 0.0}


def test_l6_double_prefix_key_preserved():
    """🔴 L6 键名双前缀是推送规则正式命名，产出键必须原样（改成 L6-1-total-audited 即变异打红）。"""
    assert _keys("L6") == {"L6-L6-1-total-audited:_aggregate:value": 0.0}


def test_l8_real_value():
    assert _keys("L8") == {"L8-1-tb-amount:_aggregate:value": 1328.48}


def test_l7_no_records_but_registry_entry():
    """L7 不记（无现行推送规则，历史存量，KEYS_FINAL 1.1）——但注册表仍登记 L7（空产出合法，照 I5）。"""
    assert src.records("L7", WP, RESPONSES) == []
    assert src.prune_items("L7") == []
    assert "L7" in reg.L_CYCLE_MODULES


def test_blank_and_dirty_scalar_skipped():
    """宁缺勿造：空白 / 非数值（Infinity / NaN 文本）remark 不记。"""
    responses = _resp(**{"L1-1-tb-amount": "", "L8-1-tb-amount": "Infinity", "L2-1-tb-amount": "not-a-number"})
    assert src.records("L1", WP, responses) == []
    assert src.records("L8", WP, responses) == []
    assert src.records("L2", WP, responses) == []


def test_empty_responses_empty_output():
    assert all(src.records(code, WP, {}) == [] for code in reg.l_codes())


def test_registry_dispatch():
    for code in reg.l_codes():
        assert reg.records_for(code, WP, RESPONSES) == src.records(code, WP, responses=RESPONSES) or code == "L7"
    assert reg.records_for("D1", WP, RESPONSES) == []
    assert reg.prune_items_for("L1") == ["L1-1-tb-amount"]
    assert reg.prune_items_for("L6") == ["L6-L6-1-total-audited"]


def test_prune_prefix_shape():
    """prune 前缀 = wp:{底稿}:{item}:，L6 的 item 是双前缀整键。

    注意子串包含关系：``L6-L6-1-total-audited`` 内含 ``L6-1-total-audited`` 子串，
    所以"不得出现单前缀形态"只能按**精确条目相等**断言，不能用 in / not in 子串判。
    """
    items = [item for code in reg.l_codes() for item in reg.prune_items_for(code)]
    assert "L6-L6-1-total-audited" in items
    assert "L6-1-total-audited" not in items and "L6-L6-1-tb-amount" not in items


def test_labels_have_no_ascii_identifiers():
    """记录标签/原子口径不得带英文字段名（写入方自拼中文标签，labels 守卫同款判据的局部版）。"""
    import re

    pat = re.compile(r"[A-Za-z_]{3,}")
    allowed = {"WP_ROW", "value"}
    for code in reg.l_codes():
        for key, _value, atoms, label, rule in src.records(code, WP, RESPONSES):
            for text in (label, rule, *(a.get("key", "") for a in atoms)):
                hits = [w for w in pat.findall(text) if w not in allowed and not w.isdigit()]
                assert hits == [], f"{code} 标签带英文标识符: {text} → {hits}"


def test_mutation_wrong_key_is_detected():
    """变异：键 item 改名 ⇒ 产出键与登记形态不一致（与 prune/夹具对拍判据必红）。"""
    original = list(src._SCALARS["L1"])
    try:
        src._SCALARS["L1"] = (("L1-1-tb-TYPO", "value", "错键"),)
        responses = _resp(**{"L1-1-tb-TYPO": "123.45"})
        keys = [r[0] for r in src.records("L1", WP, responses)]
        assert keys == [f"wp:{WP}:L1-1-tb-TYPO:_aggregate:value"]
        assert keys != [f"wp:{WP}:L1-1-tb-amount:_aggregate:value"]
    finally:
        src._SCALARS["L1"] = tuple(original)


def test_mutation_l6_key_rewrite_is_detected():
    """变异：把 L6 键"顺手"改成单前缀 ⇒ 真库该键无记录（prune 前缀同错 ⇒ 旧键清不掉）。"""
    original = list(src._SCALARS["L6"])
    try:
        src._SCALARS["L6"] = (("L6-1-total-audited", "value", "错键"),)
        assert src.records("L6", WP, RESPONSES) == []  # 真库键是 L6-L6-1-total-audited ⇒ 单前缀读不到
        assert src.prune_items("L6") == ["L6-1-total-audited"]
        assert "L6-L6-1-total-audited" not in " ".join(src.prune_items("L6"))
    finally:
        src._SCALARS["L6"] = tuple(original)


def test_mutation_drop_subject_detected():
    original = dict(src._SCALARS)
    try:
        del src._SCALARS["L4"]
        assert src.records("L4", WP, RESPONSES) == []
    finally:
        src._SCALARS.clear()
        src._SCALARS.update(original)