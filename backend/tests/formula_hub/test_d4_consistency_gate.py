# -*- coding: utf-8 -*-
"""D4 营业收入勾稽接入门禁（spec d4-value-coverage-and-gate-closure 任务 3.4）。

照 ``test_d1_consistency_gate.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（D4_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外不通过 ⇒ warning；通过 ⇒ passed
- ``load_d4_gate_inputs`` / ``build_d4_check`` 的分支（无底稿 / 已裁剪 / 无响应 / 空产出）用替身 db
- ``_impl.check_d4_revenue_hub_checks`` 的三分支出口（not_applicable / not_executed / blocking）用生产入口
- 白名单成员守卫：钉住「白名单 4 条 id 确实在生产 subject_checks 产出全集 ``EXTRA_CHECK_IDS`` 里」（防手误拼错）
- 真实数据通路：构造 entries（D4-2-rows / D4-3-rows / D4-1-rows）+ 替身试算表行走 ``subject_checks`` 真函数，
  blocking / passed 两侧都钉（不 mock 产出方本身——故障注在被测函数下一层）
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.consistency_gate._d4_checks import (
    D4_BLOCKING_CHECK_IDS,
    D4_CHECK_NAME,
    _to_items,
    build_d4_check,
    load_d4_gate_inputs,
)


async def _async_none(*_a, **_k):
    return None


def _entries(d42=None, d43=None, d41=None, d44=None):
    out: dict = {}
    if d42 is not None:
        out["D4-2-rows"] = json.dumps(d42, ensure_ascii=False)
    if d43 is not None:
        out["D4-3-rows"] = json.dumps(d43, ensure_ascii=False)
    if d41 is not None:
        out["D4-1-rows"] = json.dumps(d41, ensure_ascii=False)
    if d44 is not None:
        out["D4-4-rows"] = json.dumps(d44, ensure_ascii=False)
    return out


def _d42_row(product="甲", monthly=100.0, adj=0.0):
    """D4-2 明细行：本期审定 = Σ12 月 + 审计调整（与 ``useD4RevenueDetail.computeRow`` 同口径）。"""
    return {"rowId": f"r-{product}", "product": product, "months": [monthly] * 12,
            "auditAdjustment": adj, "priorUnadjusted": 0, "priorAdjustment": 0}


def _d43_row(item="乙", unadj=50.0, adj=0.0):
    """D4-3 明细行：本期审定 = 未审 + 调整（与 ``useD4OtherRevenue`` 同口径）。"""
    return {"rowId": f"r-{item}", "item": item, "currentUnadjusted": unadj,
            "currentAdjustment": adj, "priorUnadjusted": 0, "priorAdjustment": 0}


def _tb_rows(end6001=0.0, end6051=0.0, resolved=True):
    """推送同款试算表附注行形状（``code_note_rows`` 产出：科目码藏在 key、损益类取本期发生额口径）。"""
    return [
        {"key": "D4-note-6001", "ending": end6001, "ending_resolved": resolved, "is_total": False},
        {"key": "D4-note-6051", "ending": end6051, "ending_resolved": resolved, "is_total": False},
    ]


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（明细合计 − 试算表 6001）不通过 ⇒ blocking"""
        items = _to_items([{"check_id": "d4.tb_6001", "ok": False, "diff": 100.0,
                            "message": "D4-2-rows 合计本期审定 1,200.00 与试算表 6001 1,100.00 差 100.00",
                            "warn": False}])
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason  # 差异金额进 reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（比例类 / 附注校对等留痕项）不通过 ⇒ warning，不 blocking"""
        items = _to_items([{"check_id": "d4-9.concentration", "ok": False, "diff": 0.72,
                            "message": "前 5 名集中度 0.72 超阈值 0.5", "warn": False}])
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_all_four_whitelist_ids_block(self):
        """4 条白名单 id 逐条不通过都 blocking"""
        for check_id in ("d4.tb_6001", "d4.tb_6051", "d4.main-cross", "d4.other-cross"):
            items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}])
            assert items[0].severity == "blocking", check_id

    def test_whitelist_id_diff_none(self):
        """白名单项 diff=None 也 blocking；非白名单项 diff=None 不带差异金额"""
        items = _to_items([{"check_id": "d4.tb_6001", "ok": False, "diff": None, "message": "m"}])
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason
        items2 = _to_items([{"check_id": "note.report-reconcile", "ok": False, "diff": None, "message": "m"}])
        assert items2[0].severity == "warning"

    def test_check_name_format(self):
        items = _to_items([{"check_id": "d4.tb_6001", "ok": False, "diff": 1.0, "message": "m"}])
        assert items[0].check_name == f"{D4_CHECK_NAME}:d4.tb_6001"

    def test_passed_items(self):
        items = _to_items([
            {"check_id": "d4.tb_6001", "ok": True, "diff": 0.0, "message": "一致", "warn": False},
            {"check_id": "note.report-reconcile", "ok": True, "diff": None, "message": "一致"},
        ])
        assert all(it.status == "passed" and it.passed for it in items)
        assert all(it.severity == "warning" for it in items)  # 通过项 severity 保持 warning（不影响 Property 10）


# ---------------------------------------------------------------------------
# 替身 db（照 D1 版 _FakeResult / _FakeDb）
# ---------------------------------------------------------------------------


class _FakeResult:
    """替身 execute 结果：按调用次序提供 scalar_one_or_none / all。"""

    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows if rows is not None else []

    def scalar_one_or_none(self):
        return self._scalar

    def all(self):
        return self._rows


class _FakeDb:
    """按调用次序返回预设结果的替身 db（execute 是协程）。"""

    def __init__(self, results):
        self._results = list(results)
        self.calls = 0

    async def execute(self, *args, **kwargs):
        r = self._results[self.calls] if self.calls < len(self._results) else _FakeResult()
        self.calls += 1
        return r


class TestLoadD4GateInputs:
    @pytest.mark.asyncio
    async def test_no_wp_index(self):
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await load_d4_gate_inputs(db, "pid", 2025)
        assert entries is None and reason == "本项目没有 D4 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        # 第一次查 wp_index 命中，第二次查 working_paper 无未删行
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await load_d4_gate_inputs(db, "pid", 2025)
        assert entries is None and reason == "D4 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await load_d4_gate_inputs(db, "pid", 2025)
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        rows = [SimpleNamespace(item_id="D4-1-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="D4-x", remark=None),
                SimpleNamespace(item_id="D4-2-rows", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await load_d4_gate_inputs(db, "pid", 2025)
        assert reason == ""
        assert entries == {"D4-1-rows": '{"a":1}', "D4-2-rows": '{"b":2}'}  # remark=None 不进


class TestBuildD4Check:
    @pytest.mark.asyncio
    async def test_empty_results_becomes_empty_list(self, monkeypatch):
        """subject_checks 空产出 ⇒ 返回空列表（_impl 转 not_executed）"""
        import app.services.formula_hub.d4_extra_checks as ext
        from app.services.consistency_gate import _d4_checks as mod
        monkeypatch.setattr(ext, "subject_checks", lambda entries, tb_rows: [])
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_none())
        items = await build_d4_check(_FakeDb([]), "pid", 2025, {"D4-2-rows": "[]"})
        assert items == []

    @pytest.mark.asyncio
    async def test_results_mapped(self, monkeypatch):
        import app.services.formula_hub.d4_extra_checks as ext
        from app.services.consistency_gate import _d4_checks as mod
        monkeypatch.setattr(ext, "subject_checks", lambda entries, tb_rows: [
            {"check_id": "d4.tb_6001", "ok": False, "diff": 1.0, "message": "不一致", "warn": False},
        ])
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_none())
        items = await build_d4_check(_FakeDb([]), "pid", 2025, {"D4-2-rows": "[]"})
        assert len(items) == 1 and items[0].severity == "blocking"


# ---------------------------------------------------------------------------
# 生产入口 check_d4_revenue_hub_checks 的三分支出口
# ---------------------------------------------------------------------------


class _SavepointDb:
    """只提供 begin_nested 保存点的替身 db（@_guarded 打开保存点用，不执行 SQL）。"""

    @asynccontextmanager
    async def _nested(self):
        yield None

    def begin_nested(self):
        return self._nested()


class TestImplBranches:
    @pytest.mark.asyncio
    async def test_not_applicable_when_no_wp(self, monkeypatch):
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        async def _none_entries(db, pid, year):
            return None, "本项目没有 D4 底稿"

        with patch("app.services.consistency_gate._d4_checks.load_d4_gate_inputs", _none_entries):
            gate = _impl.ConsistencyGate(_SavepointDb())  # type: ignore[arg-type]
            items = await gate.check_d4_revenue_hub_checks("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "not_applicable"
        assert items[0].branch_id == "d4_revenue_hub_checks.nodata"
        assert BRANCHES[items[0].branch_id].kind == "missing"
        assert items[0].severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_no_responses(self, monkeypatch):
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        async def _none_entries(db, pid, year):
            return None, "D4 底稿还没有任何核对表响应（未编制）"

        with patch("app.services.consistency_gate._d4_checks.load_d4_gate_inputs", _none_entries):
            gate = _impl.ConsistencyGate(_SavepointDb())  # type: ignore[arg-type]
            items = await gate.check_d4_revenue_hub_checks("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "not_executed"
        assert items[0].branch_id == "d4_revenue_hub_checks.nodata"
        assert BRANCHES[items[0].branch_id].kind == "missing"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl

        async def _empty_entries(db, pid, year):
            return {"D4-2-rows": "[]"}, ""

        async def _empty_build(db, pid, year, entries):
            return []

        with patch("app.services.consistency_gate._d4_checks.load_d4_gate_inputs", _empty_entries), \
                patch("app.services.consistency_gate._d4_checks.build_d4_check", _empty_build):
            gate = _impl.ConsistencyGate(_SavepointDb())  # type: ignore[arg-type]
            items = await gate.check_d4_revenue_hub_checks("pid", 2025)
        assert len(items) == 1
        assert items[0].status == "not_executed"
        assert items[0].branch_id == "d4_revenue_hub_checks.nodata"

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + .exception 分支（不冒充数据不完整）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES

        class _BoomDb:
            @asynccontextmanager
            async def _nested(self):
                raise RuntimeError("injected savepoint failure")
                yield  # pragma: no cover

            def begin_nested(self):
                return self._nested()

        gate = _impl.ConsistencyGate(_BoomDb())  # type: ignore[arg-type]
        items = await gate.check_d4_revenue_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "d4_revenue_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（真 subject_checks，不 mock 产出方）
# ---------------------------------------------------------------------------


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_passed_when_all_reconcile(self, monkeypatch):
        """明细合计 = 试算表、审定小计 = 明细合计 ⇒ 4 条白名单全过（severity 保持 warning）"""
        from app.services.consistency_gate import _d4_checks as mod

        entries = _entries(d42=[_d42_row(adj=5.0)],      # 主营明细合计 1205
                           d43=[_d43_row(unadj=50.0, adj=2.0)])  # 其他明细合计 52
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_return(_tb_rows(end6001=1205.0, end6051=52.0)))
        items = await build_d4_check(_FakeDb([]), "pid", 2025, entries)
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        for check_id in ("d4.tb_6001", "d4.tb_6051", "d4.main-cross", "d4.other-cross"):
            assert check_id in by_id, sorted(by_id)
            assert by_id[check_id].passed is True, (check_id, by_id[check_id].reason)
            assert by_id[check_id].severity == "warning"

    @pytest.mark.asyncio
    async def test_blocking_when_detail_total_differs_from_tb(self, monkeypatch):
        """明细合计与试算表 6001 差 0.01（> 容差 0.005）⇒ blocking 项存在且 severity 是 blocking"""
        from app.services.consistency_gate import _d4_checks as mod

        entries = _entries(d42=[_d42_row()], d43=[_d43_row()])
        # 主营明细 1200 / 其他 52，试算表各差 0.01 ⇒ tb_6001 与 tb_6051 都 blocking
        monkeypatch.setattr(mod, "_load_tb_rows",
                            lambda *a, **k: _async_return(_tb_rows(end6001=1199.99, end6051=51.99)))
        items = await build_d4_check(_FakeDb([]), "pid", 2025, entries)
        blocking = [it for it in items if not it.passed and it.severity == "blocking"]
        blocking_ids = {it.check_name.rsplit(":", 1)[1] for it in blocking}
        assert blocking_ids == {"d4.tb_6001", "d4.tb_6051"}
        # 交叉核对（小计 ↔ 明细）两侧同源 ⇒ 仍通过
        for it in items:
            if it.check_name.rsplit(":", 1)[1] in ("d4.main-cross", "d4.other-cross"):
                assert it.passed is True, it.reason

    @pytest.mark.asyncio
    async def test_tb_unavailable_tb_checks_not_produced(self, monkeypatch):
        """试算表不可用 ⇒ 4 条白名单 tb/交叉类里 tb 两类不产出（宁缺勿造）；其余留痕项照常"""
        from app.services.consistency_gate import _d4_checks as mod

        entries = _entries(d42=[_d42_row()], d43=[_d43_row()])
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_return(None))
        items = await build_d4_check(_FakeDb([]), "pid", 2025, entries)
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "d4.tb_6001" not in ids and "d4.tb_6051" not in ids
        assert {"d4.main-cross", "d4.other-cross"} <= ids


def _async_return(value):
    async def _inner(*_a, **_k):
        return value
    return _inner()


# ---------------------------------------------------------------------------
# 白名单成员守卫（照 D1 版 TestWhitelistMembershipGuard）
# ---------------------------------------------------------------------------


class TestWhitelistMembershipGuard:
    """白名单成员守卫：D4_BLOCKING_CHECK_IDS ⊆ subject_checks 产出全集 EXTRA_CHECK_IDS（防手误拼错 id）。"""

    def test_whitelist_ids_exist_in_producer_constants(self):
        """4 条白名单 id 与生产产出方常量逐字一致（产出方改 id/常量 ⇒ 这里红）"""
        from app.services.formula_hub.d4_extra_checks import (
            CHECK_MAIN_CROSS, CHECK_OTHER_CROSS, CHECK_TB_6001, CHECK_TB_6051, EXTRA_CHECK_IDS,
        )
        producer_ids = {CHECK_TB_6001, CHECK_TB_6051, CHECK_MAIN_CROSS, CHECK_OTHER_CROSS}
        missing = D4_BLOCKING_CHECK_IDS - producer_ids
        assert not missing, f"白名单 id 不在产出方常量全集: {missing}"
        # 白名单是产出全集（10 条）的真子集
        assert set(EXTRA_CHECK_IDS) >= D4_BLOCKING_CHECK_IDS
        assert all(i.startswith("d4.") for i in D4_BLOCKING_CHECK_IDS)

    def test_quiet_still_warn_false(self):
        """产出方 ``_quiet`` 仍一律 warn=False：白名单判据不依赖 warn，但白名单外的降级语义不变"""
        from app.services.formula_hub.d4_extra_checks import _quiet
        sample = _quiet("d4.x", True, 0.0, "m")
        assert sample["warn"] is False


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。"""

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_d4_revenue_hub_checks", None))
        assert callable(getattr(ComboGate, "check_d4_revenue_hub_checks", None))
        assert hasattr(ComboGate, "check_d4_revenue_reconciliation") is False
