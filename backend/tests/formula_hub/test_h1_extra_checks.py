"""H1 后端勾稽（``h1_extra_checks``）逐条测试：产出 / 三态 / 容差边界 / 方向反证。

样板同 ``test_d6_extra_checks.py``；口径唯一来源 ``tmp_h_formula_review/CHECKS_FINAL.md``。
"""
from __future__ import annotations

import json

from app.services.formula_hub import h1_extra_checks as x
from app.services.formula_hub.h1_value_bindings import SUBJECT_BINDINGS


def _row(row_id="row-c-1", category="房屋及建筑物", begin=1000.0, debit=100.0, credit=50.0,
         end=1050.0, unadjusted=1050.0, aje=0.0, rje=0.0, audited=1050.0):
    return {"rowId": row_id, "category": category, "beginBalance": begin, "debit": debit,
            "credit": credit, "endBalance": end, "unadjusted": unadjusted, "aje": aje,
            "rje": rje, "audited": audited}


def _entries(cost=None, dep=None, impair=None, adj_rows=None):
    out: dict = {}
    if cost is not None:
        out["H1-1-cost-rows"] = json.dumps(cost, ensure_ascii=False)
    if dep is not None:
        out["H1-1-dep-rows"] = json.dumps(dep, ensure_ascii=False)
    if impair is not None:
        out["H1-1-impair-rows"] = json.dumps(impair, ensure_ascii=False)
    if adj_rows is not None:
        out["H1-3-rows"] = json.dumps(adj_rows, ensure_ascii=False)
    return out


def _full(begin=1000.0, debit=100.0, credit=50.0, end=1050.0, audited=1050.0, aje=0.0):
    """三区块行（每层一行）。原值层滚动：end = begin + debit − credit；
    备抵层（累计折旧 / 减值准备）方向相反 ⇒ begin = end + debit − credit（同一组数各层都平衡）。"""
    cost = _row(row_id="row-c-1", begin=begin, debit=debit, credit=credit, end=end,
                audited=audited, aje=aje)
    dep = _row(row_id="row-d-1", begin=end + debit - credit, debit=debit, credit=credit,
               end=end, audited=audited, aje=aje)
    impair = _row(row_id="row-i-1", begin=end + debit - credit, debit=debit, credit=credit,
                  end=end, audited=audited, aje=aje)
    return {"cost": [cost], "dep": [dep], "impair": [impair]}


def _tb_row(code: str, ending: float):
    return {"key": f"H1-note-{code}", "is_total": False, "is_memo": False,
            "ending": ending, "ending_resolved": True}


def _tb_rows(cost=1050.0, dep=1050.0, impair=1050.0):
    return [_tb_row("1601", cost), _tb_row("1602", dep), _tb_row("1603", impair)]


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── h1.triangle（三层滚动核对） ─────────────────────────────────────────────


def test_triangle_consistent():
    f = _full()
    hit = _hit(x.subject_checks(_entries(**f)), x.CHECK_TRIANGLE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_triangle_contra_direction():
    # 备抵层方向相反：inc=credit dec=debit ⇒ begin=100, credit=10, debit=5, end=105 平衡
    f = _full()
    f["dep"] = [_row(row_id="row-d-1", begin=100.0, debit=5.0, credit=10.0, end=105.0)]
    f["impair"] = [dict(f["dep"][0])]
    hit = _hit(x.subject_checks(_entries(**f)), x.CHECK_TRIANGLE)
    assert hit["ok"] is True, hit["message"]


def test_triangle_mismatch():
    f = _full()
    f["cost"] = [_row(row_id="row-c-1", begin=1000.0, debit=100.0, credit=50.0, end=1200.0, audited=1200.0)]
    hit = _hit(x.subject_checks(_entries(**f)), x.CHECK_TRIANGLE)
    assert hit["ok"] is False and hit["diff"] == 150.0


def test_triangle_tolerance_boundary():
    # 差 0.01 恰好等于容差 ⇒ 严格 < 判不通过（前端 Math.abs(difference) < 0.01）
    f = _full()
    f["cost"] = [_row(row_id="row-c-1", begin=1000.0, debit=100.0, credit=50.0, end=1050.01, audited=1050.01)]
    hit = _hit(x.subject_checks(_entries(**f)), x.CHECK_TRIANGLE)
    assert hit["ok"] is False


def test_triangle_missing_block_skipped():
    f = _full()
    del f["impair"]
    _none(x.subject_checks(_entries(**f)), x.CHECK_TRIANGLE)


def test_triangle_bad_json_skipped():
    entries = _entries(cost=[_row()], dep=[_row()], impair=[_row()])
    entries["H1-1-impair-rows"] = "{not json"
    _none(x.subject_checks(entries), x.CHECK_TRIANGLE)


# ── h1.tb_diff（审定合计 ↔ TB 1601/1602/1603） ──────────────────────────────


def test_tb_diff_consistent():
    f = _full(audited=1050.0)
    hit = _hit(x.subject_checks(_entries(**f), _tb_rows()), x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_diff_mismatch():
    f = _full(audited=1050.0)
    hit = _hit(x.subject_checks(_entries(**f), _tb_rows(dep=900.0)), x.CHECK_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 150.0


def test_tb_diff_no_tb_skipped():
    f = _full()
    _none(x.subject_checks(_entries(**f), None), x.CHECK_TB_DIFF)
    _none(x.subject_checks(_entries(**f), []), x.CHECK_TB_DIFF)
    # 试算表在但没有 1603 行
    _none(x.subject_checks(_entries(**f), [_tb_row("1601", 1.0), _tb_row("1602", 1.0)]), x.CHECK_TB_DIFF)


def test_tb_diff_missing_rows_skipped():
    _none(x.subject_checks({"H1-1-cost-rows": json.dumps([_row()])}, _tb_rows()), x.CHECK_TB_DIFF)


# ── h1.aje_rje_check（H1-3 汇总 ↔ 本表 AJE/RJE） ────────────────────────────


def _adj_row(category="账项调整", entry_type="AJE", debit=100.0, credit=0.0):
    return {"category": category, "entryType": entry_type, "debitAmount": debit, "creditAmount": credit}


def test_aje_rje_consistent():
    f = _full()
    # 三区块各 aje=10 ⇒ localAje=30；H1-3 三行账项调整各 10 ⇒ h3Aje=30
    for k in f:
        f[k][0]["aje"] = 10.0
    entries = _entries(**f, adj_rows=[_adj_row(debit=10.0) for _ in range(3)])
    hit = _hit(x.subject_checks(entries), x.CHECK_AJE_RJE)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_aje_rje_mismatch():
    f = _full()
    for k in f:
        f[k][0]["aje"] = 10.0
    entries = _entries(**f, adj_rows=[_adj_row()])  # h3Aje=100 vs localAje=30
    hit = _hit(x.subject_checks(entries), x.CHECK_AJE_RJE)
    assert hit["ok"] is False and hit["diff"] == 70.0


def test_aje_rje_double_threshold():
    # 双门槛：h3 合计为 0（没录 H1-3）时即使 local 非零也不报（前端 hasAjeWarning 要求 |h3|>0.01）
    f = _full()
    for k in f:
        f[k][0]["aje"] = 100.0
    entries = _entries(**f, adj_rows=[_adj_row(debit=0.0, credit=0.0)])  # 有行但金额全 0 ⇒ h3 合计 0
    hit = _hit(x.subject_checks(entries), x.CHECK_AJE_RJE)
    assert hit["ok"] is True, hit["message"]


def test_aje_rje_rje_category():
    # 类别判类照 categoryFromLegacy 收窄版：「报表调整」⇒ RJE；本表三层各 rje=200 ⇒ localRje=600，
    # H1-3 三行报表调整各 200 ⇒ h3Rje=600
    f = _full()
    for k in f:
        f[k][0]["rje"] = 200.0
    entries = _entries(**f, adj_rows=[_adj_row(category="报表调整", entry_type="RJE", debit=200.0)
                                      for _ in range(3)])
    hit = _hit(x.subject_checks(entries), x.CHECK_AJE_RJE)
    assert hit["ok"] is True, hit["message"]


def test_aje_rje_missing_h3_skipped():
    f = _full()
    _none(x.subject_checks(_entries(**f)), x.CHECK_AJE_RJE)


# ── 登记与常量守卫 ───────────────────────────────────────────────────────────


def test_check_bindings_match_module():
    assert dict(SUBJECT_BINDINGS.check_bindings) == {
        "h1-1.triangle-reconciliation": x.CHECK_TRIANGLE,
        "h1-1.difference-rows": x.CHECK_TB_DIFF,
        "h1-1.adjustment-check": x.CHECK_AJE_RJE,
    }
    assert set(x.EXTRA_CHECK_IDS) == {x.CHECK_TRIANGLE, x.CHECK_TB_DIFF, x.CHECK_AJE_RJE}


def test_subject_checks_quiet_and_typed():
    f = _full()
    for c in x.subject_checks(_entries(**f), _tb_rows()):
        assert c["warn"] is False and isinstance(c["diff"], float) and c["message"]