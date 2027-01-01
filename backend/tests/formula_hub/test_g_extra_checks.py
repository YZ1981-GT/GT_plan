"""G 循环 extra_checks 守卫测试（spec g-cycle-formula-second-tier-closure 任务 4.4，2026-12-18）。

覆盖 ``g_extra_checks.py`` 的七条勾稽（G1/G4/G5/G6 四科，单模块按科分节 ⇒ 单守卫文件，
同 ``test_i_extra_checks.py`` / ``test_jk_extra_checks.py`` 多科先例）：每条测 一致 / 不一致 /
缺数据不产出 三条路径 + 口径边界（tb_diff 族 |diff| ≤ 0.005、借贷平衡族严格 < 且判定用 round 前
原始差、G5 借贷平衡容差 **0.01** 与其余 0.005 并存、G1 审定合计复算不含 carrying 行、
G5 净值 = 余额一年以上 − 坏账一年以上、全 0 分录视为未录入不产出、``debitAmount ?? debit``
回退链）；另钉 CHECK_BINDINGS 与 ``EXTRA_CHECK_IDS`` 一致、REALTIME 零重叠（同 ``test_d6_extra_checks.py``
样板），四科 Check_Producer 三态与产出形态。

口径唯一来源 ``tmp_g_formula_review/CHECK_FACTS.md``：右值统一取推送键 ``G{c}-1-tb-amount``
（不用页面键、不用 G1 恒不写入的 ``adjudicated-amount`` 事件链）。真库 G 系 rows 键全空
⇒ 全部用例用构造数据（CHECK_FACTS §3 提示 4）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import g_extra_checks as x
from app.services.formula_hub.g1_value_bindings import SUBJECT_BINDINGS as G1_BINDINGS
from app.services.formula_hub.g4_value_bindings import SUBJECT_BINDINGS as G4_BINDINGS
from app.services.formula_hub.g5_value_bindings import SUBJECT_BINDINGS as G5_BINDINGS
from app.services.formula_hub.g6_value_bindings import SUBJECT_BINDINGS as G6_BINDINGS

_ALL_BINDINGS = (G1_BINDINGS, G4_BINDINGS, G5_BINDINGS, G6_BINDINGS)


def _hit(checks: list[dict], check_id: str) -> dict:
    hits = [c for c in checks if c["check_id"] == check_id]
    assert len(hits) == 1, f"{check_id} 产出 {len(hits)} 条"
    return hits[0]


def _none(checks: list[dict], check_id: str) -> None:
    assert not [c for c in checks if c["check_id"] == check_id], f"{check_id} 不该产出"


def _rows_json(*rows) -> str:
    return json.dumps(list(rows), ensure_ascii=False)


# ── G1（交易性金融资产） ────────────────────────────────────────────────────


def _g1_rows(**leaves) -> str:
    """审定表 keyed store：每个 leaf = ``{未审, 账项调整}``；默认 0。"""
    return json.dumps({k: {"closingUnadjusted": v, "closingAdjustment": a}
                       for k, (v, a) in leaves.items()}, ensure_ascii=False)


def _g1_ok_entries() -> dict:
    """cost 100+5 / fv 50 / 超一年 20 ⇒ 审定合计 135；TB 推送键 135 ⇒ 一致。"""
    return {"G1-1-rows": _g1_rows(**{"cost-trading-debt": (100, 5), "fv-trading-debt": (50, 0),
                                     "footer-over-one-year": (20, 0)}),
            "G1-1-tb-amount": "135"}


def test_g1_tb_diff_consistent():
    checks = x.g1_subject_checks(_g1_ok_entries(), None)
    hit = _hit(checks, x.CHECK_G1_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    assert "0.005" in hit["message"]  # 页面口径是精确比较，后端有意偏离须在文案注明


def test_g1_tb_diff_direction_is_mine_minus_tb():
    """diff 符号 = 本表 − 对方（页面同向），不通过。"""
    entries = _g1_ok_entries()
    entries["G1-1-tb-amount"] = "100"
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 35.0
    entries = _g1_ok_entries()
    entries["G1-1-tb-amount"] = "200"
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)
    assert hit["diff"] == -65.0  # 反向：本表小于 TB


def test_g1_tb_diff_boundary_inclusive():
    """判定 |diff| ≤ 0.005（页面「≠0 即红」的有意偏离，CHECK_FACTS §1.1）：0.004 过 / 0.01 不过。
    🔴 不用 100.005：双精度下 100.005 − 100.0 = 0.0049999…（< 字面量 0.005），边界值不可表示，
    同 I/D4/D7 先例用 0.004 / 0.01 两点夹住。"""
    entries = _g1_ok_entries()
    entries["G1-1-rows"] = _g1_rows(**{"cost-trading-debt": (135.004, 0), "footer-over-one-year": (0, 0)})
    entries["G1-1-tb-amount"] = "135"
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)["ok"] is True
    entries["G1-1-rows"] = _g1_rows(**{"cost-trading-debt": (135.01, 0), "footer-over-one-year": (0, 0)})
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)["ok"] is False


def test_g1_tb_diff_carrying_rows_not_double_counted():
    """carrying 段是派生层（= cost + fv 逐格相加），计入会双计 ⇒ 复算只取 cost/fv 段。"""
    entries = {"G1-1-rows": _g1_rows(**{"cost-trading-debt": (100, 0),
                                        "carrying-trading-debt": (100, 0)}),
               "G1-1-tb-amount": "100"}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_g1_tb_diff_class_and_subtotal_rows_excluded():
    """``__class`` 小节头 / ``__subtotal`` 段小计不是可编辑 leaf，不得计入。"""
    entries = {"G1-1-rows": _g1_rows(**{"cost-trading-debt": (80, 0),
                                        "cost-trading-debt__subtotal": (80, 0),
                                        "cost-trading__class": (80, 0),
                                        "cost__header": (80, 0)}),
               "G1-1-tb-amount": "80"}
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)["ok"] is True


def test_g1_tb_diff_missing_skipped():
    """三态：rows 缺 / 空对象 / 坏 JSON / 无数组行 / 无可编辑 leaf / TB 键缺 / TB 非数。"""
    _none(x.g1_subject_checks({}, None), x.CHECK_G1_TB_DIFF)
    _none(x.g1_subject_checks({"G1-1-rows": "{}", "G1-1-tb-amount": "135"}, None), x.CHECK_G1_TB_DIFF)
    _none(x.g1_subject_checks({"G1-1-rows": "{bad", "G1-1-tb-amount": "135"}, None), x.CHECK_G1_TB_DIFF)
    _none(x.g1_subject_checks({"G1-1-rows": "[]", "G1-1-tb-amount": "135"}, None), x.CHECK_G1_TB_DIFF)
    # 只有段头/小计 ⇒ 无可编辑 leaf，视为未录入
    _none(x.g1_subject_checks({"G1-1-rows": _g1_rows(**{"cost__header": (1, 0)}),
                               "G1-1-tb-amount": "0"}, None), x.CHECK_G1_TB_DIFF)
    # 有 leaf 但推送键缺 / 非数 ⇒ 不产出（宁缺勿造，不当 0）
    _none(x.g1_subject_checks({"G1-1-rows": _g1_rows(**{"cost-trading-debt": (1, 0)})}, None),
          x.CHECK_G1_TB_DIFF)
    entries = _g1_ok_entries()
    entries["G1-1-tb-amount"] = "abc"
    _none(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)


def test_g1_voucher_balance_balanced():
    entries = {"G1-3-rows": _rows_json({"debitAmount": 1000.0, "creditAmount": 1000.0},
                                       {"debitAmount": 500.0, "creditAmount": 500.0})}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_g1_voucher_balance_imbalanced_and_direction():
    entries = {"G1-3-rows": _rows_json({"debitAmount": 1000.0, "creditAmount": 999.0})}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 1.0  # 借 − 贷
    entries = {"G1-3-rows": _rows_json({"debitAmount": 999.0, "creditAmount": 1000.0})}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["diff"] == -1.0


def test_g1_voucher_balance_boundary_strict():
    """|diff| < 0.005 严格小于（``useG1Adjustment.isBalanced``）；判定用 round 前原始差。
    三档一起钉：raw 0.004 过 / raw **恰 0.005** 不过（``<`` 改成 ``<=`` 的变异在此打红）/ raw 0.01 不过。
    🔴 恰 0.005 只能用亚单位金额构造（0.003 + 0.003 − 0.001 在双精度下正好等于字面量 0.005；
    100.005 − 100.0 = 0.0049999… 落在容差另一侧，放大到万元级后边界不可表示——同 I/D4/D7 先例）。"""
    entries = {"G1-3-rows": _rows_json({"debitAmount": 100.0, "creditAmount": 99.996})}  # raw 0.004
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)["ok"] is True
    entries = {"G1-3-rows": _rows_json({"debitAmount": 0.003, "creditAmount": 0.001},
                                       {"debitAmount": 0.003, "creditAmount": 0.0})}  # raw 恰 0.005
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 0.01  # round 2 展示 0.01，判定走原始差
    entries = {"G1-3-rows": _rows_json({"debitAmount": 100.01, "creditAmount": 100.0})}  # raw 0.01
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 0.01
    # round 前判定：raw 0.006 round 2 后是 0.01，判定必须用原始差 0.006 > 0.005 ⇒ 不通过
    entries = {"G1-3-rows": _rows_json({"debitAmount": 100.006, "creditAmount": 100.0})}
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)["ok"] is False


def test_voucher_balance_judged_on_raw_diff_not_rounded():
    """借贷判定必须用 round 前原始差：raw 0.0049 展示 diff = 0.0 却仍须通过。

    若判定误写成 ``abs(round(raw_diff, 2))`` 并与更紧的阈值比，本例语义会漂——与上一条
    together 把「判定用原始差 + 容差 0.005」两侧都钉住。
    """
    entries = {"G1-3-rows": _rows_json({"debitAmount": 100.0049, "creditAmount": 100.0})}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0  # 展示 round 2 = 0.0，判定 0.0049 < 0.005


def test_g5_voucher_balance_boundary_at_tolerance_fails():
    """G5 严格 < 0.01：raw **恰 0.01**（0.006 + 0.006 − 0.001 − 0.001）不通过。"""
    entries = {"G5-4-rows": _rows_json({"debitAmount": 0.006, "creditAmount": 0.001},
                                       {"debitAmount": 0.006, "creditAmount": 0.001})}
    hit = _hit(x.g5_subject_checks(entries, None), x.CHECK_G5_VOUCHER_BALANCE)
    assert hit["ok"] is False


def test_g1_voucher_balance_field_fallback():
    """前端 normalize 回退链 ``debitAmount ?? debit``；两字段并存时以 debitAmount 为准。"""
    entries = {"G1-3-rows": _rows_json({"debit": 500.0, "credit": 500.0})}
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)["ok"] is True
    entries = {"G1-3-rows": _rows_json({"debitAmount": 10.0, "debit": 999.0,
                                        "creditAmount": 10.0, "credit": 999.0})}
    hit = _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_VOUCHER_BALANCE)
    assert hit["diff"] == 0.0


def test_g1_voucher_balance_missing_skipped():
    """三态：键缺 / 空数组 / 坏 JSON / 非数组 / 全 0 空行（G6 loadEntries 形态）。"""
    _none(x.g1_subject_checks({}, None), x.CHECK_G1_VOUCHER_BALANCE)
    _none(x.g1_subject_checks({"G1-3-rows": "[]"}, None), x.CHECK_G1_VOUCHER_BALANCE)
    _none(x.g1_subject_checks({"G1-3-rows": "xx"}, None), x.CHECK_G1_VOUCHER_BALANCE)
    _none(x.g1_subject_checks({"G1-3-rows": "{}"}, None), x.CHECK_G1_VOUCHER_BALANCE)
    _none(x.g1_subject_checks({"G1-3-rows": _rows_json({"debitAmount": 0, "creditAmount": 0})}, None),
          x.CHECK_G1_VOUCHER_BALANCE)


# ── G4（债权投资） ─────────────────────────────────────────────────────────


def _g4_rows(**cells) -> str:
    return json.dumps({k: {"closingUnadjusted": v, "closingAdjustment": a}
                       for k, (v, a) in cells.items()}, ensure_ascii=False)


def _g4_ok_entries() -> dict:
    """原值 1000+500(+100) − 减值 200+100 − 原值一年内 200 = 1100。"""
    return {"G4-1-rows": _g4_rows(**{"original-individual": (1000, 0),
                                     "original-portfolio": (500, 100),
                                     "impairment-individual": (200, 0),
                                     "impairment-portfolio": (100, 0),
                                     "original__one-year": (200, 0)}),
            "G4-1-tb-amount": "1100"}


def test_g4_tb_diff_consistent():
    hit = _hit(x.g4_subject_checks(_g4_ok_entries(), None), x.CHECK_G4_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_g4_tb_diff_direction():
    entries = _g4_ok_entries()
    entries["G4-1-tb-amount"] = "1000"
    hit = _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 100.0


def test_g4_tb_diff_boundary_inclusive():
    """同 G1：|diff| ≤ 0.005 判过；0.004 过 / 0.01 不过。"""
    entries = _g4_ok_entries()
    entries["G4-1-rows"] = _g4_rows(**{"original-individual": (1100.004, 0)})
    entries["G4-1-tb-amount"] = "1100"
    assert _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_TB_DIFF)["ok"] is True
    entries["G4-1-rows"] = _g4_rows(**{"original-individual": (1100.01, 0)})
    assert _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_TB_DIFF)["ok"] is False


def test_g4_tb_diff_subtotal_and_net_rows_not_double_counted():
    """``__subtotal`` 与派生 ``net-*`` 行不计入（净值是复算出来的，读进去会双计）。"""
    entries = {"G4-1-rows": _g4_rows(**{"original-individual": (900, 0),
                                        "original-portfolio": (200, 0),
                                        "original__subtotal": (1100, 0),
                                        "impairment__subtotal": (0, 0),
                                        "net__net": (1100, 0)}),
               "G4-1-tb-amount": "1100"}
    assert _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_TB_DIFF)["ok"] is True


def test_g4_tb_diff_missing_skipped():
    _none(x.g4_subject_checks({}, None), x.CHECK_G4_TB_DIFF)
    _none(x.g4_subject_checks({"G4-1-rows": "{}", "G4-1-tb-amount": "1100"}, None), x.CHECK_G4_TB_DIFF)
    # 无原值 leaf（只有减值行）⇒ 未录入
    _none(x.g4_subject_checks({"G4-1-rows": _g4_rows(**{"impairment-individual": (1, 0)}),
                               "G4-1-tb-amount": "0"}, None), x.CHECK_G4_TB_DIFF)
    _none(x.g4_subject_checks({"G4-1-rows": _g4_rows(**{"original-individual": (1, 0)})}, None),
          x.CHECK_G4_TB_DIFF)


def test_g4_tb_net_row_subtracts_provision_and_one_year():
    """新净额行是原值 − 减值，勾稽再扣一年内到期；页面净值 1100 对应净额行 1300。"""
    entries = _g4_ok_entries()
    rows = [{"key": "G4-tb-net", "ending": 1300, "ending_resolved": True,
             "is_total": False, "is_memo": False}]
    hit = _hit(x.g4_subject_checks(entries, rows), x.CHECK_G4_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0
    rows[0]["ending"] = 1504
    hit = _hit(x.g4_subject_checks(entries, rows), x.CHECK_G4_TB_DIFF)
    assert hit["ok"] is False


def test_g4_balance_tolerance_balanced_and_imbalanced():
    entries = {"G4-3-rows": _rows_json({"debitAmount": 2000.0, "creditAmount": 2000.0})}
    hit = _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_BALANCE_TOLERANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    entries = {"G4-3-rows": _rows_json({"debitAmount": 2000.0, "creditAmount": 1999.0})}
    hit = _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_BALANCE_TOLERANCE)
    assert hit["ok"] is False and hit["diff"] == 1.0


def test_g4_balance_tolerance_boundary_strict():
    entries = {"G4-3-rows": _rows_json({"debitAmount": 100.0, "creditAmount": 99.996})}  # raw 0.004
    assert _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_BALANCE_TOLERANCE)["ok"] is True
    entries = {"G4-3-rows": _rows_json({"debitAmount": 100.0, "creditAmount": 99.99})}  # raw 0.01
    assert _hit(x.g4_subject_checks(entries, None), x.CHECK_G4_BALANCE_TOLERANCE)["ok"] is False


def test_g4_balance_tolerance_missing_skipped():
    _none(x.g4_subject_checks({}, None), x.CHECK_G4_BALANCE_TOLERANCE)
    _none(x.g4_subject_checks({"G4-3-rows": "[]"}, None), x.CHECK_G4_BALANCE_TOLERANCE)
    _none(x.g4_subject_checks({"G4-3-rows": _rows_json({"debitAmount": 0, "creditAmount": 0})}, None),
          x.CHECK_G4_BALANCE_TOLERANCE)


# ── G5（长期应收款） ───────────────────────────────────────────────────────


def _g5_rows(**cells) -> str:
    """G5 审定表：审定 = 未审 + AJE + RJE（三字段分列，与 G1/G4 的 adjustment 不同）。"""
    out = {}
    for key, (unadj, aje, rje) in cells.items():
        out[key] = {"closingUnadjusted": unadj, "closingAJE": aje, "closingRJE": rje}
    return json.dumps(out, ensure_ascii=False)


def _g5_ok_entries() -> dict:
    """余额一年以上 (300+10+5 + 400 + 500) − 200 = 1015；坏账 (100+50) − 50 = 100 ⇒ 净额 915。"""
    return {"G5-1-rows": _g5_rows(**{"gross-individual": (300, 10, 5),
                                     "gross-collective-business": (400, 0, 0),
                                     "gross-collective-customer": (500, 0, 0),
                                     "gross-one-year": (200, 0, 0),
                                     "provision-individual": (100, 0, 0),
                                     "provision-collective-business": (50, 0, 0),
                                     "provision-collective-customer": (0, 0, 0),
                                     "provision-one-year": (50, 0, 0)}),
            "G5-1-tb-amount": "915"}


def test_g5_tb_check_consistent():
    hit = _hit(x.g5_subject_checks(_g5_ok_entries(), None), x.CHECK_G5_TB_CHECK)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    assert "0.005" in hit["message"]  # 页面无阈值、后端按平台惯例，文案须注明


def test_g5_tb_check_direction():
    entries = _g5_ok_entries()
    entries["G5-1-tb-amount"] = "815"
    hit = _hit(x.g5_subject_checks(entries, None), x.CHECK_G5_TB_CHECK)
    assert hit["ok"] is False and hit["diff"] == 100.0


def test_g5_tb_check_subtotal_rows_not_double_counted():
    """段小计/净值行不在 leaf 集合内（前端 ``leafKeysForSection`` 只有三个 method 行）。"""
    entries = {"G5-1-rows": _g5_rows(**{"gross-individual": (900, 0, 0),
                                        "gross-collective-business": (200, 0, 0),
                                        "gross__subtotal": (1100, 0, 0),
                                        "net__row": (1100, 0, 0)}),
               "G5-1-tb-amount": "1100"}
    assert _hit(x.g5_subject_checks(entries, None), x.CHECK_G5_TB_CHECK)["ok"] is True


def test_g5_tb_check_missing_skipped():
    _none(x.g5_subject_checks({}, None), x.CHECK_G5_TB_CHECK)
    _none(x.g5_subject_checks({"G5-1-rows": "{}", "G5-1-tb-amount": "915"}, None), x.CHECK_G5_TB_CHECK)
    # 无余额 leaf（只有坏账行）⇒ 未录入
    _none(x.g5_subject_checks({"G5-1-rows": _g5_rows(**{"provision-individual": (1, 0, 0)}),
                               "G5-1-tb-amount": "0"}, None), x.CHECK_G5_TB_CHECK)
    _none(x.g5_subject_checks({"G5-1-rows": _g5_rows(**{"gross-individual": (1, 0, 0)})}, None),
          x.CHECK_G5_TB_CHECK)


def test_g5_voucher_balance_tolerance_is_001_not_005():
    """🔴 G5 容差 **0.01**（``isDebitCreditBalanced``），与 G1/G4/G6 的 0.005 不同。
    raw 0.009 仍通过 / raw 0.01 不通过 —— 两条 together 钉死边界，防误改成 0.005 的变异存活。"""
    entries = {"G5-4-rows": _rows_json({"debitAmount": 100.009, "creditAmount": 100.0})}
    assert _hit(x.g5_subject_checks(entries, None), x.CHECK_G5_VOUCHER_BALANCE)["ok"] is True
    entries = {"G5-4-rows": _rows_json({"debitAmount": 100.0, "creditAmount": 99.99})}
    hit = _hit(x.g5_subject_checks(entries, None), x.CHECK_G5_VOUCHER_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 0.01


def test_g5_voucher_balance_missing_skipped():
    _none(x.g5_subject_checks({}, None), x.CHECK_G5_VOUCHER_BALANCE)
    _none(x.g5_subject_checks({"G5-4-rows": "[]"}, None), x.CHECK_G5_VOUCHER_BALANCE)
    _none(x.g5_subject_checks({"G5-4-rows": _rows_json({"debitAmount": 0, "creditAmount": 0})}, None),
          x.CHECK_G5_VOUCHER_BALANCE)


# ── G6（其他债权投资） ─────────────────────────────────────────────────────


def test_g6_voucher_balance_balanced_and_imbalanced():
    entries = {"G6-4-rows": _rows_json({"debitAmount": 300.0, "creditAmount": 300.0,
                                        "accountName": "其他债权投资"})}
    hit = _hit(x.g6_subject_checks(entries, None), x.CHECK_G6_VOUCHER_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    entries = {"G6-4-rows": _rows_json({"debitAmount": 300.0, "creditAmount": 299.0})}
    hit = _hit(x.g6_subject_checks(entries, None), x.CHECK_G6_VOUCHER_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 1.0


def test_g6_voucher_balance_zero_empty_row_skipped():
    """前端 ``loadEntries`` 空表给一条全 0 空行 ⇒ 后端视为未录入，不产出恒过占位。"""
    _none(x.g6_subject_checks({"G6-4-rows": _rows_json(
        {"debitAmount": 0, "creditAmount": 0, "accountName": "其他债权投资"})}, None),
        x.CHECK_G6_VOUCHER_BALANCE)
    _none(x.g6_subject_checks({}, None), x.CHECK_G6_VOUCHER_BALANCE)
    _none(x.g6_subject_checks({"G6-4-rows": "xx"}, None), x.CHECK_G6_VOUCHER_BALANCE)


# ── check_producer 出口与登记一致性 ────────────────────────────────────────


def test_extra_check_ids_seven_and_well_formed():
    assert set(x.EXTRA_CHECK_IDS) == {
        "g1.tb_diff", "g1.voucher_balance", "g4.tb_diff", "g4.balance_tolerance",
        "g5.tb_check", "g5.voucher_balance", "g6.voucher_balance"}


def test_producers_three_state_and_shape():
    """四科 Check_Producer：全缺数据 ⇒ 空列表（不是假绿）；产出条目字段齐全、warn 恒 False。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    for code in ("G1", "G4", "G5", "G6"):
        producer = resolve(SUBJECTS[code].check_producer)
        assert producer({}, None) == [], f"{code} 无数据不该产出"
        checks = producer(_g1_ok_entries(), None)
        for c in checks:
            assert set(c) >= {"check_id", "ok", "diff", "message", "warn"}, f"{code} 条目缺字段"
            assert c["warn"] is False
            assert isinstance(c["diff"], float) or c["diff"] is None
        # 双参调用（f/i 系约定）：空 tb_rows ⇒ 取不到实时试算表，与不传一样按推送键
        assert producer(_g1_ok_entries(), []) == checks


def test_subject_checks_for_dispatch():
    entries = {"G1-1-rows": _g1_rows(**{"cost-trading-debt": (100, 0)}), "G1-1-tb-amount": "100",
               "G1-3-rows": _rows_json({"debitAmount": 5.0, "creditAmount": 5.0}),
               "G5-4-rows": _rows_json({"debitAmount": 1.0, "creditAmount": 1.0})}
    assert [c["check_id"] for c in x.subject_checks_for("G1", entries)] == [
        "g1.tb_diff", "g1.voucher_balance"]
    assert x.subject_checks_for("G7", {}) == []  # 未登记科目
    assert all(c["check_id"] in x.EXTRA_CHECK_IDS for c in
               x.subject_checks_for("G6", {"G6-4-rows": _rows_json(
                   {"debitAmount": 5.0, "creditAmount": 4.0})}))


def test_check_bindings_match_constants():
    """四科 CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    all_ids = set(x.EXTRA_CHECK_IDS)
    for bindings in _ALL_BINDINGS:
        for meta_id, check_id in bindings.check_bindings.items():
            assert check_id in all_ids, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
            assert meta_id not in bindings.realtime, f"{meta_id} 既有勾稽又留 REALTIME"


def test_check_ids_cover_bindings():
    """七条勾稽都登记了（没有产出后忘了绑）；G2/G3/G7~G14 不登记。"""
    bound = set()
    for bindings in _ALL_BINDINGS:
        bound |= set(bindings.check_bindings.values())
    assert bound == set(x.EXTRA_CHECK_IDS)
    for module in ("g2_value_bindings", "g3_value_bindings", "g7_value_bindings",
                   "g13_value_bindings", "g14_value_bindings"):
        mod = __import__(f"app.services.formula_hub.{module}", fromlist=["CHECK_BINDINGS"])
        assert mod.CHECK_BINDINGS == {}, f"{module} 不该登记勾稽（CHECK_FACTS 裁决不建）"


def test_g1_tb_diff_prefers_page_key_then_live_tb():
    entries = _g1_ok_entries()
    entries["G1-1-tb"] = "135"
    entries["G1-1-tb-amount"] = "999"
    assert _hit(x.g1_subject_checks(entries, None), x.CHECK_G1_TB_DIFF)["ok"] is True
    entries.pop("G1-1-tb")
    entries.pop("G1-1-tb-amount")
    tb_rows = [{"key": "G1-note-1101", "ending": 135, "ending_resolved": True,
                "is_total": False, "is_memo": False}]
    assert _hit(x.g1_subject_checks(entries, tb_rows), x.CHECK_G1_TB_DIFF)["ok"] is True


def test_g4_g5_tb_checks_fallback_to_live_tb():
    g4 = _g4_ok_entries()
    g4.pop("G4-1-tb-amount")
    g4_tb = [{"key": "G4-note-1504", "ending": 1100, "ending_resolved": True,
              "is_total": False, "is_memo": False}]
    assert _hit(x.g4_subject_checks(g4, g4_tb), x.CHECK_G4_TB_DIFF)["ok"] is True

    g5 = _g5_ok_entries()
    g5.pop("G5-1-tb-amount")
    g5_tb = [{"key": "G5-note-1531", "ending": 915, "ending_resolved": True,
              "is_total": False, "is_memo": False}]
    assert _hit(x.g5_subject_checks(g5, g5_tb), x.CHECK_G5_TB_CHECK)["ok"] is True


def _live(code_key: str, ending: float) -> list[dict]:
    return [{"key": code_key, "ending": ending, "ending_resolved": True, "is_total": False, "is_memo": False}]


def test_g_tb_side_live_tb_wins_over_stale_snapshot():
    """实时 TB 与推送快照 / 页面键不一致 ⇒ 按实时 TB 判，说明里写出两个数（R2）。"""
    g1 = _g1_ok_entries()
    g1["G1-1-tb"] = "135"           # 页面键与审定合计一致
    g1["G1-1-tb-amount"] = "135"
    hit = _hit(x.g1_subject_checks(g1, _live("G1-note-1101", 200)), x.CHECK_G1_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == -65.0
    assert "TB 1101" in hit["message"]
    assert "页面保存的试算表数（G1-1-tb）135.00 与当前试算表 200.00 不一致" in hit["message"]
    assert "推送写入的试算表数（G1-1-tb-amount）135.00" in hit["message"]

    g4 = _g4_ok_entries()
    g4["G4-1-tb-amount"] = "0"       # 快照过期：审定合计 1100 与它不等
    hit = _hit(x.g4_subject_checks(g4, _live("G4-note-1504", 1100)), x.CHECK_G4_TB_DIFF)
    assert hit["ok"] is True and "请统一刷新" in hit["message"]

    g5 = _g5_ok_entries()
    g5["G5-1-tb-amount"] = "915"
    hit = _hit(x.g5_subject_checks(g5, _live("G5-note-1531", 915.004)), x.CHECK_G5_TB_CHECK)
    assert hit["ok"] is True and "不一致" not in hit["message"]   # ≤0.005 不提示


def test_g_tb_side_without_live_keeps_snapshot_order():
    """推送时 / 试算表缺该科目（tb_rows 里没有 1504 行）⇒ 原顺序取页面键 → 推送键，不提示差异。"""
    g1 = _g1_ok_entries()
    g1["G1-1-tb"] = "135"
    g1["G1-1-tb-amount"] = "999"
    hit = _hit(x.g1_subject_checks(g1, None), x.CHECK_G1_TB_DIFF)
    assert hit["ok"] is True and "（G1-1-tb）" in hit["message"] and "不一致" not in hit["message"]

    g4 = _g4_ok_entries()
    hit = _hit(x.g4_subject_checks(g4, _live("G4-note-1501", 5)), x.CHECK_G4_TB_DIFF)
    assert "（G4-1-tb-amount）" in hit["message"]
    unresolved = [{"key": "G4-note-1504", "ending": 0, "ending_resolved": False,
                   "is_total": False, "is_memo": False}]
    hit = _hit(x.g4_subject_checks(g4, unresolved), x.CHECK_G4_TB_DIFF)
    assert "（G4-1-tb-amount）" in hit["message"]
