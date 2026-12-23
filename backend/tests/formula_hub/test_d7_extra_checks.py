"""D7 extra_checks 守卫测试（spec d-cycle-formula-second-tier-closure R1，2026-12-17）：
覆盖 ``d7_extra_checks.py`` 的六条勾稽。每条测：一致 / 不一致 / 缺数据不产出（+ 边界容差）；
另钉 CHECK_BINDINGS 与 CHECK_* 常量一致、REALTIME 不回流。

口径证据 ``tmp_d_cycle_verification/D7_FACTS.md``：容差逐条不同（strict 0.005 / loose 0.01 含等号），
``d7.adjustment_balance`` 复用聚合器判定（≤0.01 非严格小于）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d7_adjudication as m
from app.services.formula_hub import d7_extra_checks as x
from app.services.formula_hub.d7_value_bindings import SUBJECT_BINDINGS

SEGS = [("within1", "1年以内", 0), ("y1to2", "1-2年", 366), ("y2to3", "2-3年", 731), ("over3", "3年以上", 1096)]


def _entries(detail_rows=None, **kw):
    out: dict = {}
    if detail_rows is not None:
        out[m.DETAIL_ITEM] = json.dumps(detail_rows, ensure_ascii=False)
    out.update(kw)
    return out


def _detail_row(row_id="r1", nature="预收货款", prior=100.0, end_unadjusted=150.0,
                end_aje=0.0, end_rje=0.0, aging_audited=None, aging_prior=None):
    """完整明细行（Q/R/S/T 是模型映射列，必须显式给全；账龄盒按段 key 给）。"""
    end_audited = end_unadjusted + end_aje + end_rje
    return {"rowId": row_id, "companyName": f"公司{row_id}", "natureType": nature,
            "priorUnadjusted": prior, "priorAje": 0, "priorRje": 0, "priorAudited": prior,
            "endUnadjusted": end_unadjusted, "endAje": end_aje, "endRje": end_rje, "endAudited": end_audited,
            "agingPrior": aging_prior if aging_prior is not None else {"within1": prior},
            "agingAudited": aging_audited if aging_audited is not None else {"within1": end_audited}}


def _tb_row(ending=0.0, resolved=True):
    return {"is_total": False, "contra": False, "ending": ending, "ending_resolved": resolved,
            "opening": 0.0, "opening_resolved": resolved}


def _hit(checks, check_id):
    return [c for c in checks if c["check_id"] == check_id]


def _run(entries, tb_rows=None):
    return x.subject_checks(entries, tb_rows)


# ── d7.aging_tb_diff（账龄合计期末审定 ↔ 试算平衡表数） ────────────────────


def test_aging_tb_diff_consistent():
    # 明细期末审定 150；手工格 TB 150 ⇒ 差 0
    entries = _entries(detail_rows=[_detail_row()], **{m.TB_CURRENT: "150"})
    hit = _hit(_run(entries), x.CHECK_AGING_TB_DIFF)[0]
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_aging_tb_diff_mismatch_and_tb_rows_fallback():
    # 手工格缺 ⇒ 退 tb_rows 2205 行（key 以 -note-2205 结尾）
    entries = _entries(detail_rows=[_detail_row()])
    tb = [{"key": "tb-note-2205", **_tb_row(ending=120.0)}]
    hit = _hit(_run(entries, tb), x.CHECK_AGING_TB_DIFF)[0]
    assert hit["ok"] is False and hit["diff"] == 30.0  # 150 − 120


def test_aging_tb_diff_boundary_strict():
    # 容差 < 0.005：差 0.004 一致、差 0.006 不一致（round 2 后 0.01 必不一致）
    entries = _entries(detail_rows=[_detail_row()], **{m.TB_CURRENT: "150.004"})
    assert _hit(_run(entries), x.CHECK_AGING_TB_DIFF)[0]["ok"] is True
    entries2 = _entries(detail_rows=[_detail_row()], **{m.TB_CURRENT: "150.006"})
    hit2 = _hit(_run(entries2), x.CHECK_AGING_TB_DIFF)[0]
    # round(0.006, 2) = 0.01 ⇒ < 0.005 不成立 ⇒ 不一致
    assert hit2["ok"] is False


def test_aging_tb_diff_no_data_skipped():
    # 明细没有行 ⇒ 不产出；明细有行但 TB 两级都缺 ⇒ 不产出（宁缺勿造）
    assert not _hit(_run(_entries()), x.CHECK_AGING_TB_DIFF)
    assert not _hit(_run(_entries(detail_rows=[_detail_row()])), x.CHECK_AGING_TB_DIFF)
    # tb_rows 行没解析到数 ⇒ 不产出
    tb = [{"key": "tb-note-2205", **_tb_row(resolved=False)}]
    assert not _hit(_run(_entries(detail_rows=[_detail_row()]), tb), x.CHECK_AGING_TB_DIFF)


# ── d7.cross_validation（性质小计 ↔ 账龄合计） ─────────────────────────────


def test_cross_validation_consistent():
    hit = _hit(_run(_entries(detail_rows=[_detail_row()])), x.CHECK_CROSS_VALIDATION)[0]
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_cross_validation_mismatch():
    # 账龄盒与期末审定不等 ⇒ nature.subtotal 150 − aging.total 0 = 150
    entries = _entries(detail_rows=[_detail_row(aging_audited={})])
    hit = _hit(_run(entries), x.CHECK_CROSS_VALIDATION)[0]
    assert hit["ok"] is False and hit["diff"] == 150.0 and hit["warn"] is False


def test_cross_validation_boundary_loose():
    # 容差 ≤ 0.01 含等号：差 0.01 一致、差 0.02 不一致
    row = _detail_row(aging_audited={"within1": 149.99})  # 账龄 149.99 ⇒ 差 0.01
    assert _hit(_run(_entries(detail_rows=[row])), x.CHECK_CROSS_VALIDATION)[0]["ok"] is True
    row2 = _detail_row(aging_audited={"within1": 149.98})
    assert _hit(_run(_entries(detail_rows=[row2])), x.CHECK_CROSS_VALIDATION)[0]["ok"] is False


def test_cross_validation_no_detail_skipped():
    assert not _hit(_run(_entries()), x.CHECK_CROSS_VALIDATION)


# ── d7.detail_tb_check（D7-2 明细合计 ↔ 试算平衡表 2205） ───────────────────
# 试算平衡表数与 D7-1 账龄核对同源：D7-1 审定表的试算表锚点（m.TB_CURRENT / m.TB_PRIOR）优先，其次 tb_rows。


def test_detail_tb_check_consistent():
    entries = _entries(detail_rows=[_detail_row()], **{m.TB_PRIOR: "100", m.TB_CURRENT: "150"})
    checks = _run(entries)
    # 两期都一致 ⇒ 产出一条 ok=True
    hits = _hit(checks, x.CHECK_DETAIL_TB_CHECK)
    assert len(hits) == 1 and hits[0]["ok"] is True


def test_detail_tb_check_mismatch_reports_worse_side():
    # 期初一致、期末差 20 ⇒ 优先报不一致的那期
    entries = _entries(detail_rows=[_detail_row()], **{m.TB_PRIOR: "100", m.TB_CURRENT: "130"})
    hit = _hit(_run(entries), x.CHECK_DETAIL_TB_CHECK)[0]
    assert hit["ok"] is False and hit["diff"] == 20.0 and "期末" in hit["message"]


def test_detail_tb_check_tb_rows_fallback_both_periods():
    # 锚点缺 ⇒ 退 tb_rows 2205 行：期末取 ending、期初取 opening
    tb = [{"key": "tb-note-2205", **_tb_row(ending=150.0), "opening": 90.0}]
    hit = _hit(_run(_entries(detail_rows=[_detail_row()]), tb), x.CHECK_DETAIL_TB_CHECK)[0]
    assert hit["ok"] is False and hit["diff"] == 10.0 and "期初" in hit["message"]  # 期初 100 − 90


def test_detail_tb_check_compares_only_available_period():
    # 只有期末锚点、tb_rows 没给 ⇒ 只比期末（期初不按 0 比）
    entries = _entries(detail_rows=[_detail_row()], **{m.TB_CURRENT: "150"})
    hits = _hit(_run(entries), x.CHECK_DETAIL_TB_CHECK)
    assert len(hits) == 1 and hits[0]["ok"] is True and "期末" in hits[0]["message"]
    # tb_rows 期初没解析到 ⇒ 期初同样不比
    tb = [{"key": "tb-note-2205", **_tb_row(ending=150.0), "opening_resolved": False}]
    hit = _hit(_run(_entries(detail_rows=[_detail_row()]), tb), x.CHECK_DETAIL_TB_CHECK)[0]
    assert hit["ok"] is True and "期末" in hit["message"]


def test_detail_tb_check_missing_tb_not_treated_as_zero():
    # 两期试算表数都取不到 ⇒ 不产出（原先按 0 比 ⇒ 差额 = 明细合计、恒判不一致）
    assert not _hit(_run(_entries(detail_rows=[_detail_row()])), x.CHECK_DETAIL_TB_CHECK)


def test_detail_tb_check_ignores_unwritten_page_keys():
    """``D7-2-tb-priorAudited`` / ``-currentAudited`` 全仓没有写入方：即使出现也不当试算平衡表数用。"""
    entries = _entries(detail_rows=[_detail_row()],
                       **{"D7-2-tb-priorAudited": "100", "D7-2-tb-currentAudited": "150"})
    assert not _hit(_run(entries), x.CHECK_DETAIL_TB_CHECK)


def test_detail_tb_check_no_detail_skipped():
    entries = _entries(**{m.TB_PRIOR: "0", m.TB_CURRENT: "0"})
    assert not _hit(_run(entries), x.CHECK_DETAIL_TB_CHECK)


# ── d7.debit_split_diff / d7.credit_split_diff（D7-4 分拆 ↔ TB total） ─────


def test_split_diff_consistent_and_direction():
    # 方向 = total − Σrows：total 200、rows Σ 200 ⇒ 0
    entries = _entries(**{"D7-4-debit-total": "200",
                          "D7-4-debit-rows": json.dumps([{"amount": 120}, {"amount": 80}])})
    hit = _hit(_run(entries), x.CHECK_DEBIT_SPLIT_DIFF)[0]
    assert hit["ok"] is True and hit["diff"] == 0.0
    # total 200、Σ 150 ⇒ 差 50（total 侧大 ⇒ 正）
    entries2 = _entries(**{"D7-4-credit-total": "200",
                           "D7-4-credit-rows": json.dumps([{"amount": 150}])})
    hit2 = _hit(_run(entries2), x.CHECK_CREDIT_SPLIT_DIFF)[0]
    assert hit2["ok"] is False and hit2["diff"] == 50.0 and hit2["warn"] is False


def test_split_diff_missing_side_skipped():
    # total 缺 / rows 缺 / 都缺 ⇒ 各自不产出
    assert not _hit(_run(_entries(**{"D7-4-debit-rows": json.dumps([{"amount": 1}])})), x.CHECK_DEBIT_SPLIT_DIFF)
    assert not _hit(_run(_entries(**{"D7-4-debit-total": "1"})), x.CHECK_DEBIT_SPLIT_DIFF)
    assert not _hit(_run(_entries()), x.CHECK_DEBIT_SPLIT_DIFF)


# ── d7.adjustment_balance（D7-3 借贷平衡 ≤ 0.01） ──────────────────────────


def test_adjustment_balance_balanced_and_boundary():
    entries = _entries(**{"D7-3-rows": json.dumps([{"debitAmount": 100.0, "creditAmount": 100.0},
                                                   {"debitAmount": 0.005, "creditAmount": 0.0}])})
    hit = _hit(_run(entries), x.CHECK_ADJUSTMENT_BALANCE)[0]
    assert hit["ok"] is True  # Σ借 100.005 − Σ贷 100 = 0.005 ≤ 0.01
    # 差 0.01 含等号仍平衡；差 0.02 不平衡（与聚合器同判定，勿改成严格小于）
    e2 = _entries(**{"D7-3-rows": json.dumps([{"debitAmount": 100.01, "creditAmount": 100.0}])})
    assert _hit(_run(e2), x.CHECK_ADJUSTMENT_BALANCE)[0]["ok"] is True
    e3 = _entries(**{"D7-3-rows": json.dumps([{"debitAmount": 100.02, "creditAmount": 100.0}])})
    hit3 = _hit(_run(e3), x.CHECK_ADJUSTMENT_BALANCE)[0]
    assert hit3["ok"] is False and hit3["diff"] == 0.02


def test_adjustment_balance_no_rows_skipped():
    assert not _hit(_run(_entries()), x.CHECK_ADJUSTMENT_BALANCE)
    assert not _hit(_run(_entries(**{"D7-3-rows": "[]"})), x.CHECK_ADJUSTMENT_BALANCE)


# ── 登记一致性 ────────────────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """CHECK_BINDINGS 的值必须是本模块产出的 check_id；有勾稽的 id 不得留 REALTIME。"""
    for meta_id, check_id in SUBJECT_BINDINGS.check_bindings.items():
        assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        assert meta_id not in SUBJECT_BINDINGS.realtime, f"{meta_id} 既有勾稽又留 REALTIME"
    # 五条已登记映射（d7.adjustment_balance 无元数据 id，只留痕 detail.checks）
    assert SUBJECT_BINDINGS.check_bindings == {
        "d7-1.trial-balance-diff": "d7.aging_tb_diff",
        "d7-1.cross-validation": "d7.cross_validation",
        "d7-2.tb-check": "d7.detail_tb_check",
        "d7-4.debit-split-diff": "d7.debit_split_diff",
        "d7-4.credit-split-diff": "d7.credit_split_diff",
    }


def test_no_prior_aging_tb_check():
    """裁定不建 d7.aging_tb_diff_prior（前端只有期末权威）：常量与产出都不得出现。"""
    assert "d7.aging_tb_diff_prior" not in x.EXTRA_CHECK_IDS
    assert not any("prior" in c["check_id"] for c in
                   _run(_entries(detail_rows=[_detail_row()], **{m.TB_CURRENT: "1"})))


def test_mutation_check_ids_cover_produced():
    """变异反证：把一条 EXTRA_CHECK_IDS 的产出 id 从常量里删 ⇒ 登记一致性判据红（防恒产出无登记）。"""
    # 只给期初锚点：detail_tb_check 比期初产出；aging_tb_check 只比期末、tb_rows 行没有 key 匹配不上 ⇒ 不产出
    entries = _entries(detail_rows=[_detail_row()], **{"D7-3-rows": json.dumps([{"debitAmount": 1, "creditAmount": 2}]),
                                                       m.TB_PRIOR: "0"})
    produced = {c["check_id"] for c in _run(entries, [_tb_row(ending=150.0)])}
    assert produced == set(x.EXTRA_CHECK_IDS) - {x.CHECK_AGING_TB_DIFF, x.CHECK_DEBIT_SPLIT_DIFF,
                                                  x.CHECK_CREDIT_SPLIT_DIFF}