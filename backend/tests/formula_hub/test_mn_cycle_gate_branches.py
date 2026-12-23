# -*- coding: utf-8 -*-
"""M/N 循环勾稽接入门禁（spec m-n-cycle-formula-second-tier-closure R3 / tasks 4.5）。

照 ``test_jk_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：M 白名单（m6.adjudication_vs_detail）不通过 ⇒ blocking；N 空白名单 ⇒ 恒 warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_m/n_cycle_reconciliation`` 的出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与产出方常量逐字一致
- 真实数据通路：M6/N4 走 ``m/n_extra_checks`` 真函数（故障注在被测函数下一层：只替 _load_entries 与 db）
- 仪表盘归集单测：「M6 …勾稽」归 M、「N4 …勾稽」归 N
- 组合类方法存在性 + 分支注册（含 helper 借用——tmp_i_gate 体系级缺陷回归守卫）

observe/warning 语义：N 白名单 2026-12-19 真库演练定稿升 blocking（唯一勾稽 n4.detail_cross_validation；
不匹配样本拦截生效、匹配样本不拦截、真值现状三态不产出零误伤，证据 tmp_n_whitelist_drill/out4.txt）。
"""
from __future__ import annotations

import pytest

from app.services.consistency_gate._m_checks import (
    M_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES as M_NAMES,
    _to_items as m_to_items,
)
from app.services.consistency_gate._n_checks import (
    N_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES as N_NAMES,
    _to_items as n_to_items,
)


async def _async_none(*_a, **_k):
    return None


def _stub_loader(monkeypatch, entries_map, mod_name):
    """替 ``_load_entries``（被测生产函数的下一层）；同时替 build 的 TB 无关性。"""
    import importlib

    mod = importlib.import_module(mod_name)

    async def _loader(db, pid, code):
        return entries_map.get(code, (None, f"本项目没有 {code} 底稿"))

    monkeypatch.setattr(mod, "_load_entries", _loader)


class TestToItems:
    def test_m_whitelist_fail_is_blocking(self):
        """M 白名单条不通过 ⇒ blocking，差异金额进 reason"""
        items = m_to_items([{"check_id": "m6.adjudication_vs_detail", "ok": False, "diff": 3426094.76,
                             "message": "M6 审定表期末与明细表结转后期末不一致", "warn": False}], "M6")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "3,426,094.76" in items[0].reason

    @pytest.mark.parametrize("check_id", sorted(M_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_m_whitelist_id_blocks(self, check_id):
        items = m_to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}], "M6")
        assert items[0].severity == "blocking", check_id

    def test_m_whitelist_not_empty(self):
        """M 白名单不得为空（变异反证靶：空集 ⇒ blocking 恒 0 = 永红门禁等于没门禁）"""
        assert M_CYCLE_BLOCKING_CHECK_IDS == {"m6.adjudication_vs_detail"}

    def test_n_whitelist_promoted_after_drill(self):
        """N 白名单 2026-12-19 真库演练定稿升为 {n4.detail_cross_validation}（不得回空集：
        空集 ⇒ blocking 恒 0 = 永红门禁等于没门禁；演练证据 tmp_n_whitelist_drill/out4.txt）"""
        assert N_CYCLE_BLOCKING_CHECK_IDS == {"n4.detail_cross_validation"}

    def test_n_whitelist_fail_is_blocking(self):
        """N 白名单条不通过 ⇒ blocking（演练双向判据：不匹配样本拦截生效）"""
        items = n_to_items([{"check_id": "n4.detail_cross_validation", "ok": False, "diff": 500.0,
                             "message": "N4-1 审定合计与 N4-2 明细合计差 500.00，须查明", "warn": False}], "N4")
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "500.00" in items[0].reason

    def test_n_non_whitelist_fail_is_warning(self):
        """N 白名单外条目不通过 ⇒ warning（观察级，防误升）"""
        items = n_to_items([{"check_id": "n4.some_other_check", "ok": False, "diff": 5.0,
                             "message": "行内交叉不一致", "warn": False}], "N4")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_pass_is_passed(self):
        for to_items, code in ((m_to_items, "M6"), (n_to_items, "N4")):
            items = to_items([{"check_id": "x", "ok": True, "diff": 0.0, "message": "一致"}], code)
            assert items[0].status == "passed"

    def test_check_name_format(self):
        items = m_to_items([{"check_id": "m6.adjudication_vs_detail", "ok": True, "diff": 0.0, "message": "一致"}], "M6")
        assert items[0].check_name == f"{M_NAMES['M6']}:m6.adjudication_vs_detail"
        items = n_to_items([{"check_id": "n4.detail_cross_validation", "ok": True, "diff": 0.0, "message": "一致"}], "N4")
        assert items[0].check_name == f"{N_NAMES['N4']}:n4.detail_cross_validation"

    def test_diff_none_no_amount_suffix(self):
        items = m_to_items([{"check_id": "m6.adjudication_vs_detail", "ok": False, "diff": None, "message": "m"}], "M6")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


class TestImplBranches:
    @pytest.mark.asyncio
    async def test_not_applicable_when_absent(self, monkeypatch):
        """「本项目没有 X 底稿」= 结构性不可用 ⇒ not_applicable + 该科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        # 不列入 stub map ⇒ fallback (None, "本项目没有 M6 底稿") = 结构性不可用
        _stub_loader(monkeypatch, {"N4": ({"x": "1"}, "")},
                     "app.services.consistency_gate._m_checks")
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_m_cycle_reconciliation("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "not_applicable"
        assert items[0].branch_id == "m_cycle_reconciliation.m6.nodata"
        assert BRANCHES[items[0].branch_id].kind == "missing"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"N4": (None, "N4 底稿还没有任何核对表响应（未编制）")},
                     "app.services.consistency_gate._n_checks")
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_n_cycle_reconciliation("pid", 2025)
        assert items[0].status == "not_executed"
        assert items[0].branch_id == "n_cycle_reconciliation.n4.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """entries 有但勾稽零产出（缺侧宁缺勿造）⇒ not_executed"""
        from app.services.consistency_gate import _impl

        _stub_loader(monkeypatch, {"M6": ({"M6-9-unrelated": "1"}, "")},
                     "app.services.consistency_gate._m_checks")
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_m_cycle_reconciliation("pid", 2025)
        assert items[0].status == "not_executed"
        assert "无可比项" in items[0].reason

    @pytest.mark.asyncio
    async def test_real_producer_via_load_entries(self, monkeypatch):
        """真实数据通路：M6 真函数 + 合成两键（期末审定数 vs 明细页保存的结转后期末）⇒ 产出 diff 精确"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"M6": ({"M6-1-total-audited": "100.00",
                                           "M6-M6-2-retained-end": "95.00"}, "")},
                     "app.services.consistency_gate._m_checks")
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_m_cycle_reconciliation("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "failed" and items[0].severity == "blocking"
        assert "5.00" in items[0].reason

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self, monkeypatch):
        """方法级异常 ⇒ @_guarded 回滚保存点 + exception 条目（branch 注册核对）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        class _BoomDb:
            def begin_nested(self):
                raise RuntimeError("boom")

        gate = _impl.ConsistencyGate(_BoomDb())
        items = await gate.check_n_cycle_reconciliation("pid", 2025)
        assert items[0].branch_id == "n_cycle_reconciliation.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


class _SavepointDb:
    """最小替身：begin_nested 上下文管理器（方法体正常路径不进库）。"""

    def begin_nested(self):
        import contextlib
        return contextlib.nullcontext()


class TestWiring:
    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for m in ("check_m_cycle_reconciliation", "check_n_cycle_reconciliation"):
            assert callable(getattr(ProductionGate, m, None)), m
            assert callable(getattr(ComboGate, m, None)), m

    def test_combo_borrows_helpers(self):
        """🔴 helper 借用守卫（tmp_i_gate 体系级缺陷回归）：组合类必须有 _subject_items 与后缀常量"""
        from app.services.consistency_gate import ConsistencyGate as ComboGate
        for helper in ("_m_cycle_subject_items", "_M_CYCLE_STRUCTURAL_SUFFIXES",
                       "_n_cycle_subject_items", "_N_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, helper), f"组合类缺 {helper}"

    def test_branches_registered(self):
        from app.services.consistency_gate._branches import BRANCHES
        assert BRANCHES["m_cycle_reconciliation.m6.nodata"].check == "m_cycle_reconciliation"
        assert BRANCHES["m_cycle_reconciliation.m6.nodata"].kind == "missing"
        assert BRANCHES["n_cycle_reconciliation.n4.nodata"].kind == "missing"
        assert BRANCHES["m_cycle_reconciliation.exception"].kind == "exception"
        assert BRANCHES["n_cycle_reconciliation.exception"].kind == "exception"

    def test_ids_match_producer_constants(self):
        """白名单 id 与产出方常量逐字一致（防手误拼错）"""
        from app.services.formula_hub.m_extra_checks import CHECK_M6_ADJ_VS_DETAIL
        from app.services.formula_hub.n_extra_checks import CHECK_N4_DETAIL_CROSS
        assert CHECK_M6_ADJ_VS_DETAIL in M_CYCLE_BLOCKING_CHECK_IDS
        assert CHECK_N4_DETAIL_CROSS in N_CYCLE_BLOCKING_CHECK_IDS  # 2026-12-19 演练定稿升级

    def test_producers_registered(self):
        from app.services.formula_hub.formula_subjects import SUBJECTS
        assert SUBJECTS["M6"].check_producer
        assert SUBJECTS["N4"].check_producer


class TestDashboardCycleInference:
    def test_mn_subject_names_infer_own_cycle(self):
        """「M6 …勾稽」归 M、「N4 …勾稽」归 N（CYCLES 已含 M/N）"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        assert svc._infer_cycle_from_check(f"{M_NAMES['M6']}:m6.x") == "M"
        assert svc._infer_cycle_from_check(f"{N_NAMES['N4']}:n4.x") == "N"
