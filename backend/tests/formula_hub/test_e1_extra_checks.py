"""E1 extra_checks 守卫测试（2026-12-17，spec 公式管理 E1 第二档，照 test_d6_extra_checks 样板）。

覆盖 ``e1_extra_checks.py`` 的四条勾稽：每条测 一致 / 不一致 / 缺数据不产出 三条路径 + 口径边界
（0.005 / 0.001 / 0.01 三档容差、应计利息 E1-20 行与手工键回落、大厅调整只进三行、legacy 汇总字段
阈值）；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致（同 D6 样板）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import e1_extra_checks as x
from app.services.formula_hub.e1_value_bindings import SUBJECT_BINDINGS


def _cross_entries(cash_end=0.0, bank_end=0.0, other_end=0.0, digital_end=0.0):
    """跨表键全落库（8 键，缺任一 ⇒ tb_diff 不产出）；默认全 0。"""
    out = {
        "E1-cash-detail-opening-unaudited": "0",
        "E1-cash-detail-total-unaudited": str(cash_end),
        "E1-bank-detail-principal-opening-unaudited": "0",
        "E1-bank-detail-principal-total-unaudited": str(bank_end),
        "E1-bank-detail-other-opening-unaudited": "0",
        "E1-bank-detail-other-total-unaudited": str(other_end),
        "E1-digital-opening-unaudited": "0",
        "E1-digital-total-unaudited": str(digital_end),
        x.TB_ENDING_ITEM: "0",
    }
    return out


def _hit(checks, check_id):
    return next(c for c in checks if c["check_id"] == check_id)


def _none(checks, check_id):
    assert all(c["check_id"] != check_id for c in checks), f"{check_id} 不应产出"


# ── e1.tb_diff（E1-1 审定合计 ↔ 试算平衡表数，容差 0.005） ─────────────────


def test_tb_diff_consistent():
    entries = _cross_entries(cash_end=100.0, bank_end=200.0)
    entries[x.TB_ENDING_ITEM] = "300"  # 审定合计 = 100 + 200
    hit = _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_tb_diff_mismatch():
    entries = _cross_entries(cash_end=100.0)
    entries[x.TB_ENDING_ITEM] = "80"
    hit = _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 20.0


def test_tb_diff_tolerance_boundary():
    # |diff| = 0.005 仍算一致（<= 容差）；0.006 起不通过——钉死边界，防放宽变异存活
    entries = _cross_entries(cash_end=100.0)
    entries[x.TB_ENDING_ITEM] = "99.995"
    assert _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)["ok"] is True
    entries[x.TB_ENDING_ITEM] = "99.994"
    assert _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)["ok"] is False


def test_tb_diff_missing_cross_key_skipped():
    # 跨表键任一为空 ⇒ 不产出（宁缺勿造）
    entries = _cross_entries()
    del entries["E1-digital-total-unaudited"]
    _none(x.subject_checks(entries, None), x.CHECK_TB_DIFF)


def test_tb_diff_missing_tb_key_skipped():
    entries = _cross_entries(cash_end=100.0)
    del entries[x.TB_ENDING_ITEM]
    _none(x.subject_checks(entries, None), x.CHECK_TB_DIFF)


def test_tb_diff_adjustment_and_hall():
    # 账项调整 = 归集键 + 大厅已确认（大厅只进 cash / bank_principal / other_mf 三行）
    entries = _cross_entries(cash_end=100.0)
    entries["E1-adjustment-by-item-cash-ending"] = "10"
    entries["E1-hall-adj-cash-ending"] = "5"
    entries[x.TB_ENDING_ITEM] = "115"
    assert _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)["ok"] is True
    # 反证：大厅调整若被双计（digital 不在大厅名单，给它加大厅键应被忽略）⇒ 差 7
    entries2 = _cross_entries(cash_end=100.0)
    entries2["E1-hall-adj-digital-ending"] = "7"  # digital 不在 _HALL_ADJ_KEYS ⇒ 不进合计
    entries2[x.TB_ENDING_ITEM] = "100"
    assert _hit(x.subject_checks(entries2, None), x.CHECK_TB_DIFF)["ok"] is True


def test_tb_diff_accrued_interest_rows():
    # 有 E1-20 行：应计利息 = Σ accruedRmb
    entries = _cross_entries(cash_end=100.0)
    entries["E1-accrued-interest-rows"] = json.dumps(
        [{"category": "bank", "accruedRmb": 30.0}, {"category": "finance", "accruedRmb": 20.0}])
    entries[x.TB_ENDING_ITEM] = "150"
    assert _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)["ok"] is True


def test_tb_diff_accrued_interest_manual_fallback():
    # 无 E1-20 行：回落四个子项手工键之和（前端 accruedTotalValues 期末同口径，非 legacy 汇总键）
    entries = _cross_entries(cash_end=100.0)
    entries["E1-adj-accrued_bank-ending-unadj"] = "25"
    entries["E1-adj-accrued_digital-ending-unadj"] = "5"
    entries[x.TB_ENDING_ITEM] = "130"
    assert _hit(x.subject_checks(entries, None), x.CHECK_TB_DIFF)["ok"] is True
    # 反证：legacy 汇总键（只有期初用）不参与期末回落——写它应造出 10 的差
    entries2 = _cross_entries(cash_end=100.0)
    entries2["E1-adj-accrued_interest-ending-unadj"] = "10"
    entries2[x.TB_ENDING_ITEM] = "100"
    assert _hit(x.subject_checks(entries2, None), x.CHECK_TB_DIFF)["ok"] is True


# ── e1.check_balance（E1-5 借贷平衡，容差 0.001 严格小于） ─────────────────


def test_check_balance_balanced():
    entries = {x.ADJ_ROWS_ITEM: json.dumps([{"debit": 100.0, "credit": 100.0}])}
    hit = _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_check_balance_imbalanced():
    entries = {x.ADJ_ROWS_ITEM: json.dumps([{"debit": 100.0, "credit": 90.0}])}
    hit = _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_check_balance_tolerance_boundary():
    # |diff| < 0.001 平衡（前端 isBalanced 严格小于，🔴 与 D5/D6 的 0.01 不同）；
    # 0.0011 起不平衡（0.001 恰好等于容差 ⇒ 严格小于判不平衡）
    entries = {x.ADJ_ROWS_ITEM: json.dumps([{"debit": 100.0, "credit": 99.9995}])}
    assert _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)["ok"] is True
    entries = {x.ADJ_ROWS_ITEM: json.dumps([{"debit": 100.0, "credit": 99.9989}])}
    assert _hit(x.subject_checks(entries, None), x.CHECK_BALANCE)["ok"] is False


def test_check_balance_no_rows_skipped():
    _none(x.subject_checks(_cross_entries(), None), x.CHECK_BALANCE)


# ── e1.reconciliation_diff（E1-6 逐行调节差异，容差 0.005 严格大于） ───────


def test_reconciliation_diff_consistent():
    entries = {x.RECON_ITEM: json.dumps([
        {"accountNo": "A1", "bookBalance": 100.0, "statementBalance": 100.0},
        {"accountNo": "A2", "bookBalance": 50.0, "statementBalance": 50.0}])}
    hit = _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_reconciliation_diff_mismatch_reports_worst_account():
    entries = {x.RECON_ITEM: json.dumps([
        {"accountNo": "A1", "bookBalance": 100.0, "statementBalance": 95.0},
        {"accountNo": "A2", "bookBalance": 50.0, "statementBalance": 30.0}])}
    hit = _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)
    assert hit["ok"] is False and hit["diff"] == 20.0 and "A2" in hit["message"]


def test_reconciliation_diff_tolerance_boundary():
    # |diff| = 0.005 不算差异（hasDiff 严格 >）；0.006 起记
    # 🔴 边界数值避开浮点表示误差：100−99.995 双精度下是 0.00499999999999545（< 0.005 碰巧对），
    # 而「精确 == 0.005」的双精度对在本组金额下不存在（穷举验证），故「> 改 >=」变异无法用数据
    # 打红——该变异属浮点语义下不可观测（>= 与 > 的差别只在 diff 恰等于容差时显现，而恰等于
    # 0.005 的行在真实数据里不存在）。同型边界（statement_cross 的 0.01）由下一组用例捕获。
    entries = {x.RECON_ITEM: json.dumps([{"accountNo": "A1", "bookBalance": 100.0,
                                          "statementBalance": 99.995}])}
    assert _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)["ok"] is True
    entries = {x.RECON_ITEM: json.dumps([{"accountNo": "A1", "bookBalance": 100.0,
                                          "statementBalance": 99.994}])}
    assert _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)["ok"] is False


def test_reconciliation_diff_outstanding_items():
    # 四类未达项数组参与：企业侧 +银收企未收 −银付企未付；银行侧 +企收银未收 −企付银未付
    entries = {x.RECON_ITEM: json.dumps([{
        "accountNo": "A1", "bookBalance": 100.0, "statementBalance": 90.0,
        "bankReceivedCompanyUnreceivedItems": [{"amount": 10.0}],
        "companyReceivedBankUnreceivedItems": [{"amount": 5.0}, {"amount": 5.0}]}])}
    # 企业侧 110，银行侧 100 ⇒ diff 10
    hit = _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_reconciliation_diff_legacy_fallback_threshold():
    # 数组缺失回落旧汇总字段：|金额| ≤ 0.005 不迁出（记 0，前端 legacyPlaceholder 同阈值）
    entries = {x.RECON_ITEM: json.dumps([
        {"accountNo": "A1", "bookBalance": 100.0, "statementBalance": 100.0, "companyReceived": 0.004},
        {"accountNo": "A2", "bookBalance": 100.0, "statementBalance": 100.0, "companyReceived": 0.006}])}
    hit = _hit(x.subject_checks(entries, None), x.CHECK_RECONCILIATION_DIFF)
    # A1 无差；A2 legacy 迁出 0.006 ⇒ 企业侧 100.006，diff 0.006 > 0.005 记不通过
    # （diff 落库前 round(…, 2) ⇒ 0.006 显示为 0.01，判定用的是 round 前的原始差）
    assert hit["ok"] is False and hit["diff"] == 0.01 and "A2" in hit["message"]


def test_reconciliation_diff_no_rows_skipped():
    _none(x.subject_checks(_cross_entries(), None), x.CHECK_RECONCILIATION_DIFF)


# ── e1.statement_cross_check（E1-6 ↔ E1-3 同账号，容差 0.01 严格大于） ─────


def test_statement_cross_consistent():
    entries = {
        x.RECON_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0}]),
        x.BANK_DETAIL_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0}]),
    }
    hit = _hit(x.subject_checks(entries, None), x.CHECK_STATEMENT_CROSS)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_statement_cross_mismatch():
    entries = {
        x.RECON_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0},
                                  {"accountNo": "A2", "statementBalance": 50.0}]),
        x.BANK_DETAIL_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 90.0},
                                        {"accountNo": "A2", "statementBalance": 50.0}]),
    }
    hit = _hit(x.subject_checks(entries, None), x.CHECK_STATEMENT_CROSS)
    assert hit["ok"] is False and hit["diff"] == 10.0 and "A1" in hit["message"]


def test_statement_cross_tolerance_boundary():
    # |diff| = 0.01 不算不一致（> 0.01 严格大于）；0.02 起记
    # 🔴 边界数值避开浮点表示误差（100−99.99 在双精度下是 0.010000000000005116 > 0.01，
    # 与 D4 批「100−100.005 双精度差 < 字面量」同款坑）⇒ 用 200/199.99（diff 精确 0.01）
    entries = {
        x.RECON_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 200.0}]),
        x.BANK_DETAIL_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 199.99}]),
    }
    assert _hit(x.subject_checks(entries, None), x.CHECK_STATEMENT_CROSS)["ok"] is True
    entries[x.BANK_DETAIL_ITEM] = json.dumps([{"accountNo": "A1", "statementBalance": 199.98}])
    assert _hit(x.subject_checks(entries, None), x.CHECK_STATEMENT_CROSS)["ok"] is False


def test_statement_cross_no_pairable_account_skipped():
    # 两表账号对不上 ⇒ 比不出结论，不产出
    entries = {
        x.RECON_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0}]),
        x.BANK_DETAIL_ITEM: json.dumps([{"accountNo": "B9", "statementBalance": 100.0}]),
    }
    _none(x.subject_checks(entries, None), x.CHECK_STATEMENT_CROSS)


def test_statement_cross_missing_side_skipped():
    recon_only = {x.RECON_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0}])}
    _none(x.subject_checks(recon_only, None), x.CHECK_STATEMENT_CROSS)
    bank_only = {x.BANK_DETAIL_ITEM: json.dumps([{"accountNo": "A1", "statementBalance": 100.0}])}
    _none(x.subject_checks(bank_only, None), x.CHECK_STATEMENT_CROSS)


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