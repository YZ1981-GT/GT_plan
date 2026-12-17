"""D6 检查表值来源伴生模块守卫（spec d6-value-coverage-and-crosscheck 任务 4.2，2026-12-17）。

覆盖 ``checklist_d6_details.py``：ECL 行级两值（单项 + 组合嵌套展开、archived 排除、宁缺勿造分支）、
两个应计提合计聚合、D6-9 两条合计聚合、D6-6 抽样进度（分母 ≤ 0 / 无已抽行不记）。
"""
from __future__ import annotations

import json
import uuid

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub.value_provenance import wp_value_key

WP = uuid.UUID("00000000-0000-0000-0000-00000000d601")


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


def _by_key(recs):
    return {r[0]: r for r in recs}


# ── ECL 行级（单项 + 组合） ─────────────────────────────────────────────


def test_ecl_single_rows_recorded():
    responses = _resp(**{"D6-8-single-rows": [
        {"rowId": "s1", "debtorName": "甲", "auditedBalance": 1000.0, "lossRate": 0.05, "bookBalance": 30.0},
    ]})
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    prov = rec_map[wp_value_key(WP, "D6-8-single-rows", "s1", "expectedProvision")]
    diff = rec_map[wp_value_key(WP, "D6-8-single-rows", "s1", "difference")]
    assert prov[1] == 50.0  # 1000 × 0.05
    assert diff[1] == 20.0  # 50 − 30
    # 中文标签守卫：标签里不露英文字段名
    assert "expectedProvision" not in prov[3] and "difference" not in diff[3]


def test_ecl_groups_nested_expanded_and_archived_excluded():
    responses = _resp(**{"D6-8-groups": [
        {"groupId": "g1", "groupName": "账龄组合", "rows": [
            {"rowId": "fill-d68-g1-1", "segmentKey": "", "agingBand": "1年以内",
             "auditedBalance": 500.0, "lossRate": 0.10, "bookBalance": 0.0},
            {"rowId": "fill-d68-g1-2", "segmentKey": "", "agingBand": "1-2年",
             "auditedBalance": 800.0, "lossRate": 0.20, "bookBalance": 10.0, "archived": True},
        ]},
    ]})
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert wp_value_key(WP, "D6-8-groups", "fill-d68-g1-1", "expectedProvision") in rec_map
    # archived 行不记（同披露推送口径）
    assert wp_value_key(WP, "D6-8-groups", "fill-d68-g1-2", "expectedProvision") not in rec_map
    # 组合聚合只含未归档行：500 × 0.10 = 50
    agg = rec_map[wp_value_key(WP, "D6-8-groups", "_aggregate", "expected-provision-total")]
    assert agg[1] == 50.0


def test_ecl_zero_balance_still_recorded():
    # 余额为 0 ⇒ 应计提 0 / 差异 = −账面：「算了、结果是 0」仍记（同 D1-9 / D2-9 口径）
    responses = _resp(**{"D6-8-single-rows": [
        {"rowId": "s0", "debtorName": "零", "auditedBalance": 0.0, "lossRate": 0.05, "bookBalance": 40.0},
    ]})
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert rec_map[wp_value_key(WP, "D6-8-single-rows", "s0", "expectedProvision")][1] == 0.0
    assert rec_map[wp_value_key(WP, "D6-8-single-rows", "s0", "difference")][1] == -40.0


def test_ecl_missing_row_id_skipped():
    responses = _resp(**{"D6-8-single-rows": [{"debtorName": "无主键", "auditedBalance": 100.0, "lossRate": 0.1}]})
    recs = cvs.records(WP, responses, "D6")
    assert all(":D6-8-single-rows:" not in r[0] or "_aggregate" in r[0] for r in recs)
    assert all(wp_value_key(WP, "D6-8-single-rows", "", "expectedProvision") != r[0] for r in recs)


def test_ecl_no_rows_no_records():
    assert cvs.records(WP, _resp(), "D6") == _only_ratio_none()


def _only_ratio_none():
    return []


# ── 聚合：D6-8 两个合计 ──────────────────────────────────────────────────


def test_ecl_aggregates():
    responses = _resp(**{
        "D6-8-single-rows": [
            {"rowId": "s1", "debtorName": "甲", "auditedBalance": 1000.0, "lossRate": 0.05},
            {"rowId": "s2", "debtorName": "乙", "auditedBalance": 2000.0, "lossRate": 0.02},
        ],
        "D6-8-groups": [
            {"groupId": "g1", "groupName": "组合一", "rows": [
                {"rowId": "g1-1", "agingBand": "1年以内", "auditedBalance": 500.0, "lossRate": 0.10},
            ]},
        ],
    })
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    single_agg = rec_map[wp_value_key(WP, "D6-8-single-rows", "_aggregate", "expected-provision-total")]
    groups_agg = rec_map[wp_value_key(WP, "D6-8-groups", "_aggregate", "expected-provision-total")]
    assert single_agg[1] == 90.0  # 50 + 40
    assert groups_agg[1] == 50.0


# ── 聚合：D6-9 转回 / 核销合计 ───────────────────────────────────────────


def test_d69_aggregates():
    responses = _resp(**{
        "D6-9-reversal-rows": [{"rowId": "r1", "reversalAmount": 80.0}, {"rowId": "r2", "reversalAmount": 20.5}],
        "D6-9-writeoff-rows": [{"rowId": "w1", "writeoffAmount": 40.0}],
    })
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert rec_map[wp_value_key(WP, "D6-9-reversal-rows", "_aggregate", "total")][1] == 100.5
    assert rec_map[wp_value_key(WP, "D6-9-writeoff-rows", "_aggregate", "total")][1] == 40.0


def test_d69_missing_side_not_recorded():
    responses = _resp(**{"D6-9-reversal-rows": [{"rowId": "r1", "reversalAmount": 80.0}]})
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert wp_value_key(WP, "D6-9-reversal-rows", "_aggregate", "total") in rec_map
    assert wp_value_key(WP, "D6-9-writeoff-rows", "_aggregate", "total") not in rec_map


# ── 聚合：D6-6 抽样进度 ──────────────────────────────────────────────────


def test_sampling_progress_recorded():
    responses = _resp(**{
        "D6-6-block1-rows": [{"rowId": "b1"}, {"rowId": "b2"}],
        "D6-6-block2-rows": [{"rowId": "b3"}],
        "D6-6-sampling-params": {"targetSampleSize": 10},
    })
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    progress = rec_map[wp_value_key(WP, "D6-6-sampling-params", "_aggregate", "progress")]
    assert abs(progress[1] - 0.3) < 1e-9  # 3 ÷ 10（不封顶、如实记录）


def test_sampling_progress_zero_target_skipped():
    responses = _resp(**{
        "D6-6-block1-rows": [{"rowId": "b1"}],
        "D6-6-sampling-params": {"targetSampleSize": 0},
    })
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert wp_value_key(WP, "D6-6-sampling-params", "_aggregate", "progress") not in rec_map


def test_sampling_progress_no_sampled_skipped():
    responses = _resp(**{"D6-6-sampling-params": {"targetSampleSize": 10}})
    rec_map = _by_key(cvs.records(WP, responses, "D6"))
    assert wp_value_key(WP, "D6-6-sampling-params", "_aggregate", "progress") not in rec_map


# ── prune 挂接 ───────────────────────────────────────────────────────────


def test_prune_prefixes_d6_includes_new_items():
    prefixes = cvs.prune_prefixes(WP, "D6")
    for item in ("D6-8-single-rows", "D6-8-groups", "D6-9-reversal-rows", "D6-9-writeoff-rows",
                 "D6-6-sampling-params"):
        assert f"wp:{WP}:{item}:" in prefixes