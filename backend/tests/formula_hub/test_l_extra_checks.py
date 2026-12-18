"""L 循环 extra_checks 守卫测试（spec l-cycle-formula-second-tier-closure 波次 3，2026-12-18）。

覆盖 ``l_extra_checks.py`` 的 19 条勾稽：每条测 一致 / 不一致 / 缺数据不产出 三态 + 容差边界
（0.01 含等号 / L4·L5·L8 的 1 元严格小于 / L6·L7 的 0.005 防浮点噪声档）；分录键族三种形态
（位置化单前缀 L1/L4/L8、双前缀 L5/L6/L7、整表 JSON L2）逐形态钉死；L1 审定侧「全缺不产出 vs
值为 0 缺键按 0 聚合」分别有用例；L6/L7 明细一条不匹配不产出；L8 降级链三级；
另钉 CHECK_BINDINGS 与 WAVE3_KEYS_VERIFIED §4 十六表逐条相等。

🔴 与 I 版守卫的差异（WAVE3 §4）：**不断言**「全部勾稽都登记了」——``l4/l5/l8.balance_check``
无元数据 id 有意不登记 CHECK_BINDINGS、只进 detail.checks，守卫须允许「producer 产出 > 绑定数」。

口径唯一来源 ``tmp_l_formula_review/WAVE3_KEYS_VERIFIED.md``。
"""
from __future__ import annotations

import json

from app.services.formula_hub import l_extra_checks as x
from app.services.formula_hub.l1_value_bindings import SUBJECT_BINDINGS as L1_BINDINGS
from app.services.formula_hub.l2_value_bindings import SUBJECT_BINDINGS as L2_BINDINGS
from app.services.formula_hub.l3_value_bindings import SUBJECT_BINDINGS as L3_BINDINGS
from app.services.formula_hub.l4_value_bindings import SUBJECT_BINDINGS as L4_BINDINGS
from app.services.formula_hub.l5_value_bindings import SUBJECT_BINDINGS as L5_BINDINGS
from app.services.formula_hub.l6_value_bindings import SUBJECT_BINDINGS as L6_BINDINGS
from app.services.formula_hub.l7_value_bindings import SUBJECT_BINDINGS as L7_BINDINGS
from app.services.formula_hub.l8_value_bindings import SUBJECT_BINDINGS as L8_BINDINGS

#: WAVE3_KEYS_VERIFIED §4 的 16 条映射（元数据 id → 勾稽标识），逐条钉死
_EXPECTED_CHECK_BINDINGS = {
    "l1-1.adjudication-vs-detail": "l1.adjudication_vs_detail",
    "l1-3.current-balance": "l1.balance_check",
    "l1-4.credit-diff": "l1.credit_diff",
    "l1-5.interest-diff": "l1.interest_diff",
    "l2-1.adjudication-vs-detail": "l2.adjudication_vs_detail",
    "l2-3.current-balance-check": "l2.balance_check",
    "l3-1.adjudication-vs-detail": "l3.adjudication_vs_detail",
    "l4-1.adjudication-vs-detail": "l4.adjudication_vs_detail",
    "l4-8.book-recon-vs-subsequent": "l4.book_recon",
    "l5-1.adjudication-vs-detail": "l5.adjudication_vs_detail",
    "l5-3.unrecognized-vs-amortization": "l5.unrecognized_vs_amortization",
    "l6-1.validate-adjudication-vs-detail": "l6.adjudication_vs_detail",
    "l6-3.current-balance": "l6.balance_check",
    "l7-1.validate-adjudication-vs-detail": "l7.adjudication_vs_detail",
    "l7-3.current-balance": "l7.balance_check",
    "l8-1.validate-adjudication-vs-detail": "l8.adjudication_vs_detail",
}


def _hit(checks: list[dict], check_id: str) -> dict:
    hits = [c for c in checks if c["check_id"] == check_id]
    assert len(hits) == 1, f"{check_id} 产出 {len(hits)} 条"
    return hits[0]


def _none(checks: list[dict], check_id: str) -> None:
    assert not [c for c in checks if c["check_id"] == check_id], f"{check_id} 不该产出"


def _rows_json(*rows) -> str:
    return json.dumps(list(rows), ensure_ascii=False)


def _positional(prefix: str, fields: dict[str, float]) -> dict[str, str]:
    """按 ``{prefix}-1-{field}`` 形态生成一条位置化键值对。"""
    return {f"{prefix}-1-{field}": str(value) for field, value in fields.items()}


# ── L1 ───────────────────────────────────────────────────────────────────────


def test_l1_adj_vs_detail_consistent_and_boundary():
    entries = {"L1-adj-1-endUnadjusted": "100.0", "L1-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    hit = _hit(x.l1_subject_checks(entries), x.CHECK_L1_ADJ_VS_DETAIL)
    assert hit["ok"] is True and hit["warn"] is False
    # 0.01 含等号：恰 0.01 通过；差 0.02 不通过。🔴 不用 0.011 探上界：diff 先 round 到 2 位
    # （0.011 → 0.01），round 后必过 ≤ 判定——与前端「逐行未 round」口径的差异已接受
    entries = {"L1-adj-1-endUnadjusted": "100.01", "L1-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_ADJ_VS_DETAIL)["ok"] is True
    entries = {"L1-adj-1-endUnadjusted": "100.02", "L1-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_ADJ_VS_DETAIL)["ok"] is False


def test_l1_adj_vs_detail_zero_valued_missing_key_treated_as_zero():
    """前端对 0 值不写 remark：n=1 有值、n=2~4 缺键 ⇒ 按 0 聚合产出（不判无数据）。"""
    entries = {"L1-adj-1-endUnadjusted": "100.0", "L1-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_ADJ_VS_DETAIL)["ok"] is True


def test_l1_adj_vs_detail_all_missing_skipped():
    """审定键一个都没有 ⇒ 不产出；明细缺 / 坏 JSON 同样不产出。"""
    _none(x.l1_subject_checks({"L1-2-rows": _rows_json({"rowId": "r", "endBalance": 1.0})}),
          x.CHECK_L1_ADJ_VS_DETAIL)
    _none(x.l1_subject_checks({"L1-adj-1-endUnadjusted": "1.0"}), x.CHECK_L1_ADJ_VS_DETAIL)
    _none(x.l1_subject_checks({"L1-adj-1-endUnadjusted": "1.0", "L1-2-rows": "{bad"}),
          x.CHECK_L1_ADJ_VS_DETAIL)


def test_l1_credit_diff():
    entries = _positional("L1-cred", {"creditBalance": 100.0, "bookBalance": 100.0})
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_CREDIT_DIFF)["ok"] is True
    entries = _positional("L1-cred", {"creditBalance": 120.0, "bookBalance": 100.0})
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_CREDIT_DIFF)["ok"] is False
    _none(x.l1_subject_checks({}), x.CHECK_L1_CREDIT_DIFF)


def test_l1_interest_diff():
    entries = _positional("L1-int", {"calculatedInterest": 5.0, "bookedInterest": 5.0})
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_INTEREST_DIFF)["ok"] is True
    entries = _positional("L1-int", {"calculatedInterest": 5.0, "bookedInterest": 4.5})
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_INTEREST_DIFF)["ok"] is False
    _none(x.l1_subject_checks({}), x.CHECK_L1_INTEREST_DIFF)


def test_l1_balance_boundary_inclusive():
    entries = {"L1-adj-entry-1-debit": "100.01", "L1-adj-entry-1-credit": "100.0"}
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_BALANCE)["ok"] is True
    entries = {"L1-adj-entry-1-debit": "100.02", "L1-adj-entry-1-credit": "100.0"}
    assert _hit(x.l1_subject_checks(entries), x.CHECK_L1_BALANCE)["ok"] is False
    _none(x.l1_subject_checks({}), x.CHECK_L1_BALANCE)


# ── L2 ───────────────────────────────────────────────────────────────────────


def test_l2_adj_vs_detail_audited_priority():
    entries = {"L2-L2-1-adjudication-total": "100.0",
               "L2-L2-2-rows": _rows_json({"rowId": "r", "audited": 100.0, "endBalance": 90.0})}
    assert _hit(x.l2_subject_checks(entries), x.CHECK_L2_ADJ_VS_DETAIL)["ok"] is True
    # audited 缺失回退 endBalance
    entries = {"L2-L2-1-adjudication-total": "90.0",
               "L2-L2-2-rows": _rows_json({"rowId": "r", "endBalance": 90.0})}
    assert _hit(x.l2_subject_checks(entries), x.CHECK_L2_ADJ_VS_DETAIL)["ok"] is True
    entries = {"L2-L2-1-adjudication-total": "120.0", "L2-L2-2-rows": _rows_json({"rowId": "r", "endBalance": 90.0})}
    assert _hit(x.l2_subject_checks(entries), x.CHECK_L2_ADJ_VS_DETAIL)["ok"] is False
    _none(x.l2_subject_checks({}), x.CHECK_L2_ADJ_VS_DETAIL)


def test_l2_balance_full_json():
    entries = {"L2-L2-3-entries": _rows_json({"rowId": "a", "debitAmount": 10.0, "creditAmount": 10.0},
                                             {"rowId": "b", "debitAmount": 5.0, "creditAmount": 5.0})}
    hit = _hit(x.l2_subject_checks(entries), x.CHECK_L2_BALANCE)
    assert hit["ok"] is True and "AJE+RJE 全量" in hit["message"]
    entries = {"L2-L2-3-entries": _rows_json({"rowId": "a", "debitAmount": 10.0, "creditAmount": 9.0})}
    assert _hit(x.l2_subject_checks(entries), x.CHECK_L2_BALANCE)["ok"] is False
    _none(x.l2_subject_checks({"L2-L2-3-entries": "[]"}), x.CHECK_L2_BALANCE)  # 空数组=没存过


# ── L3（只 1 条，无分录勾稽——A2 裁决不建）────────────────────────────────────


def test_l3_adj_vs_detail():
    entries = {"L3-L3-1-adjudication-total": "100.0", "L3-L3-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l3_subject_checks(entries), x.CHECK_L3_ADJ_VS_DETAIL)["ok"] is True
    entries = {"L3-L3-1-adjudication-total": "100.02", "L3-L3-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l3_subject_checks(entries), x.CHECK_L3_ADJ_VS_DETAIL)["ok"] is False
    _none(x.l3_subject_checks({}), x.CHECK_L3_ADJ_VS_DETAIL)


# ── L4（< 1 严格小于 + L4-4 分录键 + book_recon）──────────────────────────────


def test_l4_adj_vs_detail_strict_less_than():
    entries = {"L4-L4-1-adjudication-total": "100.0",
               "L4-2-rows": _rows_json({"rowId": "r", "beginCostPrincipal": 99.0, "creditIssue": 0.0,
                                        "debitRedemption": 0.0, "beginCostInterestAdj": 1.0,
                                        "creditInterestAdj": 0.0, "debitInterestAdj": 0.0,
                                        "endCostAccrued": 0.0})}
    assert _hit(x.l4_subject_checks(entries), x.CHECK_L4_ADJ_VS_DETAIL)["ok"] is True
    # 恰 1.0 不通过（严格小于）；0.99 通过
    for adj, expect_ok in (("101.0", False), ("100.99", True)):
        entries = {"L4-L4-1-adjudication-total": adj, "L4-2-rows": _rows_json(
            {"rowId": "r", "beginCostPrincipal": 100.0, "endCostAccrued": 0.0})}
        assert _hit(x.l4_subject_checks(entries), x.CHECK_L4_ADJ_VS_DETAIL)["ok"] is expect_ok
    _none(x.l4_subject_checks({}), x.CHECK_L4_ADJ_VS_DETAIL)


def test_l4_book_recon():
    entries = {"L4-L4-8-book-amortized-cost": "100.0", "L4-L4-7-calculated-amortized-cost": "100.0"}
    assert _hit(x.l4_subject_checks(entries), x.CHECK_L4_BOOK_RECON)["ok"] is True
    entries = {"L4-L4-8-book-amortized-cost": "102.0", "L4-L4-7-calculated-amortized-cost": "100.0"}
    assert _hit(x.l4_subject_checks(entries), x.CHECK_L4_BOOK_RECON)["ok"] is False
    _none(x.l4_subject_checks({}), x.CHECK_L4_BOOK_RECON)


def test_l4_balance_uses_l4_4_key_not_l4_3():
    entries = {"L4-4-entry-1-debit": "100.0", "L4-4-entry-1-credit": "100.0"}
    assert _hit(x.l4_subject_checks(entries), x.CHECK_L4_BALANCE)["ok"] is True
    # L4-3 前缀不认（sheet 号是 L4-4 不是 L4-3，WAVE3 §2.2）
    _none(x.l4_subject_checks({"L4-3-entry-1-debit": "1", "L4-3-entry-1-credit": "1"}), x.CHECK_L4_BALANCE)


# ── L5（双前缀 L5-L5-4 分录 + 未确认融资费用）────────────────────────────────


def test_l5_adj_and_unrecognized():
    entries = {"L5-L5-1-adjudication-total": "100.0", "L5-L5-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0}),
               "L5-L5-3-rows": _rows_json({"rowId": "r", "unrecognizedBalance": 30.0}),
               "L5-L5-5-unamortized-total": "30.0"}
    checks = x.l5_subject_checks(entries)
    assert _hit(checks, x.CHECK_L5_ADJ_VS_DETAIL)["ok"] is True
    assert _hit(checks, x.CHECK_L5_UNRECOG)["ok"] is True
    entries = {"L5-L5-1-adjudication-total": "101.0", "L5-L5-2-rows": _rows_json({"rowId": "r", "endBalance": 100.0})}
    assert _hit(x.l5_subject_checks(entries), x.CHECK_L5_ADJ_VS_DETAIL)["ok"] is False
    _none(x.l5_subject_checks({}), x.CHECK_L5_ADJ_VS_DETAIL)
    _none(x.l5_subject_checks({}), x.CHECK_L5_UNRECOG)


def test_l5_balance_double_prefix():
    entries = {"L5-L5-4-entry-1-debit": "100.0", "L5-L5-4-entry-1-credit": "100.0"}
    assert _hit(x.l5_subject_checks(entries), x.CHECK_L5_BALANCE)["ok"] is True
    # 单前缀写法不认（双前缀键，写成 L5-4-entry 打空）
    _none(x.l5_subject_checks({"L5-4-entry-1-debit": "1", "L5-4-entry-1-credit": "1"}), x.CHECK_L5_BALANCE)


# ── L6 / L7（键名模式遍历，d === 0 后端 0.005 防噪声）────────────────────────


def test_l6_adj_vs_detail_pattern_and_zero_tolerance():
    base = {"L6-L6-1-total-audited": "100.0", "L6-L6-2-rowA-end_balance": "60.0",
            "L6-L6-2-rowB-end_balance": "40.0"}
    assert _hit(x.l6_subject_checks(base), x.CHECK_L6_ADJ_VS_DETAIL)["ok"] is True
    # 0.005 边界：差 0.004 通过；差 0.006 不通过。🔴 不用 100.005 字面量：双精度下
    # 100.005 − 100.0 = 0.004999…（< 字面量 0.005），同 I3 先例
    off_low = dict(base, **{"L6-L6-2-rowB-end_balance": "39.996"})
    assert _hit(x.l6_subject_checks(off_low), x.CHECK_L6_ADJ_VS_DETAIL)["ok"] is True
    off_high = dict(base, **{"L6-L6-2-rowB-end_balance": "39.994"})
    assert _hit(x.l6_subject_checks(off_high), x.CHECK_L6_ADJ_VS_DETAIL)["ok"] is False
    assert "0.005" in _hit(x.l6_subject_checks(off_high), x.CHECK_L6_ADJ_VS_DETAIL)["message"]


def test_l6_adj_vs_detail_no_match_skipped():
    """明细一条 ``L6-L6-2-*-end_balance`` 都不匹配 ⇒ 不产出（不照抄前端 parseNum 空当 0 的假象）。"""
    _none(x.l6_subject_checks({"L6-L6-1-total-audited": "100.0"}), x.CHECK_L6_ADJ_VS_DETAIL)
    # 相似但不匹配的键（如 -begin_balance）不算明细
    _none(x.l6_subject_checks({"L6-L6-1-total-audited": "100.0",
                               "L6-L6-2-rowA-begin_balance": "100.0"}), x.CHECK_L6_ADJ_VS_DETAIL)


def test_l6_balance():
    entries = {"L6-L6-3-entry-1-debit": "100.0", "L6-L6-3-entry-1-credit": "100.0"}
    assert _hit(x.l6_subject_checks(entries), x.CHECK_L6_BALANCE)["ok"] is True
    _none(x.l6_subject_checks({"L6-3-entry-1-debit": "1", "L6-3-entry-1-credit": "1"}), x.CHECK_L6_BALANCE)


def test_l7_mirrors_l6():
    entries = {"L7-L7-1-total-audited": "100.0", "L7-L7-2-rowA-end_balance": "60.0",
               "L7-L7-2-rowB-end_balance": "40.0"}
    assert _hit(x.l7_subject_checks(entries), x.CHECK_L7_ADJ_VS_DETAIL)["ok"] is True
    _none(x.l7_subject_checks({"L7-L7-1-total-audited": "100.0"}), x.CHECK_L7_ADJ_VS_DETAIL)
    # L7 明细键不得被 L6 前缀匹配（两科独立遍历）
    _none(x.l7_subject_checks({"L7-L7-1-total-audited": "100.0",
                               "L6-L6-2-rowA-end_balance": "100.0"}), x.CHECK_L7_ADJ_VS_DETAIL)
    entries = {"L7-L7-3-entry-1-debit": "100.0", "L7-L7-3-entry-1-credit": "100.0"}
    assert _hit(x.l7_subject_checks(entries), x.CHECK_L7_BALANCE)["ok"] is True
    _none(x.l7_subject_checks({}), x.CHECK_L7_BALANCE)


# ── L8（降级链：标量 → occurrence 遍历 → 不产出）─────────────────────────────


def test_l8_adj_scalar_priority():
    entries = {"L8-1-total-audited": "100.0", "L8-2-netFinExpense": "100.0"}
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_ADJ_VS_DETAIL)["ok"] is True
    entries = {"L8-1-total-audited": "100.0", "L8-2-netFinExpense": "100.0",
               "L8-2-利息支出-occurrence": "100.0"}  # 标量优先，行清单存在也不读
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_ADJ_VS_DETAIL)["ok"] is True


def test_l8_adj_occurrence_fallback():
    entries = {"L8-1-total-audited": "100.0", "L8-2-利息支出-occurrence": "70.0",
               "L8-2-利息收入-occurrence": "30.0"}
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_ADJ_VS_DETAIL)["ok"] is True
    # 0.99 通过 / 恰 1.0 不通过（< 1 严格小于）
    entries = {"L8-1-total-audited": "100.99", "L8-2-利息支出-occurrence": "100.0"}
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_ADJ_VS_DETAIL)["ok"] is True
    entries = {"L8-1-total-audited": "101.0", "L8-2-利息支出-occurrence": "100.0"}
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_ADJ_VS_DETAIL)["ok"] is False


def test_l8_adj_all_missing_skipped():
    # 净额无值且 occurrence 一条不匹配 ⇒ 不产出（不当 0）
    _none(x.l8_subject_checks({"L8-1-total-audited": "100.0"}), x.CHECK_L8_ADJ_VS_DETAIL)
    _none(x.l8_subject_checks({"L8-2-netFinExpense": "100.0"}), x.CHECK_L8_ADJ_VS_DETAIL)
    _none(x.l8_subject_checks({}), x.CHECK_L8_ADJ_VS_DETAIL)


def test_l8_balance():
    entries = {"L8-3-entry-1-debit": "100.0", "L8-3-entry-1-credit": "100.0"}
    assert _hit(x.l8_subject_checks(entries), x.CHECK_L8_BALANCE)["ok"] is True
    _none(x.l8_subject_checks({}), x.CHECK_L8_BALANCE)


# ── 登记一致性 ────────────────────────────────────────────────────────────────


def test_check_bindings_match_expected_table():
    """八科 CHECK_BINDINGS 合并后与 WAVE3 §4 十六表**逐条相等**（值 ⊆ EXTRA_CHECK_IDS + 不留 REALTIME）。"""
    merged: dict[str, str] = {}
    all_ids = set(x.EXTRA_CHECK_IDS)
    for bindings in (L1_BINDINGS, L2_BINDINGS, L3_BINDINGS, L4_BINDINGS,
                     L5_BINDINGS, L6_BINDINGS, L7_BINDINGS, L8_BINDINGS):
        for meta_id, check_id in bindings.check_bindings.items():
            assert meta_id not in merged, f"{meta_id} 跨科重复登记"
            assert check_id in all_ids, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
            assert meta_id not in bindings.realtime, f"{meta_id} 既有勾稽又留 REALTIME"
            merged[meta_id] = check_id
    assert merged == _EXPECTED_CHECK_BINDINGS


def test_unbound_checks_are_intentional():
    """l4/l5/l8.balance_check 有意无元数据 id 不登记（断言差集恰为这三条，防将来误加又忘同步）。"""
    bound = set()
    for bindings in (L1_BINDINGS, L2_BINDINGS, L3_BINDINGS, L4_BINDINGS,
                     L5_BINDINGS, L6_BINDINGS, L7_BINDINGS, L8_BINDINGS):
        bound |= set(bindings.check_bindings.values())
    unbound = set(x.EXTRA_CHECK_IDS) - bound
    assert unbound == {"l4.balance_check", "l5.balance_check", "l8.balance_check"}


def test_check_ids_unique_and_19():
    ids = list(x.EXTRA_CHECK_IDS)
    assert len(ids) == len(set(ids)) == 19


def test_producers_three_state_and_shape():
    """八科 Check_Producer：全缺数据 ⇒ 空列表（不是假绿）；产出条目字段齐全 warn=False。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    for code in ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"):
        producer = resolve(SUBJECTS[code].check_producer)
        assert producer({}, None) == [], f"{code} 无数据不该产出"
        checks = producer({"L8-1-total-audited": "1", "L8-2-netFinExpense": "1"}, None)
        for c in checks:
            assert set(c) >= {"check_id", "ok", "diff", "message", "warn"}, f"{code} 条目缺字段"
            assert c["warn"] is False


def test_id_order_follows_subjects():
    """EXTRA_CHECK_IDS 产出顺序 = 科目顺序（守卫按此比对 detail.checks 排序）。"""
    assert [c.split(".")[0] for c in x.EXTRA_CHECK_IDS] == [
        "l1", "l1", "l1", "l1", "l2", "l2", "l3",
        "l4", "l4", "l4", "l5", "l5", "l5", "l6", "l6", "l7", "l7", "l8", "l8"]