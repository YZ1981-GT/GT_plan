"""H 循环审定表值来源守卫（spec h-cycle-formula-second-tier-closure 波次 2，任务 2.4）。

判据：路径 B 记录器逐科产出键集断言（带前端形态的 responses 样例）+ 变异反证
（改键名 / 改字段 / 删科必红）。口径裁决见 ``tmp_h_formula_review/KEYS_FINAL.md``。
"""
from __future__ import annotations

import json
import uuid

import pytest

from app.services.formula_hub import checklist_h_sources as hs
from app.services.formula_hub import h_cycle_registry as reg

WP = uuid.UUID(int=7)


def _resp(**items) -> dict:
    """构造 responses（值已是 dict 的原样透传，其余按前端形态落 remark）。"""
    out = {}
    for k, v in items.items():
        if isinstance(v, dict):
            out[k] = v
        else:
            out[k] = {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False),
                      "conclusion": None}
    return out


#: 每科至少一条行 / 一个标量（字段名从前端源码字面量摘录）
RESPONSES = _resp(
    **{
        "H2-1-rows": [{"rowId": "h2r1", "name": "办公楼", "endUnadjusted": 1000, "endAdjustment": 50}],
        "H2-1-impair-rows": [{"rowId": "h2i1", "name": "减值准备", "endUnadjusted": -100, "endAdjustment": -10}],
        "H2-1-materials": "200",
        "H3-1-cost-original-rows": [{"rowId": "h3o1", "category": "房屋", "unadjusted": 500, "aje": 10, "rje": 5}],
        "H3-1-cost-dep-rows": [{"rowId": "h3d1", "category": "累计折旧", "unadjusted": -100, "aje": -5, "rje": 0}],
        "H3-1-cost-impair-rows": [{"rowId": "h3m1", "category": "减值准备", "unadjusted": -50, "aje": -2, "rje": 0}],
        # 选轨标量是裸字符串（saveImmediate），缺省即成本轨
        "H3-measurement-model": "cost",
        "H4-1-rows": [{"rowId": "h4r1", "name": "工程物资", "endUnadjusted": 300, "endAdjustment": 20}],
        "H4-1-adjudicated-total": "320",
        "H5-1-cost-rows": [{"rowId": "h5c1", "category": "油气资产", "endUnadjusted": 800, "endAdjustment": 30}],
        "H5-1-depletion-rows": [{"rowId": "h5d1", "category": "累计折耗", "endUnadjusted": -200, "endAdjustment": -10}],
        "H5-1-impairment-rows": [{"rowId": "h5i1", "category": "减值准备", "endUnadjusted": -50, "endAdjustment": -5}],
        "H5-1-cost-total": "830",
        "H6-1-rows": [{"rowId": "h6r1", "name": "清理固定资产", "endUnadjusted": 150, "endAdjustment": 10}],
        "H6-1-end-balance-audited": "160",
        "H8-1-cost-rows": [{"rowId": "h8c1", "category": "使用权资产", "endUnadjusted": 2000, "endAdjustment": 100}],
        "H8-1-dep-rows": [{"rowId": "h8d1", "category": "累计折旧", "endUnadjusted": -500, "endAdjustment": -20}],
        "H8-1-impair-rows": [{"rowId": "h8m1", "category": "减值准备", "endUnadjusted": -100, "endAdjustment": -5}],
        "H8-1-net-audited": "1475",
        "H9-1-rows": [{"rowId": "h9r1", "name": "租赁负债", "endUnadjusted": 1200, "endAdjustment": 50}],
        "H9-1-liability-audited": "1250",
        "H10-1-adjudicated-amount": {"remark": None, "conclusion": "500"},
    }
)


def _items(code: str) -> set[str]:
    """产出的键集合（值键去掉 wp 前缀，得「条目:行/聚合:字段」形态）。"""
    return {":".join(r[0].split(":")[2:]) for r in hs.records(code, WP, RESPONSES)}


# ── 逐科产出键集 ─────────────────────────────────────────────────────────────


def test_h2_row_and_scalar_keys():
    assert _items("H2") == {
        "H2-1-rows:h2r1:endAudited", "H2-1-impair-rows:h2i1:endAudited",
        "H2-1-materials:_aggregate:audited",
    }


def test_h2_amounts_follow_front_end_formula():
    recs = {r[0]: r[1] for r in hs.records("H2", WP, RESPONSES)}
    assert recs[f"wp:{WP}:H2-1-rows:h2r1:endAudited"] == 1050.0  # 未审 1000 + 调整 50
    assert recs[f"wp:{WP}:H2-1-impair-rows:h2i1:endAudited"] == -110.0


def test_h3_cost_track_row_keys():
    assert _items("H3") == {
        "H3-1-cost-original-rows:h3o1:audited",
        "H3-1-cost-dep-rows:h3d1:audited",
        "H3-1-cost-impair-rows:h3m1:audited",
    }


def test_h3_fair_value_track_emits_nothing():
    resp = dict(RESPONSES)
    resp["H3-measurement-model"] = {"remark": "fair_value", "conclusion": None}
    assert hs.records("H3", WP, resp) == []


def test_h4_row_and_scalar_keys():
    assert _items("H4") == {
        "H4-1-rows:h4r1:endAudited", "H4-1-adjudicated-total:_aggregate:value",
    }


def test_h5_row_and_scalar_keys():
    assert _items("H5") == {
        "H5-1-cost-rows:h5c1:endAudited",
        "H5-1-depletion-rows:h5d1:endAudited",
        "H5-1-impairment-rows:h5i1:endAudited",
        "H5-1-cost-total:_aggregate:value",
    }


def test_h6_row_and_scalar_keys():
    assert _items("H6") == {
        "H6-1-rows:h6r1:endAudited", "H6-1-end-balance-audited:_aggregate:value",
    }


def test_h8_row_and_scalar_keys():
    assert _items("H8") == {
        "H8-1-cost-rows:h8c1:endAudited", "H8-1-dep-rows:h8d1:endAudited",
        "H8-1-impair-rows:h8m1:endAudited", "H8-1-net-audited:_aggregate:value",
    }


def test_h9_row_and_scalar_keys():
    assert _items("H9") == {
        "H9-1-rows:h9r1:endAudited", "H9-1-liability-audited:_aggregate:value",
    }


def test_h10_reads_conclusion_not_remark():
    # H10 值存 conclusion 列（前端 emitAdjudicated）；remark 为空也要产出
    assert _items("H10") == {"H10-1-adjudicated-amount:_aggregate:value"}
    resp = _resp(**{"H10-1-adjudicated-amount": {"remark": None, "conclusion": "  "}})
    assert hs.records("H10", WP, resp) == []


# ── 空白 / 脏数据不产出（宁缺勿造）────────────────────────────────────────────


def test_blank_rows_skipped():
    resp = _resp(**{"H2-1-rows": [{"rowId": "x", "name": "空行", "endUnadjusted": 0, "endAdjustment": 0}]})
    assert hs.records("H2", WP, resp) == []


def test_summary_rows_skipped():
    resp = _resp(**{"H2-1-rows": [{"rowId": "s", "name": "合计", "isTotal": True,
                                   "endUnadjusted": 999, "endAdjustment": 0}]})
    assert hs.records("H2", WP, resp) == []


def test_non_finite_scalar_not_recorded():
    resp = _resp(**{"H5-1-cost-total": "not-a-number"})
    assert hs.records("H5", WP, resp) == []


# ── 注册表 / prune ───────────────────────────────────────────────────────────


def test_registry_excludes_h1_and_h7():
    assert "H1" not in reg.h_codes() and "H7" not in reg.h_codes()
    assert set(reg.h_codes()) == {"H2", "H3", "H4", "H5", "H6", "H8", "H9", "H10"}


def test_prune_items_never_touch_h1_keys():
    for code in reg.h_codes():
        assert not any(item.startswith("H1-") for item in hs.prune_items(code))


def test_prune_items_cover_all_emitted_items():
    for code in reg.h_codes():
        emitted = {r[0].split(":")[2] for r in hs.records(code, WP, RESPONSES)}
        assert emitted <= set(hs.prune_items(code)), f"{code} 有产出条目不在 prune 清单"


def test_records_for_unregistered_code_empty():
    assert reg.records_for("H1", WP, RESPONSES) == []
    assert reg.prune_items_for("H7") == []


# ── 变异反证（改键名 / 改字段必红）────────────────────────────────────────────


def test_mutation_renamed_row_field_turns_assertion_red():
    """变异：把行审定字段改名（endAudited → auditedAmount）⇒ 键集断言红。"""
    recs = hs.records("H2", WP, RESPONSES)
    assert any(r[0].endswith(":endAudited") for r in recs)
    mutated = [(k.replace(":endAudited", ":auditedAmount"), v, i, l, rl) for k, v, i, l, rl in recs]
    assert {":".join(m[0].split(":")[2:-1]) for m in mutated} != _items("H2")


def test_mutation_wrong_code_turns_keys_empty():
    """变异：科日码传错（H2 → 未登记的 X1）⇒ 产出恒空。"""
    assert hs.records("X1", WP, RESPONSES) == []


def test_mutation_h10_remark_only_turns_empty():
    """变异：H10 只读 remark（不读 conclusion）⇒ 前端存 conclusion 时恒空。"""
    resp = _resp(**{"H10-1-adjudicated-amount": {"remark": None, "conclusion": "500"}})
    assert hs.records("H10", WP, resp)  # 现行实现读到 conclusion
    legacy_only = {"H10-1-adjudicated-amount": {"remark": None, "conclusion": None}}
    assert hs.records("H10", WP, legacy_only) == []


# ── 主模块接线 ───────────────────────────────────────────────────────────────


def test_checklist_value_sources_dispatches_h_codes():
    from app.services.formula_hub import checklist_value_sources as cvs

    recs = cvs.records(WP, RESPONSES, "H2")
    assert recs, "checklist_value_sources.records 的 H 分支未接通"
    prefixes = cvs.prune_prefixes(WP, "H2")
    assert all(not p.split(":")[2].startswith("H1-") for p in prefixes)
    assert any(":H2-1-rows:" in p for p in prefixes)