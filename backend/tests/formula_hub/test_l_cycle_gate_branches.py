# -*- coding: utf-8 -*-
"""L 循环八科目统一勾稽接入门禁（spec l-cycle-formula-second-tier-closure 波次 4 / tasks 4.2~4.5）。

照 ``test_jk_cycle_gate_branches.py`` 结构，按 L 特性调整：
- ``_to_items`` 映射：``L_CYCLE_BLOCKING_CHECK_IDS`` 初版空集（L 系无 tb_diff，WAVE3 §0）⇒
  全部不通过 ⇒ warning；🔴 钉「空集是有意初版」：blocking 恒 0 须在 tasks 4.6 真库演练校准后
  补成员，届时本文件的白名单守卫同步改（不让空集静默成「永红门禁」——D1 教训的显式登记版）；
- ``_load_entries`` 四态用替身 db（无底稿 / 已裁剪 / 无响应 / 正常组装）；
- ``_impl.check_l_cycle_hub_checks`` 出口：not_applicable（结构性）/ not_executed（未编制、
  空产出）/ 正常产出聚合 / 方法级异常（``l_cycle_hub_checks.exception``）用生产入口；
- 🔴 三元断言守卫（tasks 4.5 升级项，D1「加检查忘加分支」教训）：``_branches`` 的
  ``l_cycle_hub_checks.*`` 分支 ID 集合 == ``SUBJECT_NAMES`` 键集逐科生成值 + 方法级异常分支；
- 仪表盘归集：八科「L{c} …勾稽:…」按编码前缀归 L 循环（不改生产代码，只钉住）；
- 热力图：``_CYCLE_CHECK_MAP["L"]`` 含新方法且保留旧三角勾稽（in 断言防并发会话互踩）。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._l_checks import (
    L_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_l_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_non_whitelist_fail_is_warning(self):
        """白名单外（全部）不通过 ⇒ warning；初版白名单空集是有意状态（见模块 docstring）"""
        items = _to_items([{"check_id": "l1.adjudication_vs_detail", "ok": False, "diff": 5.0,
                            "message": "L1 审定期末未审合计 100.00 − 明细 105.00", "warn": False}], "L1")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"
        assert "5.00" in items[0].reason

    def test_blocking_whitelist_is_empty_by_design(self):
        """🔴 初版空集显式登记：L 系无 tb_diff ⇒ 无金额型白名单成员；4.6 真库演练校准后必须回填。
        本断言就是「白名单被有意置空」的钉子——若将来有人误删回填的成员，改这里前先看 tasks 4.6。"""
        assert L_CYCLE_BLOCKING_CHECK_IDS == frozenset()

    def test_ok_is_passed_warning_severity(self):
        items = _to_items([{"check_id": "l8.balance_check", "ok": True, "diff": 0.0,
                            "message": "借贷平衡", "warn": False}], "L8")
        assert items[0].status == "passed"
        assert items[0].severity == "warning"
        assert items[0].check_name == f"{SUBJECT_NAMES['L8']}:l8.balance_check"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "l4.book_recon", "ok": False, "diff": None, "message": "m"}], "L4")
        assert "差异" not in items[0].reason


# ---------------------------------------------------------------------------
# 替身 db（照 JK/H 版 _FakeResult / _FakeDb）
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows if rows is not None else []

    def scalar_one_or_none(self):
        return self._scalar

    def all(self):
        return self._rows


class _FakeDb:
    def __init__(self, results):
        self._results = list(results)
        self.calls = 0

    async def execute(self, *args, **kwargs):
        r = self._results[self.calls] if self.calls < len(self._results) else _FakeResult()
        self.calls += 1
        return r


class TestLoadEntries:
    @pytest.mark.asyncio
    async def test_no_wp_index(self):
        from app.services.consistency_gate._l_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "L3")
        assert entries is None and reason == "本项目没有 L3 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._l_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "L1")
        assert entries is None and reason == "L1 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._l_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "L5")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._l_checks import _load_entries
        rows = [SimpleNamespace(item_id="L1-1-tb-amount", remark="100.0"),
                SimpleNamespace(item_id="L1-x", remark=None),
                SimpleNamespace(item_id="L1-2-rows", remark="[]")]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "L1")
        assert reason == ""
        assert entries == {"L1-1-tb-amount": "100.0", "L1-2-rows": "[]"}


# ---------------------------------------------------------------------------
# _impl.check_l_cycle_hub_checks 出口（生产入口 + @_guarded 保存点）
# ---------------------------------------------------------------------------


class _SavepointDb:
    @asynccontextmanager
    async def _nested(self):
        yield None

    def begin_nested(self):
        return self._nested()


def _stub_loader(monkeypatch, entries_map):
    """替 ``_load_entries``（被测生产函数的下一层）：按科目码给 entries/reason。
    未列入的科目给「没有底稿」；测试只关注点名的科目。"""
    from app.services.consistency_gate import _l_checks as mod

    async def _loader(db, pid, code):
        return entries_map.get(code, (None, f"本项目没有 {code} 底稿"))

    monkeypatch.setattr(mod, "_load_entries", _loader)


class TestImplBranches:
    @pytest.mark.asyncio
    async def test_not_applicable_when_absent(self, monkeypatch):
        """「本项目没有 L 底稿」= 结构性不可用 ⇒ not_applicable + 该科目 .nodata 分支
        （L2 给了数据走 build；查 L1——stub 未列 ⇒ 默认「没有底稿」）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES
        _stub_loader(monkeypatch, {"L2": ({"L2-1-tb-amount": "1"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_l_cycle_hub_checks("pid", 2025)
        l1_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["L1"]))
        assert l1_item.status == "not_applicable"
        assert l1_item.branch_id == "l_cycle_hub_checks.l1.nodata"
        assert BRANCHES[l1_item.branch_id].kind == "missing"
        assert l1_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"L1": (None, "L1 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_l_cycle_hub_checks("pid", 2025)
        l1_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["L1"]))
        assert l1_item.status == "not_executed"
        assert l1_item.branch_id == "l_cycle_hub_checks.l1.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _l_checks as mod
        _stub_loader(monkeypatch, {"L8": ({"L8-1-total-audited": "1"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "L8"
            return []

        monkeypatch.setattr(mod, "build_l_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_l_cycle_hub_checks("pid", 2025)
        l8_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["L8"]))
        assert l8_item.status == "not_executed"
        assert l8_item.branch_id == "l_cycle_hub_checks.l8.nodata"
        assert "宁缺勿造" in l8_item.reason

    @pytest.mark.asyncio
    async def test_all_eight_subjects_covered(self, monkeypatch):
        """八科全覆盖：全缺数据时八科各一条出口，branch_id 逐科对齐（防串科复制粘贴手误）"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_l_cycle_hub_checks("pid", 2025)
        assert len(items) == 8
        by_branch = {it.branch_id: it for it in items}
        for c in range(1, 9):
            bid = f"l_cycle_hub_checks.l{c}.nodata"
            assert bid in by_branch, bid
            assert by_branch[bid].status == "not_applicable"
            assert by_branch[bid].check_name == SUBJECT_NAMES[f"L{c}"]

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + l_cycle_hub_checks.exception"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        class _BoomDb:
            @asynccontextmanager
            async def _nested(self):
                raise RuntimeError("injected savepoint failure")
                yield  # pragma: no cover

            def begin_nested(self):
                return self._nested()

        gate = _impl.ConsistencyGate(_BoomDb())
        items = await gate.check_l_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "l_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 三元断言守卫（tasks 4.5 升级项）：branches 分支 ID ↔ SUBJECT_NAMES ↔ l_extra_checks
# ---------------------------------------------------------------------------


class TestTernaryBranchSubjectAlignment:
    def test_branch_ids_eq_subject_names(self):
        """_branches 的 l_cycle_hub_checks.*.nodata 集合 == SUBJECT_NAMES 逐科生成值（+ 方法级异常）——
        「加了检查忘加分支」或「加了分支忘加出口」都会在此打红（D1 教训）"""
        from app.services.consistency_gate._branches import BRANCHES

        branch_nodata = {
            k for k in BRANCHES
            if k.startswith("l_cycle_hub_checks.") and k.endswith(".nodata")
        }
        expected = {f"l_cycle_hub_checks.{code.lower()}.nodata" for code in SUBJECT_NAMES}
        assert branch_nodata == expected, (
            f"分支-科目不对齐：多 {sorted(branch_nodata - expected)} / 少 {sorted(expected - branch_nodata)}")
        assert "l_cycle_hub_checks.exception" in BRANCHES

    def test_run_all_checks_wires_l(self):
        """run_all_checks 源码含 check_l_cycle_hub_checks 调用点（编排不漏挂）"""
        import inspect

        from app.services.consistency_gate import _impl
        src = inspect.getsource(_impl.ConsistencyGate.run_all_checks)
        assert "check_l_cycle_hub_checks" in src

    def test_subject_names_match_check_producer_codes(self):
        """SUBJECT_NAMES 键集 == formula_subjects 里登记 l_extra_checks producer 的 L 科目集——
        门禁扫描范围与勾稽产出登记范围双向一致"""
        from app.services.formula_hub.formula_subjects import SUBJECTS

        wired = {c for c, spec in SUBJECTS.items()
                 if spec.check_producer and "l_extra_checks" in spec.check_producer}
        assert wired == set(SUBJECT_NAMES), (
            f"check_producer 登记科 {sorted(wired)} != 门禁扫描科 {sorted(SUBJECT_NAMES)}")


# ---------------------------------------------------------------------------
# 仪表盘归集（不改生产代码，只加单测钉住「L{c} …勾稽」归 L 循环）+ 热力图
# ---------------------------------------------------------------------------


class TestDashboardCycleInference:
    def test_l_subject_names_infer_l_cycle(self):
        """「L1 短期借款勾稽:…」→ "L"（八科全部；CYCLES 已含 "L"，tasks 4.5 不改生产代码）"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        for code, name in SUBJECT_NAMES.items():
            assert svc._infer_cycle_from_check(f"{name}:{code.lower()}.x") == "L", name

    def test_heatmap_l_has_both_methods(self):
        """热力图 L 循环：新旧并存（旧三角勾稽不退役）——用 in 断言防并发会话互踩"""
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert "check_l_cycle_triangle_reconciliation" in _CYCLE_CHECK_MAP["L"]
        assert "check_l_cycle_hub_checks" in _CYCLE_CHECK_MAP["L"]