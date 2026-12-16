"""D4 extra_checks 守卫测试（spec d4-formula-second-tier 任务 2.1）：覆盖 ``d4_extra_checks.py`` 的四项勾稽。
每项测三条路径：一致 / 不一致 / 缺数据不产出；另钉 CHECK_BINDINGS ↔ EXTRA_CHECK_IDS 双向相等、
REALTIME 无已勾稽 id 残留、引擎级分派（D4 进 ``tier_a.entry_checks`` 且结果带 ``wp_code``）。
口径对拍点名前端权威：``useD4RevenueDetail.verificationRow`` / ``useD4OtherRevenue.verificationRow`` /
``useD4Adjudication.mainCrossValidation`` / ``otherCrossValidation``（容差 0.005，页面 ``>`` 才提示）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d4_extra_checks as x
from app.services.formula_hub.d4_value_bindings import SUBJECT_BINDINGS


def _entries(d42=None, d43=None, d41=None):
    out: dict = {}
    if d42 is not None:
        out["D4-2-rows"] = json.dumps(d42, ensure_ascii=False)
    if d43 is not None:
        out["D4-3-rows"] = json.dumps(d43, ensure_ascii=False)
    if d41 is not None:
        out["D4-1-rows"] = json.dumps(d41, ensure_ascii=False)
    return out


def _tb_rows(end6001=0.0, end6051=0.0, resolved=True):
    return [
        {"key": "D4-note-6001", "ending": end6001, "ending_resolved": resolved, "is_total": False},
        {"key": "D4-note-6051", "ending": end6051, "ending_resolved": resolved, "is_total": False},
    ]


def _d42_row(product="甲", monthly=100.0, adj=0.0):
    """D4-2 明细行：本期审定 = Σ12 月 + 审计调整（与 ``useD4RevenueDetail.computeRow`` 同口径）。"""
    return {"rowId": f"r-{product}", "product": product, "months": [monthly] * 12,
            "auditAdjustment": adj, "priorUnadjusted": 0, "priorAdjustment": 0}


def _d43_row(item="乙", unadj=50.0, adj=0.0):
    """D4-3 明细行：本期审定 = 未审 + 调整（与 ``useD4OtherRevenue`` 同口径）。"""
    return {"rowId": f"r-{item}", "item": item, "currentUnadjusted": unadj,
            "currentAdjustment": adj, "priorUnadjusted": 0, "priorAdjustment": 0}


def _hit(checks, check_id):
    found = [c for c in checks if c["check_id"] == check_id]
    assert len(found) == 1, f"{check_id} 应恰好产出 1 条，实为 {len(found)}"
    return found[0]


# ── d4-2.tb-check（明细合计本期审定 − TB 6001；前端 useD4RevenueDetail.verificationRow） ──


def test_tb_6001_consistent():
    # Σ月 100×12 + 调整 5 = 1205
    entries = _entries(d42=[_d42_row(adj=5.0)])
    hit = _hit(x.subject_checks(entries, _tb_rows(end6001=1205.0)), x.CHECK_TB_6001)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_6001_mismatch():
    entries = _entries(d42=[_d42_row()])
    hit = _hit(x.subject_checks(entries, _tb_rows(end6001=1100.0)), x.CHECK_TB_6001)
    assert hit["ok"] is False and hit["diff"] == 100.0


def test_tb_6001_boundary_tolerance():
    """0.005 容差两侧：|diff| < 0.005 一致、|diff| > 0.005 不一致（页面 ``> 0.005`` 才提示）。

    🔴 =0.005 这个点本身不钉：``1200.005 - 1200`` 的双精度差是 0.005000000023… > 字面量 0.005，
    钉它会随浮点表示漂移（同 D4 第一档 0.005 边界教训，边界用例用 0.01 级差值）。
    """
    within = _hit(x.subject_checks(_entries(d42=[_d42_row()]), _tb_rows(end6001=1199.996)), x.CHECK_TB_6001)
    assert within["ok"] is True  # diff = 0.004 < 容差
    beyond = _hit(x.subject_checks(_entries(d42=[_d42_row()]), _tb_rows(end6001=1199.99)), x.CHECK_TB_6001)
    assert beyond["ok"] is False  # diff = 0.01 > 容差


def test_tb_6001_no_data_skipped():
    # 明细没有行 / 试算表没取到 / 该科目行没解析到数 ⇒ 不产出
    assert all(c["check_id"] != x.CHECK_TB_6001 for c in x.subject_checks(_entries(), _tb_rows()))
    entries = _entries(d42=[_d42_row()])
    assert all(c["check_id"] != x.CHECK_TB_6001 for c in x.subject_checks(entries, None))
    assert all(c["check_id"] != x.CHECK_TB_6001 for c in x.subject_checks(entries, _tb_rows(resolved=False)))


# ── d4-3.tb-check（明细合计本期审定 − TB 6051；前端 useD4OtherRevenue.verificationRow） ──


def test_tb_6051_consistent_and_mismatch():
    entries = _entries(d43=[_d43_row(unadj=50.0, adj=2.0)])
    ok = _hit(x.subject_checks(entries, _tb_rows(end6051=52.0)), x.CHECK_TB_6051)
    assert ok["ok"] is True and ok["warn"] is False
    bad = _hit(x.subject_checks(entries, _tb_rows(end6051=40.0)), x.CHECK_TB_6051)
    assert bad["ok"] is False and bad["diff"] == 12.0


def test_tb_6051_no_data_skipped():
    assert all(c["check_id"] != x.CHECK_TB_6051 for c in x.subject_checks(_entries(), _tb_rows()))
    entries = _entries(d43=[_d43_row()])
    assert all(c["check_id"] != x.CHECK_TB_6051 for c in x.subject_checks(entries, None))


# ── d4-1.main/other-cross-validation（小计 ↔ 明细合计；前端 useD4Adjudication） ──


def test_main_cross_consistent_with_manual_row():
    """小计 = 派生行 + 手工行（未审 + 审计调整）；一致 ok=True。"""
    entries = _entries(d42=[_d42_row(adj=5.0)],
                       d41=[{"rowId": "m1", "label": "板块A", "source": "manual",
                             "currentUnadjusted": 3.0, "currentAje": 1.0}])
    # 派生 1205 + 手工 4 = 1209；明细合计 1205 ⇒ 差 4
    hit = _hit(x.subject_checks(entries, None), x.CHECK_MAIN_CROSS)
    assert hit["ok"] is False and hit["diff"] == 4.0
    # 明细加上同额手工行后两侧一致：D4-2 加一行审定 4
    entries = _entries(d42=[_d42_row(adj=5.0), _d42_row(product="板块A", monthly=0.25, adj=0.0)],
                       d41=[{"rowId": "m1", "label": "板块A", "source": "manual",
                             "currentUnadjusted": 3.0, "currentAje": 1.0}])
    ok = _hit(x.subject_checks(entries, None), x.CHECK_MAIN_CROSS)
    assert ok["ok"] is True


def test_main_cross_manual_row_same_name_as_derived_yields():
    """同名手工行让位派生行（前端 labelKey 去重同构）：小计只含派生行 ⇒ 差 0 一致。"""
    entries = _entries(d42=[_d42_row(product="甲", adj=0.0)],
                       d41=[{"rowId": "xsheet-main-甲", "label": "甲", "source": "tb"},
                            {"rowId": "m1", "label": "甲", "source": "manual",
                             "currentUnadjusted": 999.0, "currentAje": 0.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_MAIN_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_main_cross_section_by_account_code():
    """归段规则：6051 前缀手工行 = 其他段、无码 / 6001 前缀 = 主营段（前端 isOtherRevenueCode 同构）。"""
    entries = _entries(d43=[_d43_row()],
                       d41=[{"rowId": "o1", "label": "租金", "source": "manual", "accountCode": "6051.02",
                             "currentUnadjusted": 7.0, "currentAje": 0.0}])
    other = _hit(x.subject_checks(entries, None), x.CHECK_OTHER_CROSS)
    assert other["ok"] is False and other["diff"] == 7.0
    # 主营段：明细没有行 + 没有手工行 ⇒ 不产出（页面 mainCrossValidation 同样返回 null）
    assert all(c["check_id"] != x.CHECK_MAIN_CROSS for c in x.subject_checks(entries, None))


def test_cross_checks_no_data_skipped():
    """明细没有行且没有手工行 ⇒ 不产出（页面 mainCrossValidation 同样因明细无行返回 null）。"""
    assert all(c["check_id"] not in (x.CHECK_MAIN_CROSS, x.CHECK_OTHER_CROSS)
               for c in x.subject_checks(_entries(), None))
    entries = _entries(d41=[{"rowId": "m1", "label": "甲", "source": "manual", "currentUnadjusted": 1.0}])
    assert all(c["check_id"] not in (x.CHECK_MAIN_CROSS, x.CHECK_OTHER_CROSS)
               for c in x.subject_checks(entries, None))


def test_cross_boundary_tolerance():
    """手工行差额进小计：差 = 0.004 一致、差 = 0.01 不一致（前端 BALANCE_TOLERANCE，``>`` 才报；
    =0.005 点受双精度表示限制不钉，见 ``test_tb_6001_boundary_tolerance`` 注释）。

    🔴 手工行名不得与派生行名相同（同名让位规则会把差额吞掉，去重语义另有专项用例钉）。
    """
    within = _entries(d42=[_d42_row()], d41=[{"rowId": "m1", "label": "板块甲", "source": "manual",
                                              "currentUnadjusted": 0.004, "currentAje": 0.0}])
    assert _hit(x.subject_checks(within, None), x.CHECK_MAIN_CROSS)["ok"] is True
    beyond = _entries(d42=[_d42_row()], d41=[{"rowId": "m1", "label": "板块甲", "source": "manual",
                                              "currentUnadjusted": 0.01, "currentAje": 0.0}])
    assert _hit(x.subject_checks(beyond, None), x.CHECK_MAIN_CROSS)["ok"] is False


def test_tb_rows_copy_source_rows_not_double_counted():
    """``source == 'tb'`` 行是派生行落库副本：跳过（不双计），其金额即使随行落库也不进小计。"""
    entries = _entries(d42=[_d42_row(product="甲", adj=0.0)],
                       d41=[{"rowId": "xsheet-main-甲", "label": "甲", "source": "tb",
                             "currentUnadjusted": 1200.0, "currentAje": 0.0}])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_MAIN_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0  # 副本 1200 若被计入 ⇒ 差会是 1200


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


def test_meta_ids_registered_are_the_page_check_ids():
    """登记的 meta_id 就是前端权威函数所在条目（防手滑写错 id）。"""
    assert set(SUBJECT_BINDINGS.check_bindings) == {
        "d4-2.tb-check", "d4-3.tb-check", "d4-1.main-cross-validation", "d4-1.other-cross-validation"}


# ── 引擎级分派（tier_a.entry_checks 按 check_producer 产出、补 wp_code） ──


def test_entry_checks_dispatch_for_d4():
    from app.services.formula_hub import formula_subjects as fs
    from app.services.formula_push.bindings.tier_a import binding_for

    assert fs.SUBJECTS["D4"].check_producer is not None
    entries = _entries(d42=[_d42_row()], d43=[_d43_row()])
    got = binding_for("D4").entry_checks(entries)  # 未取试算表 ⇒ tb_rows=None
    assert got == [{**c, "wp_code": "D4"} for c in x.subject_checks(entries, None)]
    assert {c["check_id"] for c in got} <= set(x.EXTRA_CHECK_IDS)
    assert all(c["warn"] is False for c in got)