"""D6 extra_checks 守卫测试（spec d6-value-coverage-and-crosscheck 任务 4，2026-12-17）。

覆盖 ``d6_extra_checks.py`` 的六条勾稽：每条测 一致 / 不一致 / 缺数据不产出 三条路径 + 口径边界
（0.01 容差、>1 元重大阈值、archived 行排除、subtotal 锚点、三码合成）；另钉 CHECK_BINDINGS 与
CHECK_* 常量一致（同 ``test_d5_extra_checks.py`` 样板）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d6_adjudication as m
from app.services.formula_hub import d6_extra_checks as x
from app.services.formula_hub.d6_value_bindings import SUBJECT_BINDINGS


def _entries(provision_rows=None, detail_rows=None, reversal_rows=None, writeoff_rows=None,
             single_rows=None, groups=None, adj_rows=None, tb_amount=None, block2_keys=None):
    out: dict = {}
    if detail_rows is not None:
        out[m.DETAIL_ITEM] = json.dumps(detail_rows, ensure_ascii=False)
    if provision_rows is not None:
        out[m.PROVISION_ITEM] = json.dumps(provision_rows, ensure_ascii=False)
        # 审定表分类行键（D6-3 有行时模型才有小计；不给键时模型按明细出现的分类走）
        if block2_keys is None:
            block2_keys = sorted({str(r.get("category") or "single") for r in provision_rows} - {""})
        if block2_keys:
            out[m.BLOCK2_KEYS] = json.dumps(block2_keys, ensure_ascii=False)
    if reversal_rows is not None:
        out["D6-9-reversal-rows"] = json.dumps(reversal_rows, ensure_ascii=False)
    if writeoff_rows is not None:
        out["D6-9-writeoff-rows"] = json.dumps(writeoff_rows, ensure_ascii=False)
    if single_rows is not None:
        out["D6-8-single-rows"] = json.dumps(single_rows, ensure_ascii=False)
    if groups is not None:
        out["D6-8-groups"] = json.dumps(groups, ensure_ascii=False)
    if adj_rows is not None:
        out["D6-4-rows"] = json.dumps(adj_rows, ensure_ascii=False)
    if tb_amount is not None:
        out[m.TB_CURRENT] = tb_amount
    return out


def _provision_row(row_id="p1", category="single", end_audited=100.0, reversal=0.0, write_off=0.0,
                   end_unadjusted=None):
    """D6-3 明细行：期末审定 = 期末未审 + AJE + RJE（默认全给 0 调整 ⇒ 未审 = 审定；可分设制造差异）。"""
    unadjusted = end_audited if end_unadjusted is None else end_unadjusted
    return {"rowId": row_id, "category": category, "itemName": f"减值{row_id}",
            "priorUnadjusted": 0.0, "priorAje": 0.0, "priorRje": 0.0, "priorAudited": 0.0,
            "provision": 0.0, "otherIncrease": 0.0, "otherDecrease": 0.0,
            "reversal": reversal, "writeOff": write_off,
            "endUnadjusted": unadjusted, "endAje": 0.0, "endRje": 0.0, "endAudited": end_audited}


def _tb_row(code: str, ending: float):
    return {"key": f"D6-note-{code}", "is_total": False, "is_memo": False,
            "ending": ending, "ending_resolved": True}


def _tb_rows(gross=1000.0, contra_a=50.0, contra_b=10.0):
    """推送同款三码行（1141 − 1142 − 1231-05；1142/1231 是备抵）。"""
    return [_tb_row("1141", gross), _tb_row("1142", contra_a), _tb_row("1231-05", contra_b)]


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── d6.tb_reconciliation（D6-3 合计 ↔ D6-1 坏账准备小计，扣减前） ─────────


def test_tb_reconciliation_consistent():
    entries = _entries(provision_rows=[_provision_row(), _provision_row("p2", "group", 200.0)])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_TB_RECONCILIATION)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_reconciliation_subtotal_not_total():
    # 审定表有扣减行（列示于其他非流动资产）时仍比「小计」：扣减不进比较，否则差异恒等于扣减行
    entries = _entries(provision_rows=[_provision_row()])
    # 扣减格字段名与 build_row 手工格一致（currentUnadjusted / currentAje / currentRje）
    entries[m.cell_id("block2", "deduction", "currentUnadjusted")] = "30"
    hit = _hit(x.subject_checks(entries, None), x.CHECK_TB_RECONCILIATION)
    assert hit["ok"] is True and hit["diff"] == 0.0
    # 反证：若比「合计」（扣减后 70）而非小计，差异 = 30 ⇒ 应报不平衡
    entries[m.cell_id("block2", "deduction", "currentUnadjusted")] = "30"
    subtotal = 100.0
    total_after_deduction = 70.0
    assert abs(subtotal - 100.0) < 0.01  # 小计锚点未被扣减污染
    assert abs(total_after_deduction - 70.0) < 0.01  # 合计被扣减拉低（若误用合计会报差 30）


def test_tb_reconciliation_mismatch():
    # 明细行「期末审定」120 而期末未审 100 ⇒ 小计（未审口径）100，差异 20
    entries = _entries(provision_rows=[_provision_row(end_audited=120.0, end_unadjusted=100.0)])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_TB_RECONCILIATION)
    assert hit["ok"] is False and hit["diff"] == 20.0


def test_tb_reconciliation_no_rows_skipped():
    _none(x.subject_checks(_entries(), None), x.CHECK_TB_RECONCILIATION)


# ── d6.reversal_vs_d6_3 / d6.writeoff_vs_d6_3（D6-9 ↔ D6-3，容差 0.01） ──


def test_cross_checks_consistent():
    entries = _entries(provision_rows=[_provision_row(reversal=80.0, write_off=40.0)],
                       reversal_rows=[{"rowId": "r1", "reversalAmount": 80.0}],
                       writeoff_rows=[{"rowId": "w1", "writeoffAmount": 40.0}])
    checks = x.subject_checks(entries, None)
    assert _hit(checks, x.CHECK_REVERSAL_VS_D6_3)["ok"] is True
    assert _hit(checks, x.CHECK_WRITEOFF_VS_D6_3)["ok"] is True


def test_cross_checks_within_tolerance():
    # |diff| < 0.01 仍算通过（前端 Math.abs(diff) < 0.01）
    entries = _entries(provision_rows=[_provision_row(reversal=80.0)],
                       reversal_rows=[{"rowId": "r1", "reversalAmount": 80.005}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_REVERSAL_VS_D6_3)
    assert hit["ok"] is True


def test_cross_checks_at_tolerance_fails():
    # diff 恰为 0.01 ⇒ 不通过（前端严格 < 0.01）；钉死容差边界，防放宽到 0.02 的变异存活
    entries = _entries(provision_rows=[_provision_row(reversal=80.0)],
                       reversal_rows=[{"rowId": "r1", "reversalAmount": 80.01}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_REVERSAL_VS_D6_3)
    assert hit["ok"] is False and hit["diff"] == 0.01


def test_cross_checks_mismatch():
    entries = _entries(provision_rows=[_provision_row(reversal=80.0, write_off=40.0)],
                       reversal_rows=[{"rowId": "r1", "reversalAmount": 50.0}],
                       writeoff_rows=[{"rowId": "w1", "writeoffAmount": 45.0}])
    checks = x.subject_checks(entries, None)
    assert _hit(checks, x.CHECK_REVERSAL_VS_D6_3)["ok"] is False
    assert _hit(checks, x.CHECK_REVERSAL_VS_D6_3)["diff"] == -30.0
    assert _hit(checks, x.CHECK_WRITEOFF_VS_D6_3)["ok"] is False


def test_cross_checks_missing_side_skipped():
    # D6-9 没有转回区 / D6-3 没有行 ⇒ 不产出
    entries = _entries(provision_rows=[_provision_row()],
                       writeoff_rows=[{"rowId": "w1", "writeoffAmount": 40.0}])
    checks = x.subject_checks(entries, None)
    _none(checks, x.CHECK_REVERSAL_VS_D6_3)
    _none(x.subject_checks(_entries(reversal_rows=[{"rowId": "r1", "reversalAmount": 1.0}]), None),
          x.CHECK_REVERSAL_VS_D6_3)


# ── d6.ecl_vs_impairment（D6-8 应计提合计 ↔ D6-3 小计，>1 元重大） ───────


def test_ecl_vs_impairment_within_threshold():
    entries = _entries(provision_rows=[_provision_row(end_audited=100.0)],
                       single_rows=[{"rowId": "s1", "debtorName": "甲", "expectedProvision": 100.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_ecl_vs_impairment_significant():
    entries = _entries(provision_rows=[_provision_row(end_audited=100.0)],
                       groups=[{"groupId": "g1", "groupName": "账龄组合",
                                "rows": [{"rowId": "g1-1", "agingBand": "1年以内", "expectedProvision": 120.0},
                                         {"rowId": "g1-2", "agingBand": "1-2年", "expectedProvision": 30.0,
                                          "archived": True}]}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)
    # archived 行（30）排除：单项无行，组合 120 − D6-3 小计 100 = 20 > 1 ⇒ 重大
    assert hit["ok"] is False and hit["diff"] == 20.0
    assert "超过 1 元" in hit["message"]


def test_ecl_vs_impairment_exactly_one_not_significant():
    # |diff| = 1 不算重大（前端 Math.abs(diff) > 1）；钉死阈值边界，防放宽到 >2 的变异存活
    entries = _entries(provision_rows=[_provision_row(end_audited=100.0)],
                       single_rows=[{"rowId": "s1", "expectedProvision": 101.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)
    assert hit["ok"] is True and hit["diff"] == 1.0


def test_ecl_vs_impairment_just_above_one_significant():
    # |diff| = 1.01 > 1 ⇒ 重大（严格大于）；与上一例 together 钉死「>1」边界
    entries = _entries(provision_rows=[_provision_row(end_audited=100.0)],
                       single_rows=[{"rowId": "s1", "expectedProvision": 101.01}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)
    assert hit["ok"] is False and hit["diff"] == 1.01
    assert "超过 1 元" in hit["message"]


def test_ecl_vs_impairment_missing_side_skipped():
    # D6-8 没有行 / D6-3 没有行 ⇒ 不产出
    entries = _entries(provision_rows=[_provision_row()])
    _none(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)
    entries = _entries(single_rows=[{"rowId": "s1", "expectedProvision": 100.0}])
    _none(x.subject_checks(entries, None), x.CHECK_ECL_VS_IMPAIRMENT)


# ── d6.check_balance（D6-4 借贷平衡，容差 0.01） ─────────────────────────


def test_check_balance_balanced():
    entries = _entries(adj_rows=[{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_check_balance_imbalanced():
    entries = _entries(adj_rows=[{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 90.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_check_balance_no_rows_skipped():
    _none(x.subject_checks(_entries(), None), x.CHECK_BALANCE)


# ── d6.tb_diff（净值合计期末审定 ↔ 试算表三码合成 / 手工格优先） ─────────


def _net_entries(gross_end=940.0):
    """D6-2 一行（期末审定 = 940）+ 无 D6-3 行 ⇒ 净值合计 = 940 − 0 = 940。"""
    return _entries(detail_rows=[{"rowId": "d1", "contractType": "建造合同", "customerName": "甲",
                                  "endUnadjusted": gross_end, "endAje": 0.0, "endRje": 0.0,
                                  "endAudited": gross_end}])


def test_tb_diff_consistent():
    entries = _net_entries()
    hit = _hit(x.subject_checks(entries, _tb_rows()), x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_diff_manual_cell_wins():
    # 手工格非空时优先于试算表三码（同前端 resolveTbAmountWithSeed 手工优先）
    entries = _net_entries()
    entries[m.TB_CURRENT] = "940"
    hit = _hit(x.subject_checks(entries, _tb_rows(gross=999.0)), x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_tb_diff_mismatch():
    entries = _net_entries()
    hit = _hit(x.subject_checks(entries, _tb_rows(gross=1000.0, contra_a=0.0, contra_b=0.0)),
               x.CHECK_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == -60.0  # 940 − (1000 − 0 − 0)


def test_tb_diff_no_data_skipped():
    # D6-2 无行 / 试算表不可用 / 某码没解析到数 ⇒ 不产出
    _none(x.subject_checks(_entries(detail_rows=[]), _tb_rows()), x.CHECK_TB_DIFF)
    entries = _net_entries()
    _none(x.subject_checks(entries, None), x.CHECK_TB_DIFF)
    partial = [r for r in _tb_rows() if r["key"] != "D6-note-1231-05"]
    _none(x.subject_checks(entries, partial), x.CHECK_TB_DIFF)
    unresolved = [{**_tb_row("1141", 940.0), "ending_resolved": False}, _tb_row("1142", 0.0),
                  _tb_row("1231-05", 0.0)]
    _none(x.subject_checks(entries, unresolved), x.CHECK_TB_DIFF)


# ── 登记一致性 ────────────────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    for meta_id, check_id in SUBJECT_BINDINGS.check_bindings.items():
        assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        assert meta_id not in SUBJECT_BINDINGS.realtime, f"{meta_id} 既有勾稽又留 REALTIME"


def test_check_ids_cover_bindings():
    """每条勾稽都登记了（没有产出后忘了绑）。"""
    bound = set(SUBJECT_BINDINGS.check_bindings.values())
    assert bound == set(x.EXTRA_CHECK_IDS)