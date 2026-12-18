"""H8 后端勾稽（``h8_extra_checks``）逐条测试：产出 / 三态 / 回退链 / 孪生键口径。

样板同 ``test_d6_extra_checks.py``；口径唯一来源 ``tmp_h_formula_review/CHECKS_FINAL.md``。
🔴 dep_reconcile 右键读 ``H8-1-dep-current-provision``（孪生口径），不读 ``H8-1-dep-provision``
（真库不存在，读了恒 0=假绿）——有专门反证用例钉住。
"""
from __future__ import annotations

import json

from app.services.formula_hub import h8_extra_checks as x
from app.services.formula_hub.h8_value_bindings import SUBJECT_BINDINGS


def _detail_row(initial=None, cost_end_aud=None, rou=None):
    row: dict = {}
    if initial is not None:
        row["initialAmount"] = initial
    if cost_end_aud is not None:
        row["costEndAud"] = cost_end_aud
    if rou is not None:
        row["rouAmount"] = rou
    return row


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── h8.detail_cross（H8-1 原值审定合计 ↔ H8-2 明细入账值合计） ────────────────


def test_detail_cross_consistent_via_summary():
    entries = {"H8-1-cost-audited-total": "500000", "H8-2-initial-total": "500000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_detail_cross_summary_zero_falls_back_to_rows():
    # 汇总键为 0 也走回退（前端 _getResponseNumAny 语义）⇒ 从行现算
    entries = {"H8-1-cost-audited-total": "500000", "H8-2-initial-total": "0",
               "H8-2-rows": json.dumps([_detail_row(initial=300000), _detail_row(initial=200000)])}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True, hit["message"]


def test_detail_cross_row_fallback_chain():
    # 行内 nullish 回退：initialAmount 缺 ⇒ costEndAud；再缺 ⇒ rouAmount；0 不回退
    rows = [_detail_row(cost_end_aud=200000), _detail_row(rou=100000), _detail_row(initial=0, cost_end_aud=999)]
    entries = {"H8-1-cost-audited-total": "300000",
               "H8-2-rows": json.dumps(rows)}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True, hit["message"]  # 200000 + 100000 + 0（initial=0 不回退）


def test_detail_cross_mismatch():
    entries = {"H8-1-cost-audited-total": "500000", "H8-2-initial-total": "450000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is False and hit["diff"] == 50000.0


def test_detail_cross_missing_keys_skipped():
    _none(x.subject_checks({"H8-2-initial-total": "500000"}), x.CHECK_DETAIL_CROSS)  # 左键缺
    _none(x.subject_checks({"H8-1-cost-audited-total": "500000"}), x.CHECK_DETAIL_CROSS)  # 右侧全缺
    entries = {"H8-1-cost-audited-total": "500000", "H8-2-rows": "{not json"}
    _none(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)


# ── h8.dep_reconcile（H8-8 折旧合计 ↔ H8-1 累计折旧本期计提） ────────────────


def test_dep_reconcile_consistent():
    entries = {"H8-8-depreciation-total": "80000", "H8-1-dep-current-provision": "80000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DEP_RECONCILE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_dep_reconcile_alias_fallback():
    # 主键缺 ⇒ 旧兼容键 H8-8-dep-total
    entries = {"H8-8-dep-total": "80000", "H8-1-dep-current-provision": "80000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DEP_RECONCILE)
    assert hit["ok"] is True, hit["message"]


def test_dep_reconcile_reads_twin_key_not_legacy():
    # 🔴 反证：只有 H8-1-dep-provision（真库不存在的键）⇒ 不产出；若代码误读该键会恒 0 假绿产出
    entries = {"H8-8-depreciation-total": "80000", "H8-1-dep-provision": "80000"}
    _none(x.subject_checks(entries), x.CHECK_DEP_RECONCILE)


def test_dep_reconcile_mismatch():
    entries = {"H8-8-depreciation-total": "80000", "H8-1-dep-current-provision": "75000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DEP_RECONCILE)
    assert hit["ok"] is False and hit["diff"] == 5000.0


def test_dep_reconcile_missing_keys_skipped():
    _none(x.subject_checks({"H8-1-dep-current-provision": "80000"}), x.CHECK_DEP_RECONCILE)
    _none(x.subject_checks({"H8-8-depreciation-total": "80000"}), x.CHECK_DEP_RECONCILE)


# ── 登记与常量守卫 ───────────────────────────────────────────────────────────


def test_check_bindings_match_module():
    assert dict(SUBJECT_BINDINGS.check_bindings) == {
        "h8-1.adjudication-vs-detail": x.CHECK_DETAIL_CROSS,
        "h8-8.h81-dep-reconcile": x.CHECK_DEP_RECONCILE,
    }
    assert set(x.EXTRA_CHECK_IDS) == {x.CHECK_DETAIL_CROSS, x.CHECK_DEP_RECONCILE}