"""H2 后端勾稽（``h2_extra_checks``）逐条测试：产出 / 三态 / 容差边界 / 回退链。

样板同 ``test_d6_extra_checks.py``；口径唯一来源 ``tmp_h_formula_review/CHECKS_FINAL.md``。
"""
from __future__ import annotations

import json

from app.services.formula_hub import h2_extra_checks as x
from app.services.formula_hub.h2_value_bindings import SUBJECT_BINDINGS


def _detail_row(end_audited=1050.0, cip_end=0.0):
    return {"rowId": "r1", "name": "厂房", "endAudited": end_audited, "cipEnd": cip_end}


def _adj_row(end_unadjusted=1000.0, end_adjustment=50.0, end_audited=0.0):
    return {"rowId": "a1", "name": "厂房", "endUnadjusted": end_unadjusted,
            "endAdjustment": end_adjustment, "endAudited": end_audited}


def _entries(detail=None, adj=None):
    out: dict = {}
    if detail is not None:
        out["H2-2-rows"] = json.dumps(detail, ensure_ascii=False)
    if adj is not None:
        out["H2-1-rows"] = json.dumps(adj, ensure_ascii=False)
    return out


def _tb_row(code: str, ending: float):
    return {"key": f"H2-note-{code}", "is_total": False, "is_memo": False,
            "ending": ending, "ending_resolved": True}


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── h2.detail_cross（H2-2 明细期末 ↔ H2-1 审定合计） ────────────────────────


def test_detail_cross_consistent():
    entries = _entries(detail=[_detail_row()], adj=[_adj_row()])
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_detail_cross_adj_fallback():
    # H2-1 侧 endAudited=0 时回退 endUnadjusted + endAdjustment（前端 crossValidationH1 同式）
    entries = _entries(detail=[_detail_row(end_audited=1050.0)],
                       adj=[_adj_row(end_unadjusted=1000.0, end_adjustment=50.0, end_audited=0.0)])
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True, hit["message"]


def test_detail_cross_detail_fallback_cip_end():
    # H2-2 侧 endAudited=0 时回退 cipEnd（前端 h22Totals 同式）
    entries = _entries(detail=[_detail_row(end_audited=0.0, cip_end=1050.0)],
                       adj=[_adj_row(end_audited=1050.0)])
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True, hit["message"]


def test_detail_cross_mismatch():
    entries = _entries(detail=[_detail_row(end_audited=900.0)], adj=[_adj_row(end_audited=1050.0)])
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is False and hit["diff"] == -150.0


def test_detail_cross_tolerance_boundary():
    # 差 0.01 恰好等于容差 ⇒ 严格 < 判不通过
    entries = _entries(detail=[_detail_row(end_audited=1050.01)], adj=[_adj_row(end_audited=1050.0)])
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is False


def test_detail_cross_missing_keys_skipped():
    _none(x.subject_checks(_entries(detail=[_detail_row()]), ), x.CHECK_DETAIL_CROSS)
    _none(x.subject_checks(_entries(adj=[_adj_row()])), x.CHECK_DETAIL_CROSS)
    entries = _entries(detail=[_detail_row()], adj=[_adj_row()])
    entries["H2-1-rows"] = "{not json"
    _none(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)


# ── h2.tb_diff（在建工程审定 ↔ TB 1604） ─────────────────────────────────────


def test_tb_diff_consistent():
    entries = _entries(adj=[_adj_row(end_audited=1050.0)])
    hit = _hit(x.subject_checks(entries, [_tb_row("1604", 1050.0)]), x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_diff_uses_audited_only():
    # 前端「TB 审定 0 回退未审」是编制期兜底；后端按审定数一条口径（CHECKS_FINAL 已裁决）
    entries = _entries(adj=[_adj_row(end_unadjusted=1000.0, end_adjustment=50.0, end_audited=0.0)])
    hit = _hit(x.subject_checks(entries, [_tb_row("1604", 1050.0)]), x.CHECK_TB_DIFF)
    assert hit["ok"] is True, hit["message"]


def test_tb_diff_mismatch():
    entries = _entries(adj=[_adj_row(end_audited=1050.0)])
    hit = _hit(x.subject_checks(entries, [_tb_row("1604", 900.0)]), x.CHECK_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 150.0


def test_tb_diff_no_data_skipped():
    entries = _entries(adj=[_adj_row(end_audited=1050.0)])
    _none(x.subject_checks(entries, None), x.CHECK_TB_DIFF)
    _none(x.subject_checks(entries, [_tb_row("1605", 1.0)]), x.CHECK_TB_DIFF)  # 没有 1604 行
    _none(x.subject_checks(_entries(), [_tb_row("1604", 1.0)]), x.CHECK_TB_DIFF)  # 行键缺失


# ── 登记与常量守卫 ───────────────────────────────────────────────────────────


def test_check_bindings_match_module():
    assert dict(SUBJECT_BINDINGS.check_bindings) == {
        "h2-2.cross-validation-h1": x.CHECK_DETAIL_CROSS,
        "h2-1.tb-compare-rows": x.CHECK_TB_DIFF,
    }
    assert set(x.EXTRA_CHECK_IDS) == {x.CHECK_DETAIL_CROSS, x.CHECK_TB_DIFF}