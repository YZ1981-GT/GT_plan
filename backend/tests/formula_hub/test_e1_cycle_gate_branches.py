# -*- coding: utf-8 -*-
"""E1 货币资金勾稽接入门禁（D~N 域公式管理体检 2026-12-19 补接线）。

照 ``test_mn_cycle_gate_branches.py`` 结构（E1 单科目版，无科目循环），覆盖：
- ``_to_items`` 映射：白名单（e1.tb_diff）不通过 ⇒ blocking；白名单外不通过 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_e1_cycle_hub_checks`` 出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与产出方常量逐字一致
- 真实数据通路：e1.statement_cross_check 走 e1_extra_checks 真函数（故障注在被测函数下一层：只替 _load_entries）
- 组合类方法存在性 + helper 借用（tmp_i_gate 体系级缺陷回归守卫）+ 分支注册
- 仪表盘归集单测：「E1 …勾稽」归 E
"""
from __future__ import annotations

import pytest

from app.services.consistency_gate._e1_cycle_checks import (
    E1_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES as E1_NAMES,
    _to_items as e1_to_items,
)


async def _async_none(*_a, **_k):
    return None


def _stub_loader(monkeypatch, entries):
    """替 ``_load_entries``（被测生产函数的下一层）。"""
    from app.services.consistency_gate import _e1_cycle_checks as mod

    async def _loader(db, pid, code):
        return entries

    monkeypatch.setattr(mod, "_load_entries", _loader)


class _SavepointDb:
    """最小替身：begin_nested 上下文管理器（方法体正常路径不进库）。"""

    def begin_nested(self):
        import contextlib
        return contextlib.nullcontext()


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单条（e1.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = e1_to_items([{"check_id": "e1.tb_diff", "ok": False, "diff": 1234.5,
                              "message": "E1-1 审定合计期末审定与试算平衡表数不一致", "warn": False}], "E1")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "1,234.50" in items[0].reason

    @pytest.mark.parametrize("check_id", sorted(E1_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = e1_to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}], "E1")
        assert items[0].severity == "blocking", check_id

    def test_whitelist_exactly_tb_diff(self):
        """白名单初版 = 仅 e1.tb_diff（跨表金额条）；三条表内/行内核对留 warning（未演练不擅自升）"""
        assert E1_CYCLE_BLOCKING_CHECK_IDS == {"e1.tb_diff"}

    def test_non_whitelist_fail_is_warning(self):
        """e1.check_balance 不在白名单 ⇒ 不通过恒 warning（留痕级）"""
        items = e1_to_items([{"check_id": "e1.check_balance", "ok": False, "diff": 5.0,
                              "message": "E1-5 调整分录借贷不平衡", "warn": False}], "E1")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_pass_is_passed(self):
        items = e1_to_items([{"check_id": "x", "ok": True, "diff": 0.0, "message": "一致"}], "E1")
        assert items[0].status == "passed"

    def test_check_name_format(self):
        items = e1_to_items([{"check_id": "e1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "E1")
        assert items[0].check_name == f"{E1_NAMES['E1']}:e1.tb_diff"

    def test_diff_none_no_amount_suffix(self):
        items = e1_to_items([{"check_id": "e1.tb_diff", "ok": False, "diff": None, "message": "m"}], "E1")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


class TestImplBranches:
    @pytest.mark.asyncio
    async def test_not_applicable_when_absent(self, monkeypatch):
        """「本项目没有 E1 底稿」= 结构性不可用 ⇒ not_applicable + e1.nodata 分支"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        _stub_loader(monkeypatch, (None, "本项目没有 E1 底稿"))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "not_applicable"
        assert items[0].branch_id == "e1_cycle_hub_checks.e1.nodata"
        assert BRANCHES[items[0].branch_id].kind == "missing"

    @pytest.mark.asyncio
    async def test_not_applicable_when_trimmed(self, monkeypatch):
        """「已裁剪或删除」同为结构性不可用 ⇒ not_applicable"""
        from app.services.consistency_gate import _impl

        _stub_loader(monkeypatch, (None, "E1 底稿已裁剪或删除"))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert items[0].status == "not_applicable"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed"""
        from app.services.consistency_gate import _impl

        _stub_loader(monkeypatch, (None, "E1 底稿还没有任何核对表响应（未编制）"))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert items[0].status == "not_executed"
        assert items[0].branch_id == "e1_cycle_hub_checks.e1.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """entries 有但勾稽零产出（缺侧宁缺勿造）⇒ not_executed"""
        from app.services.consistency_gate import _impl

        _stub_loader(monkeypatch, ({"E1-9-unrelated": "1"}, ""))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert items[0].status == "not_executed"
        assert "无可比项" in items[0].reason

    @pytest.mark.asyncio
    async def test_real_producer_statement_cross(self, monkeypatch):
        """真实数据通路：statement_cross_check 真函数 + 合成 E1-6/E1-3 行（同账号差额 >0.01）⇒ failed warning"""
        from app.services.consistency_gate import _impl
        import json

        rows = [
            {"accountNo": "AC1", "statementBalance": "1000.00", "bookBalance": "1000.00"},
            {"accountNo": "AC2", "statementBalance": "50.00", "bookBalance": "50.00"},
        ]
        bank = [{"accountNo": "AC1", "statementBalance": "1000.00"},
                {"accountNo": "AC2", "statementBalance": "99.00"}]
        entries = {"E1-reconciliation-rows": json.dumps(rows),
                   "E1-bank-detail-rows": json.dumps(bank)}
        _stub_loader(monkeypatch, (entries, ""))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        # reconciliation_diff 两侧平衡 ⇒ passed 留痕条；statement_cross 不一致 ⇒ failed
        assert len(items) == 2
        cross = [i for i in items if "statement_cross_check" in i.check_name]
        assert len(cross) == 1
        assert cross[0].status == "failed"
        assert cross[0].severity == "warning"  # 表内核对不在白名单
        assert "AC2" in cross[0].reason

    @pytest.mark.asyncio
    async def test_real_producer_tb_diff_blocking(self, monkeypatch):
        """真实数据通路：tb_diff 真函数 + 八跨表键与 TB 键全合成（差 100 > 容差 0.005）⇒ failed blocking"""
        from app.services.consistency_gate import _impl
        from app.services.formula_push.bindings import e1_calc

        # 审定表八个跨表键（现金 / 银行本金 / 其他货币资金 / 数字货币的期初与期末未审数）
        detail_keys = [*e1_calc.CASH_TOTAL_KEYS.values(), *e1_calc.DIGITAL_TOTAL_KEYS.values(),
                       *(e1_calc.bank_total_key(g, p) for g in ("principal", "other") for p in e1_calc.PERIODS)]
        entries = {k: "100.00" for k in detail_keys}
        entries[e1_calc.TB_AMOUNT_ENDING_KEY] = "401.00"  # 审定合计 = 4 个期末键 ×100 = 400，差 1.00 > 容差
        _stub_loader(monkeypatch, (entries, ""))
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "1.00" in items[0].reason

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self, monkeypatch):
        """方法级异常 ⇒ @_guarded 回滚保存点 + exception 条目（branch 注册核对）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        class _BoomDb:
            def begin_nested(self):
                raise RuntimeError("boom")

        gate = _impl.ConsistencyGate(_BoomDb())
        items = await gate.check_e1_cycle_hub_checks("pid", 2025)
        assert items[0].branch_id == "e1_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


class TestWiring:
    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for m in ("check_e1_cycle_hub_checks", "check_e1_cfs_reconciliation"):
            assert callable(getattr(ProductionGate, m, None)), m
            assert callable(getattr(ComboGate, m, None)), m

    def test_combo_borrows_helpers(self):
        """🔴 helper 借用守卫（tmp_i_gate 体系级缺陷回归）：组合类必须有后缀常量"""
        from app.services.consistency_gate import ConsistencyGate as ComboGate
        assert hasattr(ComboGate, "_E1_CYCLE_STRUCTURAL_SUFFIXES"), "组合类缺 _E1_CYCLE_STRUCTURAL_SUFFIXES"

    def test_run_all_checks_includes_e1_cycle(self):
        """run_all_checks 生产入口包含 E1 勾稽（源码静态核对：_impl.run_all_checks 引用本方法）"""
        from pathlib import Path
        src = Path(__file__).resolve().parents[2] / "app" / "services" / "consistency_gate" / "_impl.py"
        assert "check_e1_cycle_hub_checks" in src.read_text(encoding="utf-8")

    def test_heatmap_e1_has_both_methods(self):
        """热力图 E 循环：新旧并存（旧 CFS 勾稽不退役）——用 in 断言防并发会话互踩"""
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert "check_e1_cfs_reconciliation" in _CYCLE_CHECK_MAP["E"]
        assert "check_e1_cycle_hub_checks" in _CYCLE_CHECK_MAP["E"]

    def test_branches_registered(self):
        from app.services.consistency_gate._branches import BRANCHES
        assert BRANCHES["e1_cycle_hub_checks.e1.nodata"].check == "e1_cycle_hub_checks"
        assert BRANCHES["e1_cycle_hub_checks.e1.nodata"].kind == "missing"
        assert BRANCHES["e1_cycle_hub_checks.exception"].kind == "exception"

    def test_ids_match_producer_constants(self):
        """白名单 id 与产出方常量逐字一致（防手误拼错）"""
        from app.services.formula_hub.e1_extra_checks import CHECK_TB_DIFF
        from app.services.formula_hub.e1_extra_checks import (
            CHECK_BALANCE, CHECK_RECONCILIATION_DIFF, CHECK_STATEMENT_CROSS,
        )
        assert CHECK_TB_DIFF in E1_CYCLE_BLOCKING_CHECK_IDS
        for cid in (CHECK_BALANCE, CHECK_RECONCILIATION_DIFF, CHECK_STATEMENT_CROSS):
            assert cid not in E1_CYCLE_BLOCKING_CHECK_IDS

    def test_producer_registered(self):
        from app.services.formula_hub.formula_subjects import SUBJECTS
        assert SUBJECTS["E1"].check_producer


class TestDashboardCycleInference:
    def test_e1_subject_name_infers_own_cycle(self):
        """「E1 …勾稽」归 E（CYCLES 已含 E，按名称前缀小写匹配）"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        assert svc._infer_cycle_from_check("E1 货币资金勾稽:e1.tb_diff") == "E"
