"""F 循环 extra_checks 守卫测试（spec f-cycle-formula-second-tier-closure R2，2026-12-17）：
覆盖 :mod:`f_extra_checks` 的九条勾稽。每条测：一致 / 不一致 / 缺数据不产出（+ 口径边界）；
另钉各科 CHECK_BINDINGS 与 CHECK_* 常量一致、REALTIME 不回流、引擎级分派（tier_a.entry_checks
按 check_producer 产出并补 wp_code）。

口径证据 ``tmp_f_cycle_spec/W2_CALIBERS.md``（逐条读前端源码钉死）：
- F1 TB 核对容差 0.005（页面无容差，浮点噪声防御，分位差照抓）；F1 借贷平衡**精确相等**（F 唯一无容差）；
- F3 TB 核对 ``|diff| > 0.005`` 才算差；F3/F4/F5 借贷平衡 ``< 0.01`` 严格小于；
- F4 交叉验证两段各自 ``< 0.005`` AND；F5 TB 核对显示阈值 ``> 0.01``、上期 TB 为 0 不产出。
"""
from __future__ import annotations

import json

from app.services.formula_hub import f_extra_checks as x
from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub.f1_value_bindings import SUBJECT_BINDINGS as VB_F1
from app.services.formula_hub.f3_value_bindings import SUBJECT_BINDINGS as VB_F3
from app.services.formula_hub.f4_value_bindings import SUBJECT_BINDINGS as VB_F4
from app.services.formula_hub.f5_value_bindings import SUBJECT_BINDINGS as VB_F5


def _cell(value):
    return {"remark": str(value), "conclusion": None}


def _json_item(rows):
    return {"remark": json.dumps(rows, ensure_ascii=False), "conclusion": None}


# ── F1-1 审定合计 ↔ TB 1123 ────────────────────────────────────────────────


def _f1_aging_entries(within1=1000.0, y1to2=500.0, tb="1500"):
    entries = {
        "F1-adj-aging-within1-currentUnadjusted": _cell(within1),
        "F1-adj-aging-within1-currentAje": _cell(0),
        "F1-adj-aging-within1-currentRje": _cell(0),
        "F1-adj-aging-y1to2-currentUnadjusted": _cell(y1to2),
        "F1-adj-trial-balance-amount": _cell(tb),
        "F1-adj-nature-goods-currentUnadjusted": _cell(within1 + y1to2),
    }
    return entries


def test_f1_tb_diff_consistent():
    hit = x.f1_tb_diff_check(_f1_aging_entries(), None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_f1_tb_diff_mismatch():
    hit = x.f1_tb_diff_check(_f1_aging_entries(tb="1400"), None)
    assert hit["ok"] is False and hit["diff"] == 100.0  # 1500 − 1400（审定 − TB 方向）
    assert "须查明" in hit["message"]


def test_f1_tb_diff_tolerance_boundary():
    # 0.01 的分位差照抓（页面显示级）；1e-10 级双精度噪声不误报
    assert x.f1_tb_diff_check(_f1_aging_entries(tb="1499.99"), None)["ok"] is False
    hit = x.f1_tb_diff_check(_f1_aging_entries(within1=1000.0000000001, tb="1500"), None)
    assert hit["ok"] is True


def test_f1_tb_diff_no_data_skipped():
    entries = _f1_aging_entries()
    no_tb = {k: v for k, v in entries.items() if k != "F1-adj-trial-balance-amount"}
    assert x.f1_tb_diff_check(no_tb, None) is None
    no_aging = {k: v for k, v in entries.items() if not k.startswith("F1-adj-aging-")}
    assert x.f1_tb_diff_check(no_aging, None) is None
    assert x.f1_tb_diff_check({}, None) is None


def _f1_detail(*agings):
    """F1-2 明细行（只带审定账龄，其余字段页面聚合用不到）。"""
    return _json_item([{"rowId": f"r{i}", "customerName": f"单位{i}", "agingAudited": a}
                       for i, a in enumerate(agings)])


def test_f1_tb_diff_uses_detail_aging_without_manual_cells():
    """🔴 2026-12-22 修复点：审计师不改数时账龄逐格键不落库，页面用 F1-2 明细聚合 ⇒ 后端同样取明细。
    真实 7 个项目都是这种形态（只有 F1-det-rows + 推送的 F1-1-tb-amount），修复前恒不产出。"""
    entries = {
        "F1-det-rows": _f1_detail({"within1": 800.0, "y1to2": 0.0}, {"within1": 150.0, "y1to2": 50.0}),
        "F1-1-tb-amount": _cell(1000),
    }
    hit = x.f1_tb_diff_check(entries, None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0
    assert "公式推送" in hit["message"]
    entries["F1-1-tb-amount"] = _cell(990)
    assert x.f1_tb_diff_check(entries, None)["diff"] == 10.0


def test_f1_tb_diff_manual_cell_overrides_detail_row_by_row():
    """手工未审数只覆盖它那一行（页面 persist-first）；``'0'`` 也算手工值；AJE / RJE 照加。"""
    entries = {
        "F1-det-rows": _f1_detail({"within1": 800.0, "y1to2": 200.0, "y2to3": 30.0}),
        "F1-adj-aging-within1-currentUnadjusted": _cell(700),   # 覆盖明细 800
        "F1-adj-aging-y2to3-currentUnadjusted": _cell("0"),     # 手工 0 也覆盖明细 30
        "F1-adj-aging-y1to2-currentAje": _cell(5),              # 没手工未审数 ⇒ 未审取明细 200
        "F1-1-tb-amount": _cell(905),
    }
    hit = x.f1_tb_diff_check(entries, None)
    assert hit["ok"] is True, hit  # 700 + (200 + 5) + 0 = 905


def test_f1_tb_diff_saved_tb_wins_over_pushed():
    """页面保存过试算表数 ⇒ 用保存的（审计师可能手工改过），不用推送值。"""
    entries = {
        "F1-det-rows": _f1_detail({"within1": 1000.0}),
        "F1-adj-trial-balance-amount": _cell(1000),
        "F1-1-tb-amount": _cell(1200),
    }
    hit = x.f1_tb_diff_check(entries, None)
    assert hit["ok"] is True and "公式推送" not in hit["message"]


def test_f1_tb_diff_empty_detail_still_skipped():
    """明细表在但一行都没有、也没有手工键 ⇒ 区块为空，仍不产出（宁缺勿造底线）。"""
    assert x.f1_tb_diff_check({"F1-det-rows": _json_item([]), "F1-1-tb-amount": _cell(5)}, None) is None


def test_f1_tb_diff_ignores_manual_rows_outside_aging_segments():
    """有明细时，不属于任何账龄段的手工行（已删【测试】项目里的 ``r1``）页面不显示，不进合计。"""
    entries = {
        "F1-det-rows": _f1_detail({"within1": 800.0, "y1to2": 200.0}),
        "F1-adj-aging-r1-currentUnadjusted": _cell(100000),
        "F1-adj-aging-r1-currentAje": _cell(20000),
        "F1-1-tb-amount": _cell(1000),
    }
    assert x.f1_aging_subtotal(entries) == 1000.0
    assert x.f1_tb_diff_check(entries, None)["ok"] is True
    # 预设里有、明细里没出现的段（如五年预设的 y3to4）仍计入：可能是明细没有该段金额
    entries["F1-adj-aging-y3to4-currentUnadjusted"] = _cell(30)
    assert x.f1_aging_subtotal(entries) == 1030.0
    # 没有明细时拿不到段信息，手工行照算（与修复前一致）
    no_detail = {"F1-adj-aging-r1-currentUnadjusted": _cell(70)}
    assert x.f1_aging_subtotal(no_detail) == 70.0


# ── F1-3 借贷平衡（精确相等，F 循环唯一无容差） ───────────────────────────


def test_f1_balance_exact():
    entries = {"F1-aje-rows": _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.0},
                                          {"rowId": "a2", "debitAmount": 0.5, "creditAmount": 0.5}])}
    hit = x.f1_balance_check(entries, None)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_f1_balance_exact_no_tolerance():
    # F1 与 F3/F4/F5 不同：0.009 的分位差也不平衡（前端 debitTotal === creditTotal；
    # 把 exact 变异成 < 0.01 容差时本行打红。不钉 0.004 级更小的差：js_round2 后归 0.0，判定含糊）
    entries = {"F1-aje-rows": _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.009}])}
    assert x.f1_balance_check(entries, None)["ok"] is False


def test_f1_balance_imbalanced_and_skipped():
    entries = {"F1-aje-rows": _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 90.0}])}
    hit = x.f1_balance_check(entries, None)
    assert hit["ok"] is False and hit["diff"] == 10.0
    assert x.f1_balance_check({}, None) is None  # 无行不产出


# ── F3-1 审定合计 ↔ TB 2201 / F3-3 借贷平衡 ──────────────────────────────


def _f3_adj_row(row_key="goods", opening=1000.0, credit=200.0, debit=100.0, aje=0.0, rje=0.0):
    return {"rowKey": row_key, "label": row_key, "openingUnadjusted": opening, "openingAje": 0,
            "openingRje": 0, "periodCredit": credit, "periodDebit": debit,
            "closingAje": aje, "closingRje": rje, "indexRef": ""}


def _f3_entries(rows=None, tb="1100"):
    entries = {"F3-1-adj-rows": _json_item(rows if rows is not None else [_f3_adj_row()])}
    if tb is not None:
        entries["F3-1-adj-tb-2201"] = _cell(tb)
    return entries


def test_f3_tb_diff_consistent():
    # 审定合计 = (1000 + 200 − 100) + 0 + 0 = 1100；TB = 1100 ⇒ 一致
    hit = x.f3_tb_diff_check(_f3_entries(), None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0


def test_f3_tb_diff_mismatch():
    hit = x.f3_tb_diff_check(_f3_entries(tb="1000"), None)
    assert hit["ok"] is False and hit["diff"] == 100.0


def test_f3_tb_diff_tolerance_boundary():
    # 页面显示阈值 > 0.005（对未舍入差判定）；0.01 差算不一致。
    # 🔴 分位级「恰好 0.005」的边界不钉：页面判定用未舍入差、后端 diff 经 round2 展示，
    #    round2 会把 0.0049/0.0051 都归到 0.0（D4/D7 浮点事实先例——0.005 边界值双精度不可靠）
    assert x.f3_tb_diff_check(_f3_entries(tb="1099.99"), None)["ok"] is False
    assert x.f3_tb_diff_check(_f3_entries(tb="1100.01"), None)["ok"] is False
    assert x.f3_tb_diff_check(_f3_entries(tb="1100"), None)["ok"] is True


def test_f3_tb_diff_no_data_skipped():
    assert x.f3_tb_diff_check(_f3_entries(tb=None), None) is None  # TB 条目缺
    assert x.f3_tb_diff_check({"F3-1-adj-tb-2201": _cell("1100")}, None) is None  # 无行
    # 合计行偶有落库 ⇒ 跳过（不会双计）
    rows = [_f3_adj_row(), {"rowKey": "subtotal", "label": "合计", "openingUnadjusted": 2000.0,
                            "periodCredit": 400.0, "periodDebit": 200.0}]
    hit = x.f3_tb_diff_check(_f3_entries(rows=rows), None)
    assert hit["diff"] == 0.0


def test_f3_balance():
    entries = {"F3-3-rows": _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.005}])}
    assert x.f3_balance_check(entries, None)["ok"] is True  # < 0.01 严格小于
    entries["F3-3-rows"] = _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 99.0}])
    assert x.f3_balance_check(entries, None)["ok"] is False
    assert x.f3_balance_check({}, None) is None


# ── F4-1 交叉验证（两段 AND，0.005） / F4-3 借贷平衡 ──────────────────────


def _f4_adj_row(row_key="goods", opening=1000.0, aje=0.0, rje=0.0, closing=1100.0, caje=0.0, crje=0.0):
    return {"rowKey": row_key, "label": row_key, "openingUnadjusted": opening, "openingAje": aje,
            "openingRje": rje, "closingUnadjusted": closing, "closingAje": caje, "closingRje": crje}


def _f4_entries(nature=None, aging=None):
    entries: dict = {}
    if nature is not None:
        entries["F4-1-adj-nature-rows"] = _json_item(nature)
    if aging is not None:
        entries["F4-1-adj-aging-rows"] = _json_item(aging)
    return entries


def test_f4_cross_check_consistent():
    entries = _f4_entries(nature=[_f4_adj_row()], aging=[_f4_adj_row(row_key="within1")])
    hit = x.f4_cross_check(entries, None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_f4_cross_check_opening_and_closing_segments():
    # 期初差 10（不一致）+ 期末一致 ⇒ 整体不一致（AND），diff 记较大绝对值段
    entries = _f4_entries(nature=[_f4_adj_row(opening=1010.0, closing=1100.0)],
                          aging=[_f4_adj_row(row_key="within1", opening=1000.0, closing=1100.0)])
    hit = x.f4_cross_check(entries, None)
    assert hit["ok"] is False and hit["diff"] == 10.0
    # 期初一致 + 期末差 −0.02 ⇒ 不一致
    entries = _f4_entries(nature=[_f4_adj_row(closing=1100.0)],
                          aging=[_f4_adj_row(row_key="within1", closing=1100.02)])
    hit = x.f4_cross_check(entries, None)
    assert hit["ok"] is False and hit["diff"] == -0.02


def test_f4_cross_check_tolerance_boundary():
    entries = _f4_entries(nature=[_f4_adj_row(opening=1000.004)],
                          aging=[_f4_adj_row(row_key="within1", opening=1000.0)])
    assert x.f4_cross_check(entries, None)["ok"] is True  # < 0.005
    entries = _f4_entries(nature=[_f4_adj_row(opening=1000.01)],
                          aging=[_f4_adj_row(row_key="within1", opening=1000.0)])
    assert x.f4_cross_check(entries, None)["ok"] is False


def test_f4_cross_check_no_data_skipped():
    assert x.f4_cross_check(_f4_entries(nature=[_f4_adj_row()]), None) is None  # 账龄区块缺
    assert x.f4_cross_check(_f4_entries(), None) is None


def test_f4_balance():
    entries = {"F4-3-rows": _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.0}])}
    assert x.f4_balance_check(entries, None)["ok"] is True
    entries["F4-3-rows"] = _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 90.0}])
    assert x.f4_balance_check(entries, None)["ok"] is False
    assert x.f4_balance_check({}, None) is None


# ── F5-1 审定合计 ↔ TB 6401（本期 / 上期） / F5-4 借贷平衡 ────────────────


def _f5_adj_row(row_key="main-cogs", current=900.0, caje=0.0, crje=0.0, prior=800.0, paje=0.0, prje=0.0):
    return {"rowKey": row_key, "label": row_key, "currentUnadjusted": current, "currentAje": caje,
            "currentRje": crje, "priorUnadjusted": prior, "priorAje": paje, "priorRje": prje}


def _f5_entries(main=None, other=None, tb="900", prior_tb="800"):
    entries: dict = {}
    if main is not None:
        entries["F5-1-adj-main-rows"] = _json_item(main)
    if other is not None:
        entries["F5-1-adj-other-rows"] = _json_item(other)
    if tb is not None:
        entries["F5-1-adj-tb-6401"] = _cell(tb)
    if prior_tb is not None:
        entries["F5-1-adj-tb-6401-prior"] = _cell(prior_tb)
    return entries


def test_f5_tb_diff_consistent():
    entries = _f5_entries(main=[_f5_adj_row()], tb="900")
    hit = x.f5_tb_diff_check(entries, None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_f5_tb_diff_mismatch_round2():
    # variance 前端 round2：900.004 − 900 = 0.004 ⇒ round2 后 0.0 仍一致；910 − 900 = 10 差
    entries = _f5_entries(main=[_f5_adj_row(current=900.004)], tb="900")
    assert x.f5_tb_diff_check(entries, None)["ok"] is True
    entries = _f5_entries(main=[_f5_adj_row(current=910.0)], tb="900")
    hit = x.f5_tb_diff_check(entries, None)
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_f5_tb_diff_no_data_skipped():
    assert x.f5_tb_diff_check(_f5_entries(tb=None), None) is None  # TB 条目缺
    assert x.f5_tb_diff_check({"F5-1-adj-tb-6401": _cell("900")}, None) is None  # 审定行全缺
    # 条目存在但没录（前端 serialize 会把 0 写回）⇒ 按 0 比（前端同口径）
    hit = x.f5_tb_diff_check(_f5_entries(main=[_f5_adj_row()], tb="0"), None)
    assert hit["ok"] is False and hit["diff"] == 900.0


def test_f5_prior_tb_check():
    entries = _f5_entries(main=[_f5_adj_row()], tb="900", prior_tb="800")
    hit = x.f5_prior_tb_check(entries, None)
    assert hit is not None and hit["ok"] is True
    entries["F5-1-adj-tb-6401-prior"] = _cell("700")
    assert x.f5_prior_tb_check(entries, None)["diff"] == 100.0
    # 上期 TB 条目缺 / 为 0（没录）⇒ 不产出
    assert x.f5_prior_tb_check(_f5_entries(main=[_f5_adj_row()], prior_tb=None), None) is None
    assert x.f5_prior_tb_check(_f5_entries(main=[_f5_adj_row()], prior_tb="0"), None) is None


def test_f5_balance_and_two_sections():
    entries = _f5_entries(main=[_f5_adj_row()], other=[_f5_adj_row(row_key="other")])
    # 本期审定 = 900 + 900 = 1800；两区都进合计
    hit = x.f5_tb_diff_check(entries, None)
    assert hit["diff"] == 900.0
    entries["F5-4-rows"] = _json_item([{"rowId": "a1", "debitAmount": 100.0, "creditAmount": 100.0}])
    assert x.f5_balance_check(entries, None)["ok"] is True
    assert x.f5_balance_check({}, None) is None


# ── 科目分派与登记一致性 ──────────────────────────────────────────────────


def test_subject_dispatch_per_code():
    """四个科目分派入口互不串台：F1 的 entries 进 F3 入口不产出任何勾稽。"""
    entries = _f1_aging_entries()
    assert x.f1_subject_checks(entries, None), "F1 入口应产出"
    assert all(not c["check_id"].startswith(("f3.", "f4.", "f5.")) for c in x.f1_subject_checks(entries, None))
    assert x.f3_subject_checks(entries, None) == []
    assert x.f5_subject_checks(_f5_entries(main=[_f5_adj_row()], tb="900"), None)


def test_check_bindings_match_constants():
    """各科 CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    pairs = ((VB_F1, ("F1", "f1_subject_checks")), (VB_F3, ("F3", "f3_subject_checks")),
             (VB_F4, ("F4", "f4_subject_checks")), (VB_F5, ("F5", "f5_subject_checks")))
    for vb, (code, _) in pairs:
        assert vb.check_bindings, code
        for meta_id, check_id in vb.check_bindings.items():
            assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
            assert meta_id not in vb.realtime, f"{meta_id} 既有勾稽又留 REALTIME"
    bound = {c for vb, _ in pairs for c in vb.check_bindings.values()}
    assert bound == set(x.EXTRA_CHECK_IDS), "九条勾稽都要有元数据 id 映射"


def test_check_producers_registered():
    """formula_subjects 四科 check_producer 登记且可解析到本模块入口。"""
    for code, name in (("F1", "f1_subject_checks"), ("F3", "f3_subject_checks"),
                       ("F4", "f4_subject_checks"), ("F5", "f5_subject_checks")):
        spec = fs.SUBJECTS[code]
        assert spec.check_producer, code
        assert fs.resolve(spec.check_producer).__name__ == name, code


def test_entry_checks_dispatch_for_f1():
    """引擎级分派：NoteDirectBinding.entry_checks 按 check_producer 产出 F1 勾稽并补 wp_code。

    F1~F5 在 formula_push 注册表里走 ``note_direct:note_direct_for``（非 tier_a）；F 科勾稽只读
    responses（tb_rows=None），未登记 check_producer 的科目（J/L/M 等）经同一方法产出空。
    """
    from app.services.formula_push.bindings.note_direct import NoteDirectBinding

    binding = NoteDirectBinding("F1", ("1123",), "预付款项")
    entries = {k: v["remark"] for k, v in _f1_aging_entries(tb="1400").items()}
    got = binding.entry_checks(entries)
    assert any(c["check_id"] == x.CHECK_F1_TB_DIFF and c["wp_code"] == "F1" for c in got)
    assert all(c.get("warn") is False for c in got)
    # 无 check_producer 的科目 ⇒ 空（不炸）
    other = NoteDirectBinding("K1", ("6602",), "管理费用")
    assert other.entry_checks(entries) == []


def test_f3_tb_diff_uses_canonical_then_live_tb():
    entries = _f3_entries(tb=None)
    entries["F3-1-tb-amount"] = _cell("1100")
    assert x.f3_tb_diff_check(entries, None)["ok"] is True
    entries.pop("F3-1-tb-amount")
    tb_rows = [{"key": "F3-note-2201", "ending": 1100, "ending_resolved": True,
                "is_total": False, "is_memo": False}]
    assert x.f3_tb_diff_check(entries, tb_rows)["ok"] is True


def test_f5_tb_diff_live_tb_uses_6401_plus_6402():
    entries = _f5_entries(main=[_f5_adj_row(current=900)], tb=None)
    entries.pop("F5-1-adj-tb-6401-prior", None)
    tb_rows = [
        {"key": "F5-note-6401", "ending": 700, "ending_resolved": True, "is_total": False, "is_memo": False},
        {"key": "F5-note-6402", "ending": 200, "ending_resolved": True, "is_total": False, "is_memo": False},
    ]
    hit = x.f5_tb_diff_check(entries, tb_rows)
    assert hit is not None and hit["ok"] is True and "6401+6402" in hit["message"]


def _live(key: str, ending: float) -> dict:
    return {"key": key, "ending": ending, "ending_resolved": True, "is_total": False, "is_memo": False}


def test_f_tb_side_live_tb_wins_over_saved_values():
    """门禁传实时 TB ⇒ 以实时值为准；页面保存值 / 推送快照不一致时说明写出两个数（R2）。"""
    f1 = _f1_aging_entries(tb="1500")                      # 账龄合计 1500，页面保存 1500
    f1["F1-1-tb-amount"] = _cell(1500)
    hit = x.f1_tb_diff_check(f1, [_live("F1-note-1123", 1600)])
    assert hit["ok"] is False and hit["diff"] == -100.0
    assert "页面保存的试算表数（F1-adj-trial-balance-amount）1,500.00 与当前试算表 1,600.00 不一致" in hit["message"]
    assert "推送写入的试算表数（F1-1-tb-amount）1,500.00" in hit["message"]
    assert "取公式推送" not in hit["message"]

    f3 = _f3_entries(tb="999")                             # 页面键过期，实时 1100 = 审定合计
    hit = x.f3_tb_diff_check(f3, [_live("F3-note-2201", 1100)])
    assert hit["ok"] is True and "（TB 2201）" in hit["message"] and "请在页面更新" in hit["message"]

    f5 = _f5_entries(main=[_f5_adj_row(current=900)], tb="700")   # 页面只录了 6401
    hit = x.f5_tb_diff_check(f5, [_live("F5-note-6401", 700), _live("F5-note-6402", 200)])
    assert hit["ok"] is True and "TB 6401+6402" in hit["message"] and "700.00 与当前试算表 900.00" in hit["message"]


def test_f_tb_side_without_live_keeps_saved_order():
    """推送时 tb_rows=None / 试算表缺该科目 ⇒ 原顺序（页面保存值 → 推送键），不提示差异。"""
    f1 = _f1_aging_entries(tb="1500")
    f1["F1-1-tb-amount"] = _cell(1200)
    hit = x.f1_tb_diff_check(f1, None)
    assert hit["ok"] is True and "不一致" not in hit["message"]
    f1.pop("F1-adj-trial-balance-amount")
    hit = x.f1_tb_diff_check(f1, [_live("F1-note-1221", 1500)])   # 没有 1123 行
    assert hit["diff"] == 300.0 and "取公式推送" in hit["message"]

    f5 = _f5_entries(main=[_f5_adj_row(current=900)], tb="900")
    only_6401 = [_live("F5-note-6401", 700)]                       # 6402 未解析 ⇒ 取不到实时值
    hit = x.f5_tb_diff_check(f5, only_6401)
    assert hit["ok"] is True and "（F5-1-adj-tb-6401）" in hit["message"]
