"""D5 extra_checks 守卫测试（2026-12-16 P1a）：覆盖 ``d5_extra_checks.py`` 的两项勾稽。
每项测三条路径：一致 / 不一致 / 缺数据不产出；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d5_adjudication as m
from app.services.formula_hub import d5_extra_checks as x
from app.services.formula_hub.d5_value_bindings import SUBJECT_BINDINGS


def _entries(detail_rows=None, adj_rows=None):
    out: dict = {}
    if detail_rows is not None:
        out[m.DETAIL_ITEM] = json.dumps(detail_rows, ensure_ascii=False)
    if adj_rows is not None:
        out["D5-3-rows"] = json.dumps(adj_rows, ensure_ascii=False)
    return out


def _tb_row(ending=0.0, opening=0.0, resolved=True):
    return {"is_total": False, "contra": False, "ending": ending, "ending_resolved": resolved,
            "opening": opening, "opening_resolved": resolved}


def _detail_row(row_id="r1", category="应收票据", name="甲", prior=100.0, increase=20.0, decrease=0.0,
                reclass=0.0, end_aje=0.0, end_rje=0.0):
    """完整明细行（缺列会被 ``parse_num`` 当 0；期末未审/审定按 :func:`recalc_row` 同式给全）。

    ``endAudited`` 是行上的原始列（前端 ``ociDiffMessage`` 直接 ``parseNum(row.endAudited)``），必须显式写。
    """
    balance = prior + increase - decrease
    unadjusted = balance + reclass
    end_unadjusted = unadjusted + end_aje + end_rje
    return {"rowId": row_id, "category": category, "itemName": name, "priorUnadjusted": prior,
            "priorAje": 0, "priorRje": 0, "periodIncrease": increase, "periodDecrease": decrease,
            "entityReclass": reclass, "endUnadjusted": unadjusted, "endAje": end_aje, "endRje": end_rje,
            "endAudited": end_unadjusted}


# ── d5-1.trial-balance-diff（公允价值合计审定 − TB 1124） ─────────────────


def test_tb_diff_consistent():
    # 无 D5-4 行 ⇒ OCI 走手工格（0），公允价值合计期末审定 = 小计期末审定 = 100+20−0 = 120
    entries = _entries(detail_rows=[_detail_row()])
    checks = x.subject_checks(entries, [_tb_row(ending=120.0)])
    hit = [c for c in checks if c["check_id"] == x.CHECK_TB_DIFF]
    assert len(hit) == 1 and hit[0]["ok"] is True and hit[0]["diff"] == 0.0
    assert hit[0]["warn"] is False


def test_tb_diff_mismatch():
    entries = _entries(detail_rows=[_detail_row(category="应收账款", name="乙")])
    checks = x.subject_checks(entries, [_tb_row(ending=99.0)])
    hit = [c for c in checks if c["check_id"] == x.CHECK_TB_DIFF][0]
    assert hit["ok"] is False and hit["diff"] == 21.0  # 120 − 99


def test_tb_diff_no_data_skipped():
    # 明细没有行 / 试算表没取到 / 试算表行没解析到数 ⇒ 不产出
    assert all(c["check_id"] != x.CHECK_TB_DIFF for c in x.subject_checks(_entries(), [_tb_row(ending=1.0)]))
    entries = _entries(detail_rows=[_detail_row()])
    assert all(c["check_id"] != x.CHECK_TB_DIFF for c in x.subject_checks(entries, None))
    assert all(c["check_id"] != x.CHECK_TB_DIFF for c in x.subject_checks(entries, [_tb_row(resolved=False)]))


# ── d5-3.check-balance（Σ借 = Σ贷 ±0.01） ─────────────────────────────────


def test_check_balance_balanced():
    entries = _entries(adj_rows=[{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.0},
                                 {"rowId": "a2", "debitAmount": 0.5, "creditAmount": 0.5}])
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_BALANCE][0]
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_check_balance_imbalanced():
    entries = _entries(adj_rows=[{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 90.0}])
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_BALANCE][0]
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_check_balance_within_tolerance():
    # |diff| < 0.01 仍算平衡（前端 Math.abs(balanceDiff) < 0.01）
    entries = _entries(adj_rows=[{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.005}])
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_BALANCE][0]
    assert hit["ok"] is True


def test_check_balance_no_rows_skipped():
    assert all(c["check_id"] != x.CHECK_BALANCE for c in x.subject_checks(_entries(), None))


# ── d5-4.oci-diff（D5-2 期末审定合计 − D5-4 票面合计） ─────────────────────


def _fv_row(row_id="f1", name="票据A", face=100.0, rate=0.05):
    return {"rowId": row_id, "itemName": name, "faceValue": face, "discountRate": rate,
            "maturityDate": "2026-06-30", "measurementDate": "2025-12-31"}


def test_oci_diff_covered():
    # 明细期末审定 120（100+20−0）；票面合计 120 ⇒ 差额 0 ⇒ 不产出（前端 |diff|<0.01 不提示）
    entries = _entries(detail_rows=[_detail_row()], adj_rows=None)
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row(face=120.0)], ensure_ascii=False)
    assert all(c["check_id"] != x.CHECK_OCI_DIFF for c in x.subject_checks(entries, None))


def test_oci_diff_uncovered_positive():
    # 明细期末审定 120；票面合计 50 ⇒ 差 70（有明细没测算公允价值）⇒ ok=False、diff=70
    entries = _entries(detail_rows=[_detail_row()])
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row(face=50.0)], ensure_ascii=False)
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_OCI_DIFF][0]
    assert hit["ok"] is False and hit["diff"] == 70.0 and hit["warn"] is False
    assert "少 70.00" in hit["message"]


def test_oci_diff_over_covered_negative():
    # 明细期末审定 120；票面合计 150 ⇒ 差 −30（票面多录或重复测算）⇒ diff 记负数
    entries = _entries(detail_rows=[_detail_row()])
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row(face=150.0)], ensure_ascii=False)
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_OCI_DIFF][0]
    assert hit["ok"] is False and hit["diff"] == -30.0
    assert "多 30.00" in hit["message"]


def test_oci_diff_no_fv_rows_skipped():
    # D5-4 没有行 ⇒ 不产出（OCI 走手工录入，同前端 rows.length === 0）
    entries = _entries(detail_rows=[_detail_row()])
    assert all(c["check_id"] != x.CHECK_OCI_DIFF for c in x.subject_checks(entries, None))


# ── d5-4.rate-reasonability（逐行 vs 票面加权平均 ±200bp） ─────────────────


def test_rate_reasonability_ok():
    # 两行利率一致（5% / 5.5% 加权平均≈5.2%，偏离均 ≤ 0.02）⇒ ok=True
    entries = _entries()
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row("f1", face=100.0, rate=0.05),
                                             _fv_row("f2", face=100.0, rate=0.055)], ensure_ascii=False)
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_RATE_REASONABILITY][0]
    assert hit["ok"] is True and hit["warn"] is False


def test_rate_reasonability_warns():
    # 加权平均 = (100×0.03 + 900×0.10)/1000 = 0.093；第一行偏离 0.063 > 0.02 ⇒ ok=False，diff 记最大偏离
    entries = _entries()
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row("f1", face=100.0, rate=0.03),
                                             _fv_row("f2", face=900.0, rate=0.10)], ensure_ascii=False)
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_RATE_REASONABILITY][0]
    assert hit["ok"] is False and hit["diff"] == 0.063
    assert "1 行" in hit["message"]


def test_rate_reasonability_no_rates_ok():
    # 全部行利率为 0 ⇒ 没有可比基准 ⇒ ok=True（不产出预警）
    entries = _entries()
    entries[m.FAIR_VALUE_ITEM] = json.dumps([_fv_row(face=100.0, rate=0.0)], ensure_ascii=False)
    hit = [c for c in x.subject_checks(entries, None) if c["check_id"] == x.CHECK_RATE_REASONABILITY][0]
    assert hit["ok"] is True


def test_rate_reasonability_no_rows_skipped():
    assert all(c["check_id"] != x.CHECK_RATE_REASONABILITY for c in x.subject_checks(_entries(), None))


# ── 登记一致性 ────────────────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """CHECK_BINDINGS 的值必须是本模块产出的 check_id（守卫钉两边相等）。"""
    for meta_id, check_id in SUBJECT_BINDINGS.check_bindings.items():
        assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        assert meta_id not in SUBJECT_BINDINGS.realtime, f"{meta_id} 既有勾稽又留 REALTIME"


def test_check_ids_cover_bindings():
    """每条勾稽绑定都登记了（没有产出后忘了绑）。"""
    bound = set(SUBJECT_BINDINGS.check_bindings.values())
    assert bound == set(x.EXTRA_CHECK_IDS)