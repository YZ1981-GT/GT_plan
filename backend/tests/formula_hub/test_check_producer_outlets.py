"""勾稽产出出口守卫：登记了 check_producer 的科目，推送 binding 必须有 ``entry_checks``。

背景（2026-12-22 浏览器实测陕西华氏 E1 公式中心查出）：引擎 ``results.record_entry_checks`` 用
``getattr(binding, "entry_checks", lambda _o: [])`` 取勾稽 —— binding 缺这个方法时**静默**返回空，
``formula_push_run.detail.checks`` 就永远没有该科目的勾稽，公式中心勾稽条目在所有项目都显示「未刷新」。
一致性门禁走另一条路径（各循环 ``build_*_cycle_check`` 直接调 producer），不受影响，所以门禁实测发现不了。

同型问题第三次出现：H 系 balance_adj 族（h-cycle spec 补）、K1Binding（jk-cycle spec 补）、E1Binding（本次补）。
前两次都只修了当事科目、没有全量守卫，所以第三次照样漏 —— 本文件补上全量判据。
"""
from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from app.services.formula_hub import e1_extra_checks as e1x
from app.services.formula_hub import formula_subjects as fs
from app.services.formula_push.bindings import get_binding, supported_wp_codes
from app.services.formula_push.bindings.e1 import E1Binding
from app.services.formula_push.results import RunResult, record_entry_checks

#: 登记了勾稽产出的科目（现扫，不写死）
CODES_WITH_PRODUCER = sorted(code for code, spec in fs.SUBJECTS.items() if spec.check_producer)


def test_there_are_subjects_with_producers():
    """分母非空，否则下面的参数化用例一条都不跑也是绿的。"""
    assert len(CODES_WITH_PRODUCER) >= 30


@pytest.mark.parametrize("code", CODES_WITH_PRODUCER)
def test_every_producer_subject_has_a_push_binding_outlet(code):
    """登记了 check_producer ⇒ 推送登记了 binding 且 binding 有可调用的 ``entry_checks``。"""
    assert code in supported_wp_codes(), f"{code} 登记了勾稽产出，但推送没有登记 binding ⇒ 勾稽进不了运行记录"
    binding = get_binding(code)
    assert callable(getattr(binding, "entry_checks", None)), (
        f"{code} 的推送 binding {type(binding).__name__} 没有 entry_checks ⇒ "
        f"formula_push_run.detail.checks 永远没有 {code} 的勾稽，公式中心恒显示「未刷新」")


# ── E1Binding.entry_checks 本身 ────────────────────────────────────────────


def _e1_entries(cash_end: float = 100.0, bank_end: float = 200.0, tb: float | None = 300.0) -> dict[str, str]:
    """扁平叠加层 ``{条目: remark}``（与引擎传给 entry_checks 的形状一致）。"""
    out = {
        "E1-cash-detail-opening-unaudited": "0",
        "E1-cash-detail-total-unaudited": str(cash_end),
        "E1-bank-detail-principal-opening-unaudited": "0",
        "E1-bank-detail-principal-total-unaudited": str(bank_end),
    }
    if tb is not None:
        out[e1x.TB_ENDING_ITEM] = str(tb)
    return out


def test_e1_entry_checks_passes_producer_output_through_with_wp_code():
    entries = _e1_entries()
    got = E1Binding().entry_checks(entries)
    assert got == [{**c, "wp_code": "E1"} for c in e1x.subject_check_outcomes(entries, None)]
    hit = next(c for c in got if c["check_id"] == e1x.CHECK_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["wp_code"] == "E1" and hit["warn"] is False


def test_e1_entry_checks_reports_mismatch():
    hit = next(c for c in E1Binding().entry_checks(_e1_entries(tb=250.0)) if c["check_id"] == e1x.CHECK_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 50.0


def test_e1_entry_checks_lands_in_push_run_detail():
    """经引擎同一个入口进运行记录（公式中心读的就是这里）。"""
    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    record_entry_checks(result, E1Binding(), _e1_entries(), "E1")
    ids = {c["check_id"] for c in result.detail()["checks"]}
    assert e1x.CHECK_TB_DIFF in ids


def test_e1_rich_outlet_is_independent_from_gate_producer_registration(monkeypatch):
    """门禁登记只控制旧布尔 producer；运行记录 rich 出口不能随它静默消失。"""
    monkeypatch.setitem(fs.SUBJECTS, "E1", replace(fs.SUBJECTS["E1"], check_producer=None))
    got = E1Binding().entry_checks(_e1_entries())
    assert {c["check_id"] for c in got} == set(e1x.EXTRA_CHECK_IDS)


def test_e1_entry_checks_no_data_records_not_executed_reason():
    got = E1Binding().entry_checks({e1x.TB_ENDING_ITEM: "300"})
    hit = next(c for c in got if c["check_id"] == e1x.CHECK_TB_DIFF)
    assert hit["status"] == "not_executed" and hit["reason_code"] == "missing_adjudication_rows"
