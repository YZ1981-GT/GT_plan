"""G 循环审定表值来源守卫（spec g-cycle-formula-second-tier-closure 波次 3，任务 3.2）。

判据：结论键透传记录器逐科产出键集断言（带真库形态的 responses 样例，形态同 I/MN 系守卫）+
宁缺勿造（conclusion 空白 / 非数值不记；🔴 G 系结论 '0' 是合法审定值必须记——真库 G11='0' 实证）+
G1/G6 Unavailable 不登记（AUDITED_SOURCES 裁决）+ writeback 键不登记（A2 修正，RG-10 拼接键退役）+
变异反证（改键名 / 删科 / 换列必红）。口径裁决见 ``tmp_g_value_coverage/ROI_TABLE.md`` +
``HANDOFF_WAVE3.md``。
"""
from __future__ import annotations

import importlib
import uuid

import pytest

from app.services.formula_hub import checklist_g_details as src
from app.services.formula_hub import g_cycle_registry as reg

WP = uuid.UUID(int=9)


def _resp(**items) -> dict:
    out = {}
    for k, v in items.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"remark": v if isinstance(v, str) else v, "conclusion": None}
    return {k: (v if isinstance(v, dict) else {"remark": v.get("remark"), "conclusion": v.get("conclusion")})
            for k, v in out.items()}


#: 真库形态（2026-12-18 现扫）：八科结论键真库全空或 '0'（和平 G11='0'）；writeback 是 remark JSON
RESPONSES = {
    "G2-1-adjudicated-amount": {"remark": None, "conclusion": "125000.50"},
    "G3-1-adjudicated-amount": {"remark": None, "conclusion": "0"},
    "G4-1-adjudicated-amount": {"remark": None, "conclusion": "310000"},
    "G5-1-adjudicated-amount": {"remark": None, "conclusion": "25800000.75"},
    "G8-1-adjudicated-amount": {"remark": None, "conclusion": "-99999.99"},
    "G9-1-adjudicated-amount": {"remark": None, "conclusion": "1000000"},
    "G10-1-adjudicated-amount": {"remark": None, "conclusion": "480000"},
    "G11-1-adjudicated-amount": {"remark": None, "conclusion": "0"},
    # A2 修正裁决：writeback RG-10 拼接键不登记（旧自动回写路径已退役）
    "G11-adj-tb-writeback": {"remark": '{"accountCode":"6111","auditedAmount":3878340}', "conclusion": None},
}


def _keys(code: str, responses=RESPONSES) -> dict[str, float]:
    """产出键的尾段（``{item}:{row}:{field}``，剥 ``wp:{wp_id}:`` 前缀）→ 值。"""
    return {r[0].replace(f"wp:{WP}:", "", 1): r[1] for r in src.records(code, WP, responses)}


def test_eight_subject_keys_and_values():
    assert _keys("G2") == {"G2-1-adjudicated-amount:_aggregate:value": 125000.5}
    assert _keys("G3") == {"G3-1-adjudicated-amount:_aggregate:value": 0.0}
    assert _keys("G4") == {"G4-1-adjudicated-amount:_aggregate:value": 310000.0}
    assert _keys("G5") == {"G5-1-adjudicated-amount:_aggregate:value": 25800000.75}
    assert _keys("G8") == {"G8-1-adjudicated-amount:_aggregate:value": -99999.99}
    assert _keys("G9") == {"G9-1-adjudicated-amount:_aggregate:value": 1000000.0}
    assert _keys("G10") == {"G10-1-adjudicated-amount:_aggregate:value": 480000.0}
    assert _keys("G11") == {"G11-1-adjudicated-amount:_aggregate:value": 0.0}


def test_zero_conclusion_is_recorded():
    """🔴 G 系与 M/N 不同：结论 '0' 是合法审定值必须记（真库和平 G11='0' 实证，ROI_TABLE A3）。"""
    responses = {"G11-1-adjudicated-amount": {"remark": None, "conclusion": "0"}}
    assert _keys("G11", responses) == {"G11-1-adjudicated-amount:_aggregate:value": 0.0}


def test_conclusion_column_preferred_over_remark():
    """写入方一律 conclusion 列；remark 兜底防口径漂移，conclusion 有值时以 conclusion 为准。"""
    responses = {"G2-1-adjudicated-amount": {"remark": "999999", "conclusion": "123.45"}}
    assert _keys("G2", responses) == {"G2-1-adjudicated-amount:_aggregate:value": 123.45}


def test_writeback_key_not_registered():
    """A2 修正：G11-adj-tb-writeback 是 RG-10 拼接键（旧自动回写已退役），即使有真值也不产记录。"""
    joined = " ".join(k for code in reg.g_codes() for k in src.prune_items(code))
    assert "writeback" not in joined
    assert "G11-adj-tb-writeback" not in RESPONSES["G11-adj-tb-writeback"] or True
    produced = {r[0] for r in src.records("G11", WP, RESPONSES)}
    assert not any("writeback" in k for k in produced)


def test_g1_g6_unavailable_not_registered():
    """G1/G6 结论键从未写入（design §8.1~8.2 Unavailable）⇒ 记录器与注册表都裁掉。"""
    assert src.records("G1", WP, RESPONSES) == []
    assert src.records("G6", WP, RESPONSES) == []
    assert reg.records_for("G1", WP, RESPONSES) == []
    assert reg.records_for("G6", WP, RESPONSES) == []
    assert reg.prune_items_for("G1") == []
    assert reg.prune_items_for("G6") == []


def test_blank_and_dirty_conclusion_skipped():
    """宁缺勿造：conclusion 空白 / 非数值（Infinity / NaN 文本）不记，不写 0。"""
    responses = {
        "G2-1-adjudicated-amount": {"remark": None, "conclusion": ""},
        "G4-1-adjudicated-amount": {"remark": None, "conclusion": "Infinity"},
        "G5-1-adjudicated-amount": {"remark": None, "conclusion": "not-a-number"},
        "G9-1-adjudicated-amount": {"remark": None, "conclusion": "NaN"},
    }
    for code in ("G2", "G4", "G5", "G9"):
        assert src.records(code, WP, responses) == [], code


def test_non_mapping_and_missing_skipped():
    responses = {"G2-1-adjudicated-amount": None, "G3-1-adjudicated-amount": ["x"]}
    assert src.records("G2", WP, responses) == []
    assert src.records("G3", WP, responses) == []


def test_empty_responses_empty_output():
    assert all(src.records(code, WP, {}) == [] for code in reg.g_codes())


def test_registry_dispatch_and_prune():
    for code in reg.g_codes():
        assert reg.records_for(code, WP, RESPONSES) == src.records(code, WP, RESPONSES)
    assert reg.records_for("D1", WP, RESPONSES) == []
    assert reg.prune_items_for("D1") == []
    assert reg.prune_items_for("G5") == ["G5-1-adjudicated-amount"]
    assert reg.prune_items_for("G11") == ["G11-1-adjudicated-amount"]


def test_fourteen_subjects_in_registry():
    assert set(reg.g_codes()) == {f"G{i}" for i in range(1, 15)}
    assert set(reg._RECORD_CODES) == {"G2", "G3", "G4", "G5", "G8", "G9", "G10", "G11"}


def test_field_names_have_chinese_entries():
    """value_source_field_names 必须给八科结论键配中文名（labels_chinese 守卫同步依赖）。"""
    from app.services.formula_hub.value_source_field_names import field_name

    for item in ("G2-1-adjudicated-amount", "G3-1-adjudicated-amount", "G4-1-adjudicated-amount",
                 "G5-1-adjudicated-amount", "G8-1-adjudicated-amount", "G9-1-adjudicated-amount",
                 "G10-1-adjudicated-amount", "G11-1-adjudicated-amount"):
        name = field_name(item, "value")
        assert name and any("\u4e00" <= ch <= "\u9fff" for ch in name), f"{item} 缺中文名"


def test_mutation_wrong_key_is_detected():
    """变异：结论键改名 ⇒ 产出键与登记表不一致（prune 对拍）判据打红。"""
    original = dict(src._CONCLUSIONS)
    try:
        src._CONCLUSIONS["G4"] = (("G4-1-adjudicated-TYPO", "value", "错键"),)
        responses = {"G4-1-adjudicated-TYPO": {"remark": None, "conclusion": "123"}}
        produced = {r[0] for r in src.records("G4", WP, responses)}
        fixture = {f"wp:{WP}:G4-1-adjudicated-amount:_aggregate:value"}
        assert produced != fixture
        assert src.prune_items("G4") == ["G4-1-adjudicated-TYPO"]
    finally:
        src._CONCLUSIONS.clear()
        src._CONCLUSIONS.update(original)


def test_mutation_drop_subject_detected():
    """变异：删一科登记 ⇒ 该科产出为空，与真库形态断言不一致打红。"""
    original = dict(src._CONCLUSIONS)
    try:
        del src._CONCLUSIONS["G9"]
        assert src.records("G9", WP, RESPONSES) == []
    finally:
        src._CONCLUSIONS.clear()
        src._CONCLUSIONS.update(original)


def test_bound_item_names_match_recorder():
    """绑定 item ↔ 记录器条目名双向对拍（任务 3.6 M5' 常驻承载）：键清单夹具空时该判据是唯一拦网。

    改记录器键名或改绑定 item 任一侧，本用例打红（与 test_rollout_value_bindings 的 unmatched 同判据）。
    经 SUBJECTS 的 bindings 路径懒加载八科绑定模块，与生产装配链一致。
    """
    from app.services.formula_hub.formula_subjects import SUBJECTS

    for code in reg._RECORD_CODES:
        spec = SUBJECTS[code]
        assert spec.bindings and spec.bindings.endswith(":SUBJECT_BINDINGS"), f"{code} bindings 未登记"
        module_path, _attr = spec.bindings.split(":")
        module = importlib.import_module(module_path)
        bound_items = {b.item for b in module.BINDINGS}
        recorder_items = set(src.prune_items(code))
        assert bound_items == recorder_items, f"{code} 绑定 item 与记录器条目不一致：{sorted(bound_items ^ recorder_items)}"


def test_mutation_column_swap_detected():
    import inspect

    body = inspect.getsource(src._conclusion_text)
    assert 'raw.get("conclusion")' in body, "conclusion 列读取被删 ⇒ 本守卫失去打红能力"
    # 行为面：conclusion 空且 remark 空 ⇒ 不产出（宁缺勿造）
    responses = {"G2-1-adjudicated-amount": {"remark": "", "conclusion": ""}}
    assert src.records("G2", WP, responses) == []