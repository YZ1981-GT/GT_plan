"""M/N 循环审定表值来源守卫（spec m-n-cycle-formula-second-tier-closure 波次 2，任务 2.5）。

判据：标量透传记录器逐科产出键集断言（带真库形态的 responses 样例，形态同 I/L 系守卫）+
宁缺勿造（空白 / 非数值不记、不折成 0；显式 ``"0"`` 记成 0.0）+ N3 读 conclusion 列 +
变异反证（再写回零值跳过 / 删科必红）。
"""
from __future__ import annotations

import uuid

from app.services.formula_hub import checklist_mn_sources as src
from app.services.formula_hub import mn_cycle_registry as reg

WP = uuid.UUID(int=9)


def _resp(**items) -> dict:
    out = {}
    for k, v in items.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"remark": v if isinstance(v, str) else v, "conclusion": None}
    return out


#: 真库【测试】安徽现扫形态（2026-12-18）：M5/M6/N1/N2/N4 有真值，M1 等全 0
RESPONSES = _resp(
    **{
        "M1-1-tb-amount": "0",
        "M2-1-tb-amount": "150000000",
        "M4-1-tb-amount": "310000",
        "M5-1-tb-amount": "35936721.82",
        "M6-1-tb-amount": "210542513.14",
        "M6-1-total-audited": "210542513.14",
        "M6-1-total-endBalance": "212442513.14",
        "M6-1-m6-adj-tb-4104-audited": "212442513.14",
        "M6-1-m6-adj-tb-pl-audited": "-1900000",
        "M6-M6-2-retained-end": "209016418.38",
        "N1-1-tb-amount": "8048699.8",
        "N2-1-tb-amount": "-1240034.29",
        "N4-1-tb-amount": "3261580.11",
        "N5-1-tb-amount": "0",
    }
)


def _keys(code: str, responses=RESPONSES) -> dict[str, float]:
    """产出键的尾段（``{item}:{row}:{field}``，剥 ``wp:{wp_id}:`` 前缀）→ 值。"""
    return {r[0].replace(f"wp:{WP}:", "", 1): r[1] for r in src.records(code, WP, responses)}


def test_m2_m4_tb_amount_recorded():
    assert _keys("M2") == {"M2-1-tb-amount:_aggregate:value": 150000000.0}
    assert _keys("M4") == {"M4-1-tb-amount:_aggregate:value": 310000.0}


def test_m6_keys_and_values():
    assert _keys("M6") == {
        "M6-1-tb-amount:_aggregate:value": 210542513.14,
        "M6-1-total-audited:_aggregate:value": 210542513.14,
        "M6-1-total-endBalance:_aggregate:value": 212442513.14,
        "M6-1-m6-adj-tb-4104-audited:_aggregate:value": 212442513.14,
        "M6-1-m6-adj-tb-pl-audited:_aggregate:value": -1900000.0,
        "M6-M6-2-retained-end:_aggregate:value": 209016418.38,
    }


def test_m6_negative_pl_row_recorded():
    """损益调整行审定（KEYS_FINAL 裁决记、首版漏登记后补）：负数是合法审定值，必须记。"""
    responses = _resp(**{"M6-1-m6-adj-tb-pl-audited": "-1900000"})
    assert _keys("M6", responses) == {"M6-1-m6-adj-tb-pl-audited:_aggregate:value": -1900000.0}


def test_explicit_zero_recorded_blank_not_invented():
    """显式 "0" 记成 0.0（M1、N5）。空白、脏文本、空表不记，也不写成 0。负数照常记。"""
    assert _keys("M1") == {"M1-1-tb-amount:_aggregate:value": 0.0}
    assert _keys("N5") == {"N5-1-tb-amount:_aggregate:value": 0.0}
    assert _keys("N2") == {"N2-1-tb-amount:_aggregate:value": -1240034.29}
    assert src.records("M1", WP, _resp(**{"M1-1-tb-amount": ""})) == []
    assert src.records("M1", WP, _resp(**{"M1-1-tb-amount": "not-a-number"})) == []
    assert src.records("M1", WP, {}) == []


def test_n3_reads_conclusion_column():
    """N3 走 conclusion 列（N3Binding storage_field）：remark 有值也不读。conclusion 的显式 0 照记，空白不记。"""
    responses = {
        "N3-1-end-balance-total": {"remark": "999999", "conclusion": "233512.19"},
    }
    assert _keys("N3", responses) == {"N3-1-end-balance-total:_aggregate:value": 233512.19}
    zero = {"N3-1-end-balance-total": {"remark": "999999", "conclusion": "0"}}
    assert _keys("N3", zero) == {"N3-1-end-balance-total:_aggregate:value": 0.0}
    blank = {"N3-1-end-balance-total": {"remark": "999999", "conclusion": "  "}}
    assert src.records("N3", WP, blank) == []


def test_blank_dirty_and_non_mapping_skipped():
    """宁缺勿造：空白 / 非数值（Infinity / NaN 文本）/ 非 Mapping 一律不记。"""
    responses = _resp(**{"M2-1-tb-amount": "", "M4-1-tb-amount": "Infinity", "N1-1-tb-amount": "not-a-number"})
    responses["N2-1-tb-amount"] = None
    responses["N4-1-tb-amount"] = ["x"]
    for code in ("M2", "M4", "N1", "N2", "N4"):
        assert src.records(code, WP, responses) == [], code


def test_empty_responses_empty_output():
    assert all(src.records(code, WP, {}) == [] for code in reg.mn_codes())


def test_registry_dispatch_and_prune():
    for code in reg.mn_codes():
        assert reg.records_for(code, WP, RESPONSES) == src.records(code, WP, RESPONSES)
    assert reg.records_for("D1", WP, RESPONSES) == []
    assert reg.prune_items_for("D1") == []
    assert reg.prune_items_for("M6") == [
        "M6-1-tb-amount", "M6-1-total-audited", "M6-1-total-endBalance",
        "M6-1-m6-adj-tb-4104-audited", "M6-1-m6-adj-tb-pl-audited", "M6-M6-2-retained-end",
    ]
    assert reg.prune_items_for("N3") == ["N3-1-end-balance-total"]


def test_m8_registered_records_explicit_number_including_zero():
    """M8 无标准科目（无推送规则）：登记供 prune。空白不记；写出的有限数（含 0）仍透传。"""
    assert "M8" in reg.MN_CYCLE_MODULES
    assert src.prune_items("M8") == ["M8-1-tb-amount"]
    assert _keys("M8", _resp(**{"M8-1-tb-amount": "0"})) == {
        "M8-1-tb-amount:_aggregate:value": 0.0}
    assert src.records("M8", WP, _resp(**{"M8-1-tb-amount": ""})) == []
    assert _keys("M8", _resp(**{"M8-1-tb-amount": "123"})) == {
        "M8-1-tb-amount:_aggregate:value": 123.0}


def test_fifteen_subjects_registered():
    assert set(reg.mn_codes()) == {f"M{i}" for i in range(1, 11)} | {f"N{i}" for i in range(1, 6)}


def test_mutation_zero_skip_is_detected():
    """变异：再写回「value == 0 就跳过」⇒ 显式 "0" / "0.00" 不再产出，本用例打红。"""
    import inspect

    body = inspect.getsource(src.records)
    assert "value == 0" not in body, "零值跳过被加回 ⇒ 显式 0 不会进公式中心"
    assert _keys("M1", _resp(**{"M1-1-tb-amount": "0"})) == {
        "M1-1-tb-amount:_aggregate:value": 0.0}
    assert _keys("M1", _resp(**{"M1-1-tb-amount": "0.00"})) == {
        "M1-1-tb-amount:_aggregate:value": 0.0}


def test_mutation_column_swap_detected():
    """变异：N3 改读 remark 列 ⇒ 真库形态（remark 空 / conclusion 有值）产出为空，判据打红。"""
    responses = {"N3-1-end-balance-total": {"remark": None, "conclusion": "233512.19"}}
    original = src._SCALARS["N3"]
    try:
        src._SCALARS["N3"] = ((item, field, label, "remark") for item, field, label, _c in original)
        assert src.records("N3", WP, responses) == []
    finally:
        src._SCALARS["N3"] = original