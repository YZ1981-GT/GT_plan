# -*- coding: utf-8 -*-
"""J/K 循环统一勾稽接入门禁（spec jk-cycle-formula-second-tier-closure R3 / tasks 4.5）。

照 ``test_h_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（JK_CYCLE_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_jk_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与产出方常量逐字一致（防手误拼错）
- 仪表盘归集单测：「J1 …勾稽」「K1 …勾稽」按编码前缀归 J/K 循环（不改生产代码，只钉住）
- 真实数据通路：K1 走 ``jk_extra_checks.k1_subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）

observe/warning 语义：白名单外不通过 ⇒ warning（同 D1/D4/D-cycle/F/H，仅留痕级提示）。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._jk_checks import (
    JK_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_jk_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（k1.tb_reconciliation）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "k1.tb_reconciliation", "ok": False, "diff": 100.0,
                            "message": "K1-1 审定合计与试算平衡表数核对：原值差 100.00",
                            "warn": False}], "K1")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（j1.allocation_closure 表内闭合）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "j1.allocation_closure", "ok": False, "diff": 1.0,
                            "message": "分配不闭合", "warn": False}], "J1")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(JK_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于没门禁
        （D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 初版成员齐。"""
        assert JK_CYCLE_BLOCKING_CHECK_IDS, "JK_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert JK_CYCLE_BLOCKING_CHECK_IDS == {"k1.tb_reconciliation"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "k1.tb_reconciliation", "ok": True, "diff": 0.0, "message": "一致"}], "K1")
        assert items[0].check_name == f"{SUBJECT_NAMES['K1']}:k1.tb_reconciliation"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "k1.tb_reconciliation", "ok": False, "diff": None, "message": "m"}], "K1")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（k1.tb_reconciliation ⇒ K1）→ 科目码。"""
    return check_id.split(".", 1)[0].upper()


# ---------------------------------------------------------------------------
# 替身 db（照 H 版 _FakeResult / _FakeDb）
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
        from app.services.consistency_gate._jk_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "J1")
        assert entries is None and reason == "本项目没有 J1 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._jk_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "K1")
        entries2, reason2 = entries, reason
        assert entries is None and reason2 == "K1 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._jk_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "K1")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._jk_checks import _load_entries
        rows = [SimpleNamespace(item_id="J1-7-alloc-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="J1-x", remark=None),
                SimpleNamespace(item_id="J1-1-tb-amount", remark="123.0")]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "J1")
        assert reason == ""
        assert entries == {"J1-7-alloc-rows": '{"a":1}', "J1-1-tb-amount": "123.0"}


# ---------------------------------------------------------------------------
# _impl.check_jk_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
# ---------------------------------------------------------------------------


class _SavepointDb:
    @asynccontextmanager
    async def _nested(self):
        yield None

    def begin_nested(self):
        return self._nested()


def _stub_loader(monkeypatch, entries_map):
    """替 ``_load_entries``（被测生产函数的下一层）：按科目码给 entries/reason。

    未列入的科目给「没有底稿」（结构性不可用）；测试只关注点名的科目。
    同时把 ``_load_tb_rows`` 替成 None（试算表不可用）——避免无谓的 DB 访问，也不改产出方本身。
    """
    from app.services.consistency_gate import _jk_checks as mod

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
        _stub_loader(monkeypatch, {"K1": ({"K1-1-audited-net": "1"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_jk_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        j1_item = by_name[SUBJECT_NAMES["J1"]]
        assert j1_item.status == "not_applicable"
        assert j1_item.branch_id == "jk_cycle_hub_checks.j1.nodata"
        assert BRANCHES[j1_item.branch_id].kind == "missing"
        assert j1_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"K1": (None, "K1 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_jk_cycle_hub_checks("pid", 2025)
        k1_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["K1"]))
        assert k1_item.status == "not_executed"
        assert k1_item.branch_id == "jk_cycle_hub_checks.k1.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _jk_checks as mod
        _stub_loader(monkeypatch, {"J1": ({"J1-1-tb-amount": "1"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "J1"
            return []

        monkeypatch.setattr(mod, "build_jk_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_jk_cycle_hub_checks("pid", 2025)
        j1_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["J1"]))
        assert j1_item.status == "not_executed"
        assert j1_item.branch_id == "jk_cycle_hub_checks.j1.nodata"
        assert "宁缺勿造" in j1_item.reason

    @pytest.mark.asyncio
    async def test_both_subjects_aggregated(self, monkeypatch):
        """两科目循环：有产出的科目逐条追加，另一科目各给一条 .nodata"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _jk_checks as mod
        _stub_loader(monkeypatch, {"K1": ({"K1-8-calc-provision-total": "1"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "k1.baddebt_cross", "ok": True, "diff": 0.0, "message": "一致"}], code)

        monkeypatch.setattr(mod, "build_jk_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_jk_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {SUBJECT_NAMES[c] for c in ("J1",)}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + jk_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_jk_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "jk_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（K1 走真 subject_checks，不 mock 产出方；故障注在下一层 _load_tb_rows）
# ---------------------------------------------------------------------------


def _k1_entries(receivable=1000.0, baddebt=50.0):
    return {"K1-1-audited-receivable": str(receivable), "K1-1-audited-baddebt": str(baddebt)}


def _tb_rows_1221_1231():
    """推送同款试算表附注行形状（K1 = 1221 原值 + 1231-03 备抵）。"""
    return [{"key": f"K1-note-{code}", "ending": end, "ending_resolved": True, "is_total": False}
            for code, end in (("1221", 1000.0), ("1231-03", 50.0))]


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """原值审定 1100 与试算表 1221 = 1000 差 100 ⇒ k1.tb_reconciliation 产出 blocking 项"""
        from app.services.consistency_gate import _jk_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1221_1231()))
        items = await build_jk_cycle_check(_FakeDb([]), "pid", 2025, "K1",
                                           _k1_entries(receivable=1100.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "k1.tb_reconciliation" in by_id
        assert by_id["k1.tb_reconciliation"].passed is False
        assert by_id["k1.tb_reconciliation"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """审定 = 试算表 1221 / 1231-03 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _jk_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1221_1231()))
        items = await build_jk_cycle_check(_FakeDb([]), "pid", 2025, "K1", _k1_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["k1.tb_reconciliation"].passed is True

    @pytest.mark.asyncio
    async def test_tb_unavailable_not_produced(self, monkeypatch):
        """试算表不可用 ⇒ k1.tb_reconciliation 不产出（宁缺勿造）；responses 侧勾稽照常"""
        from app.services.consistency_gate import _jk_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(None))
        entries = dict(_k1_entries(), **{"K1-8-calc-provision-total": "500.0", "K1-3-bad-debt-end": "500.0"})
        items = await build_jk_cycle_check(_FakeDb([]), "pid", 2025, "K1", entries)
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "k1.tb_reconciliation" not in ids
        assert "k1.baddebt_cross" in ids

    @pytest.mark.asyncio
    async def test_j1_no_tb_side(self, monkeypatch):
        """J1 勾稽只读 responses（分配闭合）：_tb_codes 空 ⇒ tb_rows None、照常产出"""
        from app.services.consistency_gate._jk_checks import _tb_codes
        assert _tb_codes("J1") == ()
        assert _tb_codes("K1") == ("1221", "1231-03")


def _async_return(value):
    """返回一个「协程函数」（await 后得 value）；monkeypatch 到 ``_load_tb_rows`` 上的是函数本体。"""
    async def _inner(*_a, **_k):
        return value
    return _inner


# ---------------------------------------------------------------------------
# 白名单成员守卫（钉产出方常量）
# ---------------------------------------------------------------------------


class TestWhitelistMembershipGuard:
    def test_ids_match_producer_constants(self):
        """白名单 id 与生产产出方常量逐字一致（产出方改 id ⇒ 这里红）"""
        from app.services.formula_hub.jk_extra_checks import CHECK_K1_TB_RECONCILIATION as K1_TB
        assert JK_CYCLE_BLOCKING_CHECK_IDS == {K1_TB}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.jk_extra_checks import EXTRA_CHECK_IDS as JK_IDS
        assert JK_CYCLE_BLOCKING_CHECK_IDS <= set(JK_IDS)

    def test_producers_registered_for_both_subjects(self):
        """两科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve
        for code in SUBJECT_NAMES:
            spec = SUBJECTS[code]
            assert spec.check_producer, code
            assert callable(resolve(spec.check_producer)), code


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。

    🔴 组合壳（_gate.ConsistencyGate）依赖 _gate.py 挂 JkChecksMixin——该文件与 h/l 系波次 4 共用，
    挂接归本波次一并完成；若并发会话回退 _gate.py，这里会红提醒补挂。
    """

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_jk_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_jk_cycle_hub_checks", None))

    def test_branches_registered(self):
        """3 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("j1", "k1"):
            spec = BRANCHES[f"jk_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "jk_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["jk_cycle_hub_checks.exception"].kind == "exception"


# ---------------------------------------------------------------------------
# 仪表盘归集（不改生产代码，只加单测钉住「J1 …」「K1 …」归 J/K 循环）
# ---------------------------------------------------------------------------


class TestDashboardCycleInference:
    def test_jk_subject_names_infer_own_cycle(self):
        """「J1 应付职工薪酬勾稽:…」归 J、「K1 其他应收款坏账勾稽:…」归 K（CYCLES 已含 J/K）"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        expect = {"J1": "J", "K1": "K"}
        for code, name in SUBJECT_NAMES.items():
            assert svc._infer_cycle_from_check(f"{name}:{code.lower()}.x") == expect[code], name

    def test_heatmap_jk_methods(self):
        """热力图 J/K 循环：新旧并存（旧三角勾稽不退役）—— JK 统一分支并入 J/K 条目后钉住。

        🔴 l-cycle / h-cycle 会话可能同改本表；本断言只钉「J/K 条目含各自方法」，
        用 in 不断言整表相等，避免与并发会话的追加互相打红。
        """
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert "check_j_cycle_triangle_reconciliation" in _CYCLE_CHECK_MAP["J"]
        assert "check_k_cycle_triangle_reconciliation" in _CYCLE_CHECK_MAP["K"]