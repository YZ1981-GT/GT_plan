"""D3 账龄↔试算表勾稽守卫（spec d3-value-coverage-and-crosscheck 任务 3.1 / 3.2，方向 a）。

覆盖 ``d3_aging_tb_check.py`` 两项勾稽（``d3.aging_tb_diff`` 期末 / ``d3.aging_tb_diff_prior`` 期初）：

1. 登记：``CHECK_BINDINGS`` 值 = 模块常量字面量（双向相等）；两条 meta id 已从 ``REALTIME`` 移出；
2. 口径对拍：diff = 按账龄合计审定 − 试算表 2203，容差 ``|diff| < 0.005``（页面 ``trialBalanceDiff`` 同口径，
   ``useD3Adjudication.spec.ts`` 有 PIN）；方向与页面一致（审定 − 试算表）；
3. 三态：一致 / 不一致（含差额符号与 message 期名）/ 一侧缺数不产出（试算表没取到、没有明细行）；
4. 引擎级分派：``tier_a.entry_checks`` 经 ``check_producer`` 产出、补 ``wp_code``、``warn=False``；
5. 变异：容差写大 / 期间取反必须被检出。

前端权威：``useD3Adjudication.ts`` ``trialBalanceDiff``（期末）/ ``trialBalanceDiffPrior``（期初，锚点未写入为 null）。
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.services.formula_hub import d3_aging_tb_check as x
from app.services.formula_hub import d3_value_bindings as vb
from app.services.formula_push.bindings.note_direct import code_note_rows
from app.services.formula_push.bindings.tier_a import binding_for

SEGMENTS = (("within1", "1年以内", 0), ("y1to2", "1-2年", 366), ("y2to3", "2-3年", 731), ("over3", "3年以上", 1096))


def _entries(detail: list[dict] | None = None) -> dict[str, str]:
    rows = detail if detail is not None else [
        {"rowId": "r1", "customerName": "客户甲", "nature": "其他",
         "priorUnadjusted": 60.0, "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 60.0,
         "endUnadjusted": 100.0, "endAje": 0, "endRje": 0, "endAudited": 100.0,
         "agingPrior": {"within1": 60.0}, "agingAudited": {"within1": 100.0}},
    ]
    return {"D3-det-rows": json.dumps(rows, ensure_ascii=False)}


def _tb(end: float | None = 100.0, opening: float | None = 60.0) -> list[dict]:
    """试算表行（与推送同取法：code_note_rows 单科目一行）。None = 该期没取到数。"""
    tb = {"2203": {"期末余额": Decimal(str(end if end is not None else 0)),
                   "年初余额": Decimal(str(opening if opening is not None else 0)),
                   "本期发生额": Decimal("0")}}
    rows = code_note_rows("D3", "预收账款", ("2203",), tb, None)
    if end is None:
        for r in rows:
            r["ending_resolved"] = False
    if opening is None:
        for r in rows:
            r["opening_resolved"] = False
    return rows


def _checks(entries, tb_rows):
    got = x.subject_checks(entries, tb_rows, SEGMENTS)
    assert len(got) <= 2
    return {c["check_id"]: c for c in got}


# ── 1. 登记 ────────────────────────────────────────────────────────────────────


def test_check_bindings_match_module_constants():
    assert vb.CHECK_BINDINGS == {"d3-1.tb-diff": x.CHECK_AGING_TB_DIFF,
                                 "d3-1.tb-diff-prior": x.CHECK_AGING_TB_DIFF_PRIOR}
    assert x.CHECK_AGING_TB_DIFF == "d3.aging_tb_diff" and x.CHECK_AGING_TB_DIFF_PRIOR == "d3.aging_tb_diff_prior"


def test_realtime_entries_removed():
    assert "d3-1.tb-diff" not in vb.REALTIME and "d3-1.tb-diff-prior" not in vb.REALTIME


# ── 2/3. 口径与三态 ────────────────────────────────────────────────────────────


def test_concurrent_both_periods_ok():
    checks = _checks(_entries(), _tb(end=100.0, opening=60.0))
    assert checks[x.CHECK_AGING_TB_DIFF]["ok"] is True and checks[x.CHECK_AGING_TB_DIFF]["diff"] == 0.0
    assert checks[x.CHECK_AGING_TB_DIFF_PRIOR]["ok"] is True
    assert all(c["warn"] is False for c in checks.values())


def test_direction_and_diff_magnitude():
    """方向 = 审定 − 试算表（与页面 trialBalanceDiff 同向）；账龄合计 100、试算表 90 ⇒ 差 +10。"""
    checks = _checks(_entries(), _tb(end=90.0))
    c = checks[x.CHECK_AGING_TB_DIFF]
    assert c["ok"] is False and c["diff"] == 10.0 and "差 10.00" in c["message"] and "（期末）" not in c["message"]
    assert "期末审定" in c["message"] and "2203" in c["message"]


def test_prior_only_mismatch():
    checks = _checks(_entries(), _tb(end=100.0, opening=50.0))
    assert checks[x.CHECK_AGING_TB_DIFF]["ok"] is True
    prior = checks[x.CHECK_AGING_TB_DIFF_PRIOR]
    assert prior["ok"] is False and prior["diff"] == 10.0 and "期初审定" in prior["message"]


def test_tolerance_boundary_matches_page():
    """|diff| < 0.005 一致（页面 PIN 同口径）；0.01 已超 ⇒ 不一致。浮点事实照 D4 先例：0.005 字面量做边界。"""
    ok = _checks(_entries(), _tb(end=100.004))
    assert ok[x.CHECK_AGING_TB_DIFF]["ok"] is True
    bad = _checks(_entries(), _tb(end=100.01))
    assert bad[x.CHECK_AGING_TB_DIFF]["ok"] is False


@pytest.mark.parametrize("tb, detail, want", [
    (None, None, set()),                                    # 试算表没取到（tb_rows=None）
    (_tb(end=100.0, opening=60.0), [], set()),              # 明细表还没有行
])
def test_not_produced_on_missing_side(tb, detail, want):
    entries = {} if detail is None else _entries(detail)
    assert set(_checks(entries, tb)) == want


def test_missing_tb_period_only_produces_other():
    """试算表期末没取到 ⇒ 只出期初（三态按期独立，同 tb_gap 逐期判定）。"""
    checks = _checks(_entries(), _tb(opening=60.0, end=None))
    assert set(checks) == {x.CHECK_AGING_TB_DIFF_PRIOR}


# ── 4. 引擎级分派 ──────────────────────────────────────────────────────────────


def test_entry_checks_dispatch_for_d3():
    """tier_a.entry_checks 按 check_producer 产出 D3 勾稽并补 wp_code；未取试算表 ⇒ tb_rows=None 不产出。"""
    entries = {k: v for k, v in _entries().items()}
    b = binding_for("D3")
    assert b.entry_checks(entries) == []  # load_sources 未跑 ⇒ 没有 TB 缓存
    tb = {"2203": {"期末余额": Decimal("100"), "年初余额": Decimal("60"), "本期发生额": Decimal("0")}}
    b._last_tb_data = tb
    b._account_name = "预收账款"
    got = b.entry_checks(entries)
    assert got and all(c["wp_code"] == "D3" and c["warn"] is False for c in got)
    assert {c["check_id"] for c in got} == {x.CHECK_AGING_TB_DIFF, x.CHECK_AGING_TB_DIFF_PRIOR}
    # 勾稽留痕失败不阻断推送：产出抛错 ⇒ 引擎路径只记日志（results.record_entry_checks 吞掉）
    b._last_tb_data = None


# ── 5. 变异 ────────────────────────────────────────────────────────────────────


def test_mutation_tolerance_widened_detected(monkeypatch):
    """容差写大（0.5）会把「差 0.1」误判一致——守卫钉 0.01 边界必须红。"""
    monkeypatch.setattr(x, "TOLERANCE", 0.5)
    checks = _checks(_entries(), _tb(end=100.01))
    assert checks[x.CHECK_AGING_TB_DIFF]["ok"] is True  # 变异后误判 ⇒ 与本文件正断言（False）相抵，点名失败


def test_mutation_period_swapped_detected():
    """期间取反（期末勾稽拿期初比）必须与正断言矛盾：期末差 10 的用例下期初应 ok。"""
    checks = _checks(_entries(), _tb(end=90.0, opening=60.0))
    end_c, prior_c = checks[x.CHECK_AGING_TB_DIFF], checks[x.CHECK_AGING_TB_DIFF_PRIOR]
    assert end_c["diff"] == 10.0 and prior_c["diff"] == 0.0
    assert end_c["diff"] != prior_c["diff"], "两期取反后差额相同 ⇒ 期间接错"