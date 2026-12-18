"""H5 后端勾稽（``h5_extra_checks``）逐条测试：产出 / 三态 / 容差边界。

样板同 ``test_d6_extra_checks.py``；口径唯一来源 ``tmp_h_formula_review/CHECKS_FINAL.md``。
H5-2 侧键（``H5-2-cost-total``）与 ``H5-12-depletion-total`` 写入方未确证 ⇒ 键缺不产出属预期。
"""
from __future__ import annotations

from app.services.formula_hub import h5_extra_checks as x
from app.services.formula_hub.h5_value_bindings import SUBJECT_BINDINGS


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── h5.detail_cross（H5-1 审定合计 ↔ H5-2 明细期末合计） ─────────────────────


def test_detail_cross_consistent():
    entries = {"H5-1-cost-total": "1000000", "H5-2-cost-total": "1000000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_detail_cross_mismatch():
    entries = {"H5-1-cost-total": "1000000", "H5-2-cost-total": "950000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is False and hit["diff"] == 50000.0


def test_detail_cross_tolerance_boundary():
    # 差 0.01 恰好等于容差 ⇒ 严格 < 判不通过
    entries = {"H5-1-cost-total": "1000000.01", "H5-2-cost-total": "1000000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is False


def test_detail_cross_missing_right_key_skipped():
    # H5-2-cost-total 写入方未确证 ⇒ 真库里恒缺 ⇒ 不产出（上线初期预期）
    _none(x.subject_checks({"H5-1-cost-total": "1000000"}), x.CHECK_DETAIL_CROSS)
    _none(x.subject_checks({"H5-2-cost-total": "1000000"}), x.CHECK_DETAIL_CROSS)
    _none(x.subject_checks({}), x.CHECK_DETAIL_CROSS)
    _none(x.subject_checks({"H5-1-cost-total": ""}), x.CHECK_DETAIL_CROSS)


def test_detail_cross_zero_recorded_not_skipped():
    # 键存在且值为 0（前端「键缺失当 0」但后端区分「记了 0」与「没有键」）⇒ 产出
    entries = {"H5-1-cost-total": "0", "H5-2-cost-total": "0"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DETAIL_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0


# ── h5.depletion（累计折耗本期贷方 ↔ 折耗计提合计） ──────────────────────────


def test_depletion_consistent():
    entries = {"H5-1-depletion-credit": "300000", "H5-12-depletion-total": "300000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DEPLETION)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_depletion_credit_over_calc():
    entries = {"H5-1-depletion-credit": "350000", "H5-12-depletion-total": "300000"}
    hit = _hit(x.subject_checks(entries), x.CHECK_DEPLETION)
    assert hit["ok"] is False and hit["diff"] == 50000.0


def test_depletion_missing_keys_skipped():
    _none(x.subject_checks({"H5-1-depletion-credit": "300000"}), x.CHECK_DEPLETION)
    _none(x.subject_checks({"H5-12-depletion-total": "300000"}), x.CHECK_DEPLETION)


# ── 登记与常量守卫 ───────────────────────────────────────────────────────────


def test_check_bindings_match_module():
    # h5-2.adjudication-vs-detail 是 h5-1 的镜像 ⇒ 共用一条勾稽
    assert dict(SUBJECT_BINDINGS.check_bindings) == {
        "h5-1.adjudication-vs-detail": x.CHECK_DETAIL_CROSS,
        "h5-2.adjudication-vs-detail": x.CHECK_DETAIL_CROSS,
        "h5-12.depletion-reconcile": x.CHECK_DEPLETION,
    }
    assert set(x.EXTRA_CHECK_IDS) == {x.CHECK_DETAIL_CROSS, x.CHECK_DEPLETION}