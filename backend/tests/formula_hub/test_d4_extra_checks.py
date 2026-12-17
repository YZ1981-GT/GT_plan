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


def _entries(d42=None, d43=None, d41=None, d44=None):
    out: dict = {}
    if d42 is not None:
        out["D4-2-rows"] = json.dumps(d42, ensure_ascii=False)
    if d43 is not None:
        out["D4-3-rows"] = json.dumps(d43, ensure_ascii=False)
    if d41 is not None:
        out["D4-1-rows"] = json.dumps(d41, ensure_ascii=False)
    if d44 is not None:
        out["D4-4-rows"] = json.dumps(d44, ensure_ascii=False)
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


def _entries_obj(**items):
    """dict / 裸数组条目（D4-9/10 是对象、D4-11 是数组，推送快照按 item → remark 串传入）。"""
    return {k: json.dumps(v, ensure_ascii=False) for k, v in items.items()}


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
    """登记的 meta_id 就是前端权威函数所在条目（防手滑写错 id）。

    批 D 新增 6 条（spec d4-value-coverage-and-gate-closure）：difference-row 由
    ``d4-1.grand-total`` 覆盖（differenceRow 与 TB 侧同源）；threshold 型（concentration /
    customer-price / product-price）与附注报表校对转 :mod:`d4_extra_checks` 勾稽。
    """
    assert set(SUBJECT_BINDINGS.check_bindings) == {
        "d4-2.tb-check", "d4-3.tb-check", "d4-1.main-cross-validation", "d4-1.other-cross-validation",
        "d4-1.difference-row", "d4-1.adjustment-totals-check", "d4-9.concentration-warning",
        "d4-10.price-abnormal", "d4-11.price-abnormal", "note.report-reconcile"}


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


# ── spec d4-value-coverage-and-gate-closure 批 D：审定合计 / 调整分录核对 / 集中度 / 价格异常 / 附注校对 ──


def _d41_manual(**kw):
    base = {"rowId": "m1", "label": "手工行", "source": "manual", "accountCode": "6001",
            "currentUnadjusted": 0.0, "currentAje": 0.0, "currentRje": 0.0}
    return {**base, **kw}


def _d44_row(code="6001", credit=0.0, debit=0.0, entry="AJE"):
    return {"rowId": f"e-{code}-{credit}-{debit}", "accountCode": code, "accountName": code,
            "creditAmount": credit, "debitAmount": debit, "category": entry}


def test_grand_total_consistent():
    """明细派生审定 1205（100×12+5）；TB 6001=1150 + 6051=55 ⇒ 一致。"""
    entries = _entries(d42=[_d42_row(adj=5.0)])
    hit = _hit(x.subject_checks(entries, _tb_rows(end6001=1150.0, end6051=55.0)), x.CHECK_GRAND_TOTAL)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_grand_total_mismatch_and_manual_rows():
    """手工行进合计（未审+AJE+RJE）；差 110 不一致。"""
    entries = _entries(d42=[_d42_row(adj=5.0)],
                       d41=[_d41_manual(currentUnadjusted=100.0, currentAje=10.0, currentRje=1.0)])
    hit = _hit(x.subject_checks(entries, _tb_rows(end6001=1200.0)), x.CHECK_GRAND_TOTAL)
    assert hit["ok"] is False and hit["diff"] == 116.0  # 派生 1205 + 手工 111 = 1316；1316 − 1200
    assert all(c["check_id"] != x.CHECK_GRAND_TOTAL for c in x.subject_checks(_entries(), _tb_rows()))
    entries = _entries(d42=[_d42_row(adj=5.0)])
    assert all(c["check_id"] != x.CHECK_GRAND_TOTAL for c in x.subject_checks(entries, None))


def test_grand_total_manual_row_same_name_yields():
    """同名手工行让位派生行（不双计进审定合计）。"""
    entries = _entries(d42=[_d42_row(adj=5.0)],
                       d41=[_d41_manual(label="甲", currentUnadjusted=999.0)])
    hit = _hit(x.subject_checks(entries, _tb_rows(end6001=1150.0, end6051=55.0)), x.CHECK_GRAND_TOTAL)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_adj_vs_entries_consistent():
    """D4-1 派生行 AJE 5 + 手工行 AJE 1 = 6；D4-4 贷 6 − 借 0 = 6 ⇒ 一致。"""
    entries = _entries(d42=[_d42_row(adj=5.0)], d41=[_d41_manual(currentAje=1.0)],
                       d44=[_d44_row(credit=6.0)])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ADJ_VS_ENTRIES)
    assert hit["ok"] is True and hit["warn"] is False


def test_adj_vs_entries_mismatch_per_section():
    """主营差 3、其他差 2：合并报两段差异（前端 msgs join『；』同构）。"""
    entries = _entries(d42=[_d42_row(adj=5.0)], d43=[_d43_row(unadj=50.0, adj=2.0)],
                       d41=[_d41_manual(label="手工主营", currentAje=1.0),
                            _d41_manual(label="手工其他", accountCode="6051", currentRje=2.0)],
                       d44=[_d44_row(credit=3.0), _d44_row(code="6051", debit=2.0, entry="RJE")])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ADJ_VS_ENTRIES)
    assert hit["ok"] is False
    assert "主营" in hit["message"] and "其他" in hit["message"]


def test_adj_vs_entries_direction_credit_minus_debit():
    """收入是贷方科目：调增收入 = 贷方 − 借方（前端 adjustmentTotals 同向）。

    明细无 AJE（0），D4-4 贷 3 − 借 1 = 2 ⇒ 差 −2 超容差，按主营段报不一致。
    """
    entries = _entries(d42=[_d42_row(adj=0.0)], d44=[_d44_row(credit=3.0, debit=1.0)])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ADJ_VS_ENTRIES)
    assert hit["ok"] is False and "主营" in hit["message"]
    # 明细 AJE 0、D4-4 贷 1 借 1 ⇒ 贷−借 = 0，与明细一致
    entries = _entries(d42=[_d42_row(adj=0.0)], d44=[_d44_row(credit=1.0, debit=1.0)])
    hit = _hit(x.subject_checks(entries, None), x.CHECK_ADJ_VS_ENTRIES)
    assert hit["ok"] is True


def test_adj_vs_entries_no_data_skipped():
    assert all(c["check_id"] != x.CHECK_ADJ_VS_ENTRIES for c in x.subject_checks(_entries(), None))


def _d9_data(total=1000.0, amounts=(600.0, 100.0, 100.0, 100.0, 100.0, 10.0)):
    return {"current": {"rows": [{"rowId": f"c{i}", "customer": f"客{i}", "amount": a}
                                 for i, a in enumerate(amounts)],
                        "totalAmount": total, "totalQuantity": 0},
            "prior": {"rows": [], "totalAmount": 0, "totalQuantity": 0}}


def test_concentration_over_threshold():
    """前 5 行 1000 / 总额 1000 = 100% > 50% ⇒ 不一致留痕。"""
    entries = _entries_obj(**{"D4-9-data": _d9_data()})
    hit = _hit(x.subject_checks(entries, None), x.CHECK_CONCENTRATION)
    assert hit["ok"] is False and hit["diff"] == 1.0 and "集中度" in hit["message"]


def test_concentration_within_threshold_and_boundary():
    """前 5 行 350 / 1000 = 35% ≤ 50% ⇒ 一致；无行 / 总额 0 ⇒ 不产出。"""
    low = _d9_data(amounts=(300.0, 50.0, 0.0, 0.0, 0.0))
    hit = _hit(x.subject_checks(_entries_obj(**{"D4-9-data": low}), None), x.CHECK_CONCENTRATION)
    assert hit["ok"] is True
    empty = {"current": {"rows": [], "totalAmount": 0, "totalQuantity": 0}, "prior": {}}
    assert all(c["check_id"] != x.CHECK_CONCENTRATION
               for c in x.subject_checks(_entries_obj(**{"D4-9-data": empty}), None))
    zero_total = _d9_data(total=0.0)
    assert all(c["check_id"] != x.CHECK_CONCENTRATION
               for c in x.subject_checks(_entries_obj(**{"D4-9-data": zero_total}), None))


def _d10_row(customer="甲", unit=100.0, avg=50.0, market=50.0):
    return {"rowId": "r1", "customer": customer, "amount": 500.0, "quantity": 1,
            "unitPrice": unit, "avgPrice": avg, "marketPrice": market}


def _d10_data(rows):
    return {"rows": rows, "totalAmount": sum(r["amount"] for r in rows), "totalQuantity": 0,
            "totalAmountManualOverride": False}


def test_customer_price_abnormal():
    """|100−50|/50 = 100% > 20% ⇒ 异常按客户名归并；正常行（|50−50|=0）不进清单。"""
    entries = _entries_obj(**{"D4-10-data": _d10_data([_d10_row(),
                                                       _d10_row(customer="乙", unit=50.0, avg=50.0)])})
    hit = _hit(x.subject_checks(entries, None), x.CHECK_CUSTOMER_PRICE)
    assert hit["ok"] is False and "甲" in hit["message"]
    # 乙（0% 差异）不进异常清单：异常明细段只列甲
    assert "乙" not in hit["message"].split("：", 1)[1]
    # 空数据 ⇒ 不产出；全正常 ⇒ 一致
    assert all(c["check_id"] != x.CHECK_CUSTOMER_PRICE
               for c in x.subject_checks(_entries_obj(**{"D4-10-data": _d10_data([])}), None))
    ok = _hit(x.subject_checks(_entries_obj(**{"D4-10-data": _d10_data([_d10_row(unit=55.0, avg=55.0, market=55.0)])}), None),
              x.CHECK_CUSTOMER_PRICE)
    assert ok["ok"] is True  # 0% 差异


def test_customer_price_boundary_20pct():
    """|100−80|/80 = 25% > 20% 异常；边界 =20% 不报（前端 ``max_diff <= threshold`` 跳过，市价同 80 不放大）。"""
    edge = _hit(x.subject_checks(_entries_obj(**{"D4-10-data": _d10_data([_d10_row(unit=120.0, avg=100.0, market=100.0)])}), None),
                x.CHECK_CUSTOMER_PRICE)
    assert edge["ok"] is True  # 20% 不算异常
    beyond = _hit(x.subject_checks(_entries_obj(**{"D4-10-data": _d10_data([_d10_row(unit=126.0, avg=100.0, market=100.0)])}), None),
                  x.CHECK_CUSTOMER_PRICE)
    assert beyond["ok"] is False  # 26% > 20%


def _d11_row(product="丙", unit=100.0, list_price=50.0, market=50.0):
    return {"rowId": "r1", "product": product, "unitPrice": unit,
            "listPrice": list_price, "marketPrice": market}


def test_product_price_abnormal_and_no_data():
    """|100−50|/50 = 100% > 10% ⇒ 异常；裸数组条目；空 ⇒ 不产出。"""
    entries = _entries_obj(**{"D4-11-data": [_d11_row()]})
    hit = _hit(x.subject_checks(entries, None), x.CHECK_PRODUCT_PRICE)
    assert hit["ok"] is False and "丙" in hit["message"]
    assert all(c["check_id"] != x.CHECK_PRODUCT_PRICE for c in x.subject_checks(_entries_obj(**{"D4-11-data": []}), None))
    within = _hit(x.subject_checks(_entries_obj(**{"D4-11-data": [_d11_row(unit=54.0, list_price=54.0, market=54.0)]}), None),
                  x.CHECK_PRODUCT_PRICE)
    assert within["ok"] is True  # 0% ≤ 10%


def test_note_reconcile_consistent_and_missing_cache():
    """明细审定 1205 vs 缓存 1150+55 ⇒ 一致；缓存缺失 / 分项缺失 ⇒ 不产出。"""
    entries = _entries(d42=[_d42_row(adj=5.0)])
    cache = {"revenue_6001": 1150.0, "revenue_6051": 55.0, "cost_6401": 0.0, "cost_6402": 0.0,
             "_refreshTime": "2026-12-16T00:00:00Z"}
    hit = _hit(x.subject_checks({**entries, "D4-disc-listed-tb-balances": json.dumps(cache, ensure_ascii=False)}, None),
               x.CHECK_NOTE_RECONCILE)
    assert hit["ok"] is True and hit["diff"] == 0.0
    # 有明细但没缓存 ⇒ 不产出
    assert all(c["check_id"] != x.CHECK_NOTE_RECONCILE for c in x.subject_checks(entries, None))
    # 缓存只有聚合值没有分项（旧快照）⇒ 不产出
    assert all(c["check_id"] != x.CHECK_NOTE_RECONCILE
               for c in x.subject_checks({**entries, "D4-disc-listed-tb-balances": json.dumps({"cost": 1.0})}, None))


def test_note_reconcile_mismatch_over_1_cent():
    """差 10 > 0.01 ⇒ 不一致（前端 ``Math.abs(diff) > 0.01`` 标红）。"""
    entries = _entries(d42=[_d42_row(adj=5.0)])
    cache = {"revenue_6001": 1200.0, "revenue_6051": 0.0}
    hit = _hit(x.subject_checks({**entries, "D4-disc-soe-tb-balances": json.dumps(cache, ensure_ascii=False)}, None),
               x.CHECK_NOTE_RECONCILE)
    assert hit["ok"] is False and hit["diff"] == 5.0


def test_new_checks_warn_false_and_registered():
    """新增 6 条全部 warn=False 且 CHECK_BINDINGS 双向相等（守卫已在 test_check_ids_cover_bindings）。"""
    entries = _entries_obj(**{"D4-9-data": _d9_data(), "D4-10-data": _d10_data([_d10_row()]),
                              "D4-11-data": [_d11_row()]})
    got = [c for c in x.subject_checks(entries, None)
           if c["check_id"] in (x.CHECK_CONCENTRATION, x.CHECK_CUSTOMER_PRICE, x.CHECK_PRODUCT_PRICE)]
    assert got and all(c["warn"] is False for c in got)