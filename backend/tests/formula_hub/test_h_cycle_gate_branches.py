# -*- coding: utf-8 -*-
"""H 循环四科目统一勾稽接入门禁（spec h-cycle-formula-second-tier-closure R3 / tasks 4.2）。

照 ``test_d_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（H_CYCLE_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_h_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与各科目 EXTRA_CHECK_IDS / 产出方常量逐字一致（防手误拼错）
- 仪表盘归集单测：「H1 固定资产勾稽:…」按编码前缀归 H 循环（tasks 4.5 裁定不改生产代码，只钉住）
- 真实数据通路：H1 走 ``h1_extra_checks.subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）

observe/warning 语义：白名单外不通过 ⇒ warning（同 D1/D4/D-cycle，仅留痕级提示）。
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._h_checks import (
    H_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_h_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（h2.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "h2.tb_diff", "ok": False, "diff": 100.0,
                            "message": "H2-1 在建工程审定合计 1,200.00 与试算表 1604 1,100.00 差 100.00",
                            "warn": False}], "H2")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（h5.detail_cross 表内核对）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "h5.detail_cross", "ok": False, "diff": 1.0,
                            "message": "审定与明细不符", "warn": False}], "H5")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(H_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于没门禁
        （D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 2 条初版成员齐。"""
        assert H_CYCLE_BLOCKING_CHECK_IDS, "H_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert H_CYCLE_BLOCKING_CHECK_IDS == {"h1.tb_diff", "h2.tb_diff"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "h1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "H1")
        assert items[0].check_name == f"{SUBJECT_NAMES['H1']}:h1.tb_diff"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "h2.tb_diff", "ok": False, "diff": None, "message": "m"}], "H2")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（h2.tb_diff ⇒ H2）→ 科目码。"""
    return check_id.split(".", 1)[0].upper()


# ---------------------------------------------------------------------------
# 替身 db（照 D-cycle 版 _FakeResult / _FakeDb）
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
    """按调用次序返回预设结果的替身 db（execute 是协程）。"""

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
        from app.services.consistency_gate._h_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "H1")
        assert entries is None and reason == "本项目没有 H1 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._h_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "H2")
        assert entries is None and reason == "H2 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._h_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "H5")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._h_checks import _load_entries
        rows = [SimpleNamespace(item_id="H1-1-cost-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="H1-x", remark=None),
                SimpleNamespace(item_id="H1-3-rows", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "H1")
        assert reason == ""
        assert entries == {"H1-1-cost-rows": '{"a":1}', "H1-3-rows": '{"b":2}'}


# ---------------------------------------------------------------------------
# _impl.check_h_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
# ---------------------------------------------------------------------------


class _SavepointDb:
    @asynccontextmanager
    async def _nested(self):
        yield None

    def begin_nested(self):
        return self._nested()


def _stub_loader(monkeypatch, entries_map):
    """替 ``_load_entries``（被测生产函数的下一层）：按科目码给 entries/reason。

    未列入的科目给「没有底稿」（结构性不可用）；测试只关注点名的科目，其余科目怎么出 .nodata 不影响断言。
    同时把 ``_load_tb_rows`` 替成 None（试算表不可用）——避免无谓的 DB 访问，也不改产出方本身。
    """
    from app.services.consistency_gate import _h_checks as mod

    async def _loader(db, pid, code):
        return entries_map.get(code, (None, f"本项目没有 {code} 底稿"))

    monkeypatch.setattr(mod, "_load_entries", _loader)
    monkeypatch.setattr(mod, "_load_tb_rows", _async_none)


class TestImplBranches:
    @pytest.mark.asyncio
    async def test_not_applicable_when_absent(self, monkeypatch):
        """「本项目没有 X 底稿」= 结构性不可用 ⇒ not_applicable + 该科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate._branches import BRANCHES
        _stub_loader(monkeypatch, {"H2": ({"H2-1-rows": "[]"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_h_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        h1_item = by_name[SUBJECT_NAMES["H1"]]
        assert h1_item.status == "not_applicable"
        assert h1_item.branch_id == "h_cycle_hub_checks.h1.nodata"
        assert BRANCHES[h1_item.branch_id].kind == "missing"
        assert h1_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"H5": (None, "H5 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_h_cycle_hub_checks("pid", 2025)
        h5_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["H5"]))
        assert h5_item.status == "not_executed"
        assert h5_item.branch_id == "h_cycle_hub_checks.h5.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _h_checks as mod
        _stub_loader(monkeypatch, {"H8": ({"H8-1-cost-audited-total": "1"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "H8"
            return []

        monkeypatch.setattr(mod, "build_h_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_h_cycle_hub_checks("pid", 2025)
        h8_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["H8"]))
        assert h8_item.status == "not_executed"
        assert h8_item.branch_id == "h_cycle_hub_checks.h8.nodata"
        assert "宁缺勿造" in h8_item.reason

    @pytest.mark.asyncio
    async def test_all_four_subjects_aggregated(self, monkeypatch):
        """四科目循环：有产出的科目逐条追加，其余科目各给一条 .nodata"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _h_checks as mod
        _stub_loader(monkeypatch, {"H1": ({"H1-1-cost-rows": "[]"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "h1.triangle", "ok": True, "diff": 0.0, "message": "平衡"}], code)

        monkeypatch.setattr(mod, "build_h_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_h_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {
            SUBJECT_NAMES[c] for c in ("H2", "H5", "H8")}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + h_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_h_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "h_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（H1 走真 subject_checks，不 mock 产出方；故障注在下一层 _load_tb_rows）
# ---------------------------------------------------------------------------


def _h1_entries(tb_diff: float = 0.0):
    """H1 三区块各一行 + H1-3 一行；tb_diff = 审定合计 − TB（负值 = TB 更大 ⇒ 不通过）。

    行数据自洽：原值 期初 1000 + 借 100 − 贷 50 = 期末 1050（平衡）；
    备抵层方向相反：期初 1050 + 贷 50 − 借 100 = 期末 1000 ⇒ 三层全平衡（triangle 不干扰断言）。
    """
    cost = [{"rowId": "c1", "category": "房屋及建筑物", "beginBalance": 1000.0, "debit": 100.0,
             "credit": 50.0, "endBalance": 1050.0, "unadjusted": 1050.0, "aje": 0.0, "rje": 0.0,
             "audited": 1050.0 + tb_diff}]
    dep = [{"rowId": "d1", "category": "房屋及建筑物", "beginBalance": 1000.0, "debit": 50.0,
            "credit": 100.0, "endBalance": 1050.0, "unadjusted": 1050.0, "aje": 0.0, "rje": 0.0,
            "audited": 1050.0}]
    impair = [{"rowId": "i1", "category": "房屋及建筑物", "beginBalance": 1000.0, "debit": 50.0,
               "credit": 100.0, "endBalance": 1050.0, "unadjusted": 1050.0, "aje": 0.0, "rje": 0.0,
               "audited": 1050.0}]
    adj = [{"rowId": "adj1", "category": "账项调整", "entryType": "AJE",
            "debitAmount": 0.0, "creditAmount": 0.0}]
    return {
        "H1-1-cost-rows": json.dumps(cost), "H1-1-dep-rows": json.dumps(dep),
        "H1-1-impair-rows": json.dumps(impair), "H1-3-rows": json.dumps(adj),
    }


def _tb_rows_1601_1603():
    """推送同款试算表附注行形状（H1 = 1601/1602/1603 三码，各 1050）。"""
    return [{"key": f"H1-note-{code}", "ending": 1050.0, "ending_resolved": True, "is_total": False}
            for code in ("1601", "1602", "1603")]


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """原值审定 1050+100 与试算表 1601 = 1050 差 100 ⇒ h1.tb_diff 产出 blocking 项"""
        from app.services.consistency_gate import _h_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1601_1603()))
        items = await build_h_cycle_check(_FakeDb([]), "pid", 2025, "H1", _h1_entries(tb_diff=100.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "h1.tb_diff" in by_id
        assert by_id["h1.tb_diff"].passed is False
        assert by_id["h1.tb_diff"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """三区块审定 = 试算表 1601/1602/1603 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _h_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1601_1603()))
        items = await build_h_cycle_check(_FakeDb([]), "pid", 2025, "H1", _h1_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["h1.tb_diff"].passed is True

    @pytest.mark.asyncio
    async def test_tb_unavailable_not_produced(self, monkeypatch):
        """试算表不可用 ⇒ h1.tb_diff 不产出（宁缺勿造），其余勾稽照常"""
        from app.services.consistency_gate import _h_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(None))
        items = await build_h_cycle_check(_FakeDb([]), "pid", 2025, "H1", _h1_entries())
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "h1.tb_diff" not in ids
        assert "h1.triangle" in ids


def _async_return(value):
    """返回一个「协程函数」（await 后得 value）；monkeypatch 到 ``_load_tb_rows`` 上的是函数本体。"""
    async def _inner(*_a, **_k):
        return value
    return _inner


# ---------------------------------------------------------------------------
# 白名单成员守卫（钉各科目 EXTRA_CHECK_IDS / 产出方常量）
# ---------------------------------------------------------------------------


class TestWhitelistMembershipGuard:
    def test_ids_match_producer_constants(self):
        """2 条白名单 id 与生产产出方常量逐字一致（产出方改 id ⇒ 这里红）"""
        from app.services.formula_hub.h1_extra_checks import CHECK_TB_DIFF as H1_TB_DIFF
        from app.services.formula_hub.h2_extra_checks import CHECK_TB_DIFF as H2_TB_DIFF
        assert H_CYCLE_BLOCKING_CHECK_IDS == {H1_TB_DIFF, H2_TB_DIFF}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是各科目产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.h1_extra_checks import EXTRA_CHECK_IDS as H1_IDS
        from app.services.formula_hub.h2_extra_checks import EXTRA_CHECK_IDS as H2_IDS
        from app.services.formula_hub.h5_extra_checks import EXTRA_CHECK_IDS as H5_IDS
        from app.services.formula_hub.h8_extra_checks import EXTRA_CHECK_IDS as H8_IDS
        assert H_CYCLE_BLOCKING_CHECK_IDS <= (
            set(H1_IDS) | set(H2_IDS) | set(H5_IDS) | set(H8_IDS))

    def test_producers_registered_for_all_four_subjects(self):
        """四科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve
        for code in SUBJECT_NAMES:
            spec = SUBJECTS[code]
            assert spec.check_producer, code
            assert callable(resolve(spec.check_producer)), code

    def test_tb_codes_single_source(self):
        """科目码取推送侧单一来源 balance_adj._SPECS（不另抄字面量，防口径分裂）"""
        from app.services.consistency_gate._h_checks import _tb_codes
        from app.services.formula_push.bindings import balance_adj
        for code in SUBJECT_NAMES:
            assert _tb_codes(code) == tuple(balance_adj._SPECS[code].account_codes)


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。"""

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_h_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_h_cycle_hub_checks", None))

    def test_combo_gate_borrows_helper_and_suffixes(self):
        """🔴 组合类必须借齐 helper + SUFFIXES：_gate.ConsistencyGate 不是 _impl.ConsistencyGate
        子类，主方法体内 ``self._h_cycle_subject_items`` / ``self._H_CYCLE_STRUCTURAL_SUFFIXES``
        只会在 _Impl 上解析——只借主方法 ⇒ 生产入口跑 hub 检查必 AttributeError，被 ``@_guarded``
        吞成单条 exception 条目，四科勾稽在生产路径恒不执行（tmp_i_gate/gate_rehearsal.py 实证）。"""
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for attr in ("_h_cycle_subject_items", "_H_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, attr), attr
        # 方法通过组合实例可达（替代身 db 实例化即可）
        from types import SimpleNamespace
        gate = ComboGate(SimpleNamespace())
        assert callable(gate._h_cycle_subject_items)
        assert gate._H_CYCLE_STRUCTURAL_SUFFIXES == ("底稿", "已裁剪或删除")

    def test_branches_registered(self):
        """5 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("h1", "h2", "h5", "h8"):
            spec = BRANCHES[f"h_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "h_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["h_cycle_hub_checks.exception"].kind == "exception"

    def test_old_triangle_branches_trimmed(self):
        """旧三角勾稽退役 VR-H1-01/02 后：1~4 号分支已删、5~8 号保留（历史编号不改）"""
        from app.services.consistency_gate._branches import BRANCHES
        for n in (1, 2, 3, 4):
            for kind in ("missing", "exception"):
                assert f"h_cycle_triangle_reconciliation.{n}.{kind}" not in BRANCHES
        assert "h_cycle_triangle_reconciliation.5.missing" in BRANCHES
        assert "h_cycle_triangle_reconciliation.7.missing" in BRANCHES


# ---------------------------------------------------------------------------
# 仪表盘归集（tasks 4.5：不改生产代码，只加单测钉住「H1 …勾稽」归 H 循环）
# ---------------------------------------------------------------------------


class TestDashboardCycleInference:
    def test_h_subject_names_infer_h_cycle(self):
        """「H1 固定资产勾稽:h1.tb_diff」等四科目名按编码前缀归 H 循环"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        for code, name in SUBJECT_NAMES.items():
            assert svc._infer_cycle_from_check(f"{name}:{code.lower()}.x") == "H", name

    def test_heatmap_map_has_both_h_methods(self):
        """热力图 H 循环同时列新旧两个方法（旧三角并存，01/02 已在旧方法内退役）"""
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert _CYCLE_CHECK_MAP["H"] == ["check_h_cycle_triangle_reconciliation",
                                         "check_h_cycle_hub_checks"]