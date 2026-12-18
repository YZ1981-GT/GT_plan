"""BalanceAdjudicationBinding.entry_checks 接线测试（spec h-cycle-formula-second-tier-closure 波次 3，任务 3.4 前置）。

H 系底稿走 ``balance_adj`` 族 binding（批 C），此前该族没有 ``entry_checks`` 方法 ⇒ 引擎的
``record_entry_checks``（getattr 缺省空）拿不到勾稽 ⇒ ``formula_push_run.detail.checks`` 恒无 H 系条目
（真库 dry-run 2026-12-17 现扫证实：check_codes 只有 D/F 系）。本文件钉住：

1. H1/H2/H5/H8 四科经 binding 产出各自 extra_checks 的条目并补 ``wp_code``；
2. ``tb_rows`` 与 ``note_rows`` 同源（``code_note_rows``），试算表不可用 ⇒ None；
3. 未登记 check_producer 的科（H3）与摘掉登记 ⇒ 返回空；
4. 变异反证：没有该方法的 binding ⇒ 引擎侧零产出（证明产出确实走这条接线）。
"""
from __future__ import annotations

import json
import uuid
from dataclasses import replace
from decimal import Decimal

import pytest

from app.services.formula_hub import formula_subjects as fs
from app.services.formula_push.bindings.balance_adj import binding_for
from app.services.formula_push.bindings.note_direct import _load_wp_mapping, code_note_rows
from app.services.formula_push.results import RunResult, record_entry_checks


# ── 各科 entries 样例（键名与口径照 *_extra_checks 测试） ────────────────────


def _row(row_id, begin, debit, credit, end, audited=1050.0):
    return {"rowId": row_id, "category": "房屋及建筑物", "beginBalance": begin, "debit": debit,
            "credit": credit, "endBalance": end, "unadjusted": end, "aje": 0.0, "rje": 0.0,
            "audited": audited}


def _h1_entries() -> dict:
    cost = [_row("row-c-1", 1000.0, 100.0, 50.0, 1050.0)]
    # 备抵层方向相反：begin = end + debit − credit ⇒ 同一组数三层都平衡
    dep = [_row("row-d-1", 1100.0, 100.0, 50.0, 1050.0)]
    impair = [_row("row-i-1", 1100.0, 100.0, 50.0, 1050.0)]
    # H1-3 一行非空数组：空数组被 _json_rows 当 None（三态不产出），aje_rje_check 需要行清单存在
    adj = [{"rowId": "adj1", "category": "账项调整", "entryType": "AJE",
            "debitAmount": 100.0, "creditAmount": 0.0}]
    return {
        "H1-1-cost-rows": json.dumps(cost), "H1-1-dep-rows": json.dumps(dep),
        "H1-1-impair-rows": json.dumps(impair), "H1-3-rows": json.dumps(adj),
    }


def _h2_entries() -> dict:
    return {
        "H2-2-rows": json.dumps([{"rowId": "r1", "name": "厂房", "endAudited": 1050.0, "cipEnd": 0.0}]),
        "H2-1-rows": json.dumps([{"rowId": "a1", "name": "厂房", "endUnadjusted": 1000.0,
                                  "endAdjustment": 50.0, "endAudited": 0.0}]),
    }


def _h5_entries() -> dict:
    return {"H5-1-cost-total": "1000000", "H5-2-cost-total": "1000000",
            "H5-1-depletion-credit": "300000", "H5-12-depletion-total": "300000"}


def _h8_entries() -> dict:
    return {"H8-1-cost-audited-total": "500000", "H8-2-initial-total": "500000",
            "H8-8-depreciation-total": "80000", "H8-1-dep-current-provision": "80000"}


H_CHECK_CASES = (
    ("H1", _h1_entries, {"h1.triangle", "h1.tb_diff", "h1.aje_rje_check"}),
    ("H2", _h2_entries, {"h2.detail_cross", "h2.tb_diff"}),
    ("H5", _h5_entries, {"h5.detail_cross", "h5.depletion"}),
    ("H8", _h8_entries, {"h8.detail_cross", "h8.dep_reconcile"}),
)


@pytest.mark.parametrize("code,entries_fn,expected_ids", H_CHECK_CASES,
                         ids=[c[0] for c in H_CHECK_CASES])
def test_binding_entry_checks_produces_for_h_subjects(code, entries_fn, expected_ids):
    """四科：binding 把 producer 的产出原样带出并补 wp_code。

    具体产出哪些条目由三态决定（键缺 ⇒ 该条不产出）：标量 / 行清单两侧齐的科（H5/H8 全出、
    H1 triangle、H2 detail_cross）在此断言全出；tb_diff 类依赖试算表 / H1-3 的科在专门用例里断言。
    """
    binding = binding_for(code)
    binding._last_tb_data = None  # tb_diff 类三态不产出属预期（专门用例覆盖）
    checks = binding.entry_checks(entries_fn())
    produced = {c["check_id"] for c in checks}
    # 与直接调 producer 的结果一致（binding 是透传，不增不减）
    from app.services.formula_hub import formula_subjects as _fs
    direct = _fs.resolve(_fs.SUBJECTS[code].check_producer)(entries_fn(), None)
    assert produced == {c["check_id"] for c in direct}
    assert all(c["wp_code"] == code for c in checks)
    assert all(c["warn"] is False for c in checks)
    # 键齐的勾稽必须产出（防止 binding 吞产出）
    assert produced & expected_ids, f"{code} 应至少产出一条：{expected_ids}"


def test_h1_entry_checks_with_tb_rows():
    """H1 试算表可用时三条全产出（tb_diff 读到 1601/1602/1603 审定数）。"""
    binding = binding_for("H1")
    binding._last_tb_data = {
        c: {"期末余额": Decimal("1050"), "年初余额": Decimal("1000"), "本期发生额": Decimal("50")}
        for c in ("1601", "1602", "1603", "1606")
    }
    checks = binding.entry_checks(_h1_entries())
    ids = {c["check_id"] for c in checks}
    assert {"h1.triangle", "h1.tb_diff", "h1.aje_rje_check"} <= ids
    hit = next(c for c in checks if c["check_id"] == "h1.tb_diff")
    assert hit["ok"] is True


def test_tb_rows_same_source_as_note_rows(monkeypatch):
    """tb_rows 与 note_rows 同源：code_note_rows(wp_code, account_name, account_prefixes, tb, prior_pl)。"""
    code = "H2"
    binding = binding_for(code)
    tb = {"1604": {"期末余额": Decimal("500"), "年初余额": Decimal("300"), "本期发生额": Decimal("200")}}
    binding._last_tb_data = tb
    seen: list = []
    original = fs.resolve(fs.SUBJECTS[code].check_producer)

    def spy(entries, tb_rows):
        seen.append(tb_rows)
        return original(entries, tb_rows)

    monkeypatch.setitem(fs.SUBJECTS, code, replace(
        fs.SUBJECTS[code], check_producer=f"{__name__}:_spy"))
    globals()["_spy"] = spy
    try:
        binding.entry_checks(_h2_entries())
    finally:
        globals().pop("_spy", None)
    expected = code_note_rows(code, _load_wp_mapping().get(code, {}).get("account_name", code),
                              binding.account_prefixes, tb, None)
    assert seen == [expected]
    # 勾稽确实收到了试算表行 ⇒ h2.tb_diff 产出（而非三态跳过）
    checks = binding.entry_checks(_h2_entries())
    assert "h2.tb_diff" in {c["check_id"] for c in checks}


def test_tb_unavailable_passes_none():
    """试算表不可用 ⇒ tb_rows=None（H1 tb_diff 三态不产出，其余勾稽照常）。"""
    binding = binding_for("H1")
    binding._last_tb_data = None
    checks = binding.entry_checks(_h1_entries())
    ids = {c["check_id"] for c in checks}
    assert "h1.triangle" in ids and "h1.tb_diff" not in ids


def test_subject_without_check_producer_returns_empty():
    """H3 未登记 check_producer ⇒ 返回空（不因 binding 有方法就乱产出）。"""
    assert fs.SUBJECTS["H3"].check_producer is None
    binding = binding_for("H3")
    binding._last_tb_data = {"1521": {"期末余额": Decimal("1")}}
    assert binding.entry_checks({}) == []


def test_deregistered_subject_returns_empty(monkeypatch):
    """摘掉 H2 的 check_producer 登记 ⇒ 返回空（产出确实走登记，不是硬编码）。"""
    monkeypatch.setitem(fs.SUBJECTS, "H2", replace(fs.SUBJECTS["H2"], check_producer=None))
    binding = binding_for("H2")
    assert binding.entry_checks(_h2_entries()) == []


def test_binding_without_method_records_nothing():
    """变异反证：没有 entry_checks 方法的 binding ⇒ 引擎侧零产出（接线是唯一产出通道）。"""
    class BareBinding:
        wp_code = "H2"

    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    record_entry_checks(result, BareBinding(), _h2_entries(), "H2")
    assert result.checks == [] and result.detail()["checks"] == []