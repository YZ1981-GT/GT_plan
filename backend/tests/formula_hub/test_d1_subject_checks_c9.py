"""D1 C 类勾稽（spec formula-center-generalization-and-coverage 任务 9.1 / design C9）。

每个勾稽一组「一致 / 不一致 / 一侧缺数」：一致 ⇒ ``ok`` 真；不一致 ⇒ ``ok`` 假且 ``diff`` = 元数据公式左侧 − 右侧（R9.2）；
一侧缺数 ⇒ 不产出。新增勾稽一律 ``warn=False``，告警文字不变（R9.3）。``tb_rows`` 用推送同一取法
``note_direct.code_note_rows`` 构造，并核对 D1 binding 取的科目含 1121 与 1231-01。
"""
from __future__ import annotations

import json

import pytest

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_push.bindings import tier_a
from app.services.formula_push.bindings.note_direct import code_note_rows

NEW_IDS = {dx.CHECK_GROSS_VS_D1_2, dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR, dx.CHECK_NOTE_TYPE, dx.CHECK_ECL,
           dx.CHECK_SAMPLING, dx.CHECK_REVERSAL, dx.CHECK_WRITEOFF_PROVISION}

#: D1-2 银行承兑：期末未审 = 1000 + 500 − 200 = 1300
CAT = [{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 1000, "currentIncrease": 500,
        "currentDecrease": 200}]
#: D1-4 一行银行承兑：期初 50，期末未审 = 50 + 60 − 5 − 10 = 95；计提 60、转回 + 收回 15
BD = [{"rowId": "bd-1", "label": "银行承兑", "noteType": "银行承兑汇票", "priorUnadjusted": 50,
       "currentProvision": 60, "currentRecovery": 5, "currentReversal": 10}]


def _entries(**tables) -> dict[str, str]:
    keys = {"cat": "D1-cat-rows", "bd": dx.BD_INDIVIDUAL_KEY, "ecl": dx.ECL_INDIVIDUAL_KEY,
            "sampling": dx.SAMPLING_KEY, "reversal": dx.REVERSAL_KEY, "writeoff": dx.WRITEOFF_KEY}
    out = {keys[k]: json.dumps(v, ensure_ascii=False) for k, v in tables.items() if k in keys}
    out.update({k: v for k, v in tables.items() if k not in keys})
    return out


def _by_id(entries, tb_rows=None) -> dict[str, dict]:
    return {c["check_id"]: c for c in dx.subject_checks(entries, tb_rows)}


def _tb(end_1121: float, open_1121: float | None, end_bd: float, open_bd: float) -> list[dict]:
    bucket_1121 = {"期末余额": end_1121} | ({} if open_1121 is None else {"年初余额": open_1121})
    rows = code_note_rows("D1", "应收票据", ("1121", "1231-01"),
                          {"1121": bucket_1121, "1231-01": {"期末余额": end_bd, "年初余额": open_bd}}, None)
    if open_1121 is None:  # 模拟期初未取到
        rows[0]["opening_resolved"] = False
    return rows


def test_d1_binding_tb_rows_carry_1121_and_contra():
    """``entry_checks`` 的 ``tb_rows`` 取自 ``binding.account_prefixes``：D1 必须含 1121 与 1231-01 备抵。"""
    b = tier_a.binding_for("D1")
    assert {"1121", "1231-01"} <= set(b.account_prefixes)
    keys = [r["key"] for r in _tb(1, 1, 0, 0)]
    assert {"D1-note-1121", "D1-note-1231-01"} <= set(keys)


def test_all_new_checks_quiet_and_warnings_unchanged():
    letter = {"rowId": "bd-2", "label": "其他", "noteType": "信用证", "priorUnadjusted": 7, "currentProvision": 3}
    entries = _entries(cat=CAT, bd=BD + [letter], ecl=[{"balance": 1000, "lossRate": 0.5}],
                       sampling=[{"amount": 100, "existenceCheck": "未核实"}],
                       reversal=[{"reversalAmount": 99}], writeoff=[{"writeoffAmount": 999}],
                       **{"D1-adj-gross-commercial-current-unadj": "100"})
    checks = dx.subject_checks(entries, _tb(9999, 9999, 0, 0))
    new = [c for c in checks if c["check_id"] in NEW_IDS]
    assert {c["check_id"] for c in new} == NEW_IDS and all(not c["ok"] for c in new)
    assert all(c["warn"] is False for c in new)
    responses = {k: {"remark": v, "conclusion": None} for k, v in entries.items()}
    old = dx.disclosure_checks(responses)
    assert checks[:len(old)] == old  # 现有勾稽在前、原样
    assert dx.warnings_of(checks) == dx.disclosure_warnings(responses)  # 新勾稽不进告警


# ── d1.gross_vs_d1_2：审定表原值小计期末未审 − D1-2 合计期末未审 ─────────────────────────


def test_gross_vs_d1_2():
    ok = _by_id(_entries(cat=CAT))[dx.CHECK_GROSS_VS_D1_2]
    assert ok["ok"] and ok["diff"] == 0
    # 审定表商业承兑行人工录了期末未审 100，D1-2 没有商业承兑 ⇒ 审定表多 100
    bad = _by_id(_entries(cat=CAT, **{"D1-adj-gross-commercial-current-unadj": "100"}))[dx.CHECK_GROSS_VS_D1_2]
    assert not bad["ok"] and bad["diff"] == 100.0
    assert dx.CHECK_GROSS_VS_D1_2 not in _by_id(_entries(**{"D1-adj-gross-bank-current-unadj": "100"}))


# ── d1.tb_check_current / prior：净值小计审定 − （1121 − 1231-01） ──────────────────────


def test_tb_checks():
    entries = _entries(cat=CAT, bd=BD)  # 净值：期末 1300 − 95 = 1205，期初 1000 − 50 = 950
    ok = _by_id(entries, _tb(1300, 1000, 95, 50))
    assert ok[dx.CHECK_TB_CURRENT]["ok"] and ok[dx.CHECK_TB_PRIOR]["ok"]
    bad = _by_id(entries, _tb(1500, 900, 95, 60))
    assert bad[dx.CHECK_TB_CURRENT] | {"message": ""} == {
        "check_id": dx.CHECK_TB_CURRENT, "ok": False, "diff": -200.0, "message": "", "warn": False}
    assert not bad[dx.CHECK_TB_PRIOR]["ok"] and bad[dx.CHECK_TB_PRIOR]["diff"] == 110.0  # 950 − (900 − 60)
    # 一侧缺数：试算表不可用 / 期初 1121 未取到 / 审定表还没有数
    assert not NEW_IDS & {dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR} & set(_by_id(entries, None))
    partial = _by_id(entries, _tb(1300, None, 95, 50))
    assert dx.CHECK_TB_CURRENT in partial and dx.CHECK_TB_PRIOR not in partial
    assert not {dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR} & set(_by_id({}, _tb(1300, 1000, 95, 50)))


# ── d1.note_type_vs_subtotal：按票据种类合计 − 本表小计（未审，先期末后期初，容差 0.01） ──────


def test_note_type_vs_subtotal():
    ok = _by_id(_entries(cat=CAT, bd=BD))[dx.CHECK_NOTE_TYPE]
    assert ok["ok"] and ok["diff"] == 0
    letter = {"rowId": "bd-2", "label": "其他", "noteType": "信用证", "priorUnadjusted": 7, "currentProvision": 3}
    bad = _by_id(_entries(cat=CAT, bd=BD + [letter]))[dx.CHECK_NOTE_TYPE]
    assert not bad["ok"] and bad["diff"] == -10.0  # 期末未审：95 − 105（信用证行找不到种类，不进小计）
    only_prior = dict(letter, currentProvision=-7)  # 期末 0、期初 7 ⇒ 期末一致、报期初
    assert _by_id(_entries(cat=CAT, bd=BD + [only_prior]))[dx.CHECK_NOTE_TYPE]["diff"] == -7.0
    assert dx.CHECK_NOTE_TYPE not in _by_id(_entries(cat=CAT))


# ── d1.ecl_vs_d1_4：ECL 应计提合计 − D1-4 小计期末审定（容差 1） ─────────────────────────


def test_ecl_vs_d1_4():
    def check(*ecl, bd=BD):
        return _by_id(_entries(bd=bd, ecl=list(ecl))).get(dx.CHECK_ECL)

    assert check({"balance": 1000, "lossRate": 0.095})["ok"]  # 95 − 95
    near = check({"balance": 1000, "lossRate": 0.0955})  # 95.5 − 95：在 1 元容差内
    assert near["ok"] and near["diff"] == 0.5
    bad = check({"balance": 1000, "lossRate": 0.1}, {"balance": 200, "lossRate": 0.5})
    assert not bad["ok"] and bad["diff"] == 105.0  # 200 − 95
    assert check() is None and check({"balance": 1000, "lossRate": 0.1}, bd=[]) is None


# ── d1.sampling_exceeds_tolerance：任一例外占比 > 可容忍误差率（判定型） ───────────────────


def test_sampling_exceeds_tolerance():
    clean = {"amount": 1000, "existenceCheck": "已核实", "accuracyCheck": "金额一致", "appropriatenessCheck": "恰当"}
    exc = {"amount": 100, "existenceCheck": "未核实"}
    ok = _by_id(_entries(sampling=[clean]))[dx.CHECK_SAMPLING]
    assert ok["ok"] and ok["diff"] is None
    bad = _by_id(_entries(sampling=[clean, exc]))[dx.CHECK_SAMPLING]  # 100 / 1100 = 9.09% > 5%
    assert not bad["ok"] and bad["diff"] is None and "存在性" in bad["message"]
    assert _by_id(_entries(sampling=[clean, exc], **{dx.TOLERABLE_RATE_KEY: "0.1"}))[dx.CHECK_SAMPLING]["ok"]
    assert dx.CHECK_SAMPLING not in _by_id(_entries(sampling=[{"amount": 100, "existenceCheck": "不适用"}]))
    assert dx.CHECK_SAMPLING not in _by_id({})


# ── d1.reversal_vs_d1_4：本表转回合计 − D1-4 本期转回与收回合计 ──────────────────────────


def test_reversal_vs_d1_4():
    ok = _by_id(_entries(bd=BD, reversal=[{"reversalAmount": 15}]))[dx.CHECK_REVERSAL]
    assert ok["ok"] and ok["diff"] == 0
    bad = _by_id(_entries(bd=BD, reversal=[{"reversalAmount": 12}, {"reversalAmount": 8}]))[dx.CHECK_REVERSAL]
    assert not bad["ok"] and bad["diff"] == 5.0
    assert dx.CHECK_REVERSAL not in _by_id(_entries(bd=BD))
    assert dx.CHECK_REVERSAL not in _by_id(_entries(reversal=[{"reversalAmount": 15}]))


# ── d1.writeoff_vs_provision：本表核销合计 > D1-4 本期计提合计（diff = 核销 − 计提） ─────────


def test_writeoff_vs_provision():
    def check(amount, bd=BD):
        return _by_id(_entries(bd=bd, writeoff=[{"writeoffAmount": amount}])).get(dx.CHECK_WRITEOFF_PROVISION)

    assert check(30)["ok"] and check(30)["diff"] == -30.0
    assert check(60)["ok"]  # 等于不算超（isWriteoffExceedsProvision 是严格大于）
    bad = check(80)
    assert not bad["ok"] and bad["diff"] == 20.0
    assert check(80, bd=[dict(BD[0], currentProvision=0)]) is None  # 计提 ≤ 0：前端「未判定」
    assert check(80, bd=[]) is None
    assert dx.CHECK_WRITEOFF_PROVISION not in _by_id(_entries(bd=BD))


@pytest.mark.parametrize("check_id", sorted(NEW_IDS))
def test_new_check_ids_are_bound(check_id):
    from app.services.formula_hub.d1_value_bindings import CHECK_BINDINGS

    assert check_id in CHECK_BINDINGS.values()
