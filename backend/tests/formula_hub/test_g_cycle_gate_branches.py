# -*- coding: utf-8 -*-
"""G 循环四科目统一勾稽接入门禁（spec g-cycle-formula-second-tier-closure tasks 5.6）。

照 ``test_h_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（G_CYCLE_BLOCKING_CHECK_IDS 初版 3 条 tb_diff 族，tasks 5.5
  真库演练校准维持）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed（observe/warning 语义）
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_g_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与 ``g_extra_checks`` 产出方常量逐字一致 + EXTRA_CHECK_IDS 真子集
- 真实数据通路：G1 走 ``g_extra_checks.g1_subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）
- 组合类 helper 借用（tmp_i_gate 教训：只借主方法 ⇒ 生产入口 AttributeError 被 @_guarded 吞）
- 仪表盘归集单测：「G1 …勾稽:…」按编码前缀归 G 循环（不改生产代码，只钉住）
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._g_checks import (
    G_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_g_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（g4.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "g4.tb_diff", "ok": False, "diff": 100.0,
                            "message": "G4-1 债权投资净值（审定）与试算表 1504 差 100.00",
                            "warn": False}], "G4")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（g6.voucher_balance 表内借贷核对）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "g6.voucher_balance", "ok": False, "diff": 1.0,
                            "message": "不平衡", "warn": False}], "G6")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(G_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于
        没门禁（D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 初版 3 条成员齐
        （tasks 5.5 演练校准裁决，GATE_REHEARSAL.md）。"""
        assert G_CYCLE_BLOCKING_CHECK_IDS, "G_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert G_CYCLE_BLOCKING_CHECK_IDS == {"g1.tb_diff", "g4.tb_diff", "g5.tb_check"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "g1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "G1")
        assert items[0].check_name == f"{SUBJECT_NAMES['G1']}:g1.tb_diff"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "g4.tb_diff", "ok": False, "diff": None, "message": "m"}], "G4")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（g4.tb_diff ⇒ G4）→ 科目码。"""
    return check_id.split(".", 1)[0].upper()


# ---------------------------------------------------------------------------
# 替身 db（照 H/D-cycle 版 _FakeResult / _FakeDb）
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
        from app.services.consistency_gate._g_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "G1")
        assert entries is None and reason == "本项目没有 G1 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._g_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "G4")
        assert entries is None and reason == "G4 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._g_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "G5")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._g_checks import _load_entries
        rows = [SimpleNamespace(item_id="G1-1-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="G1-x", remark=None),
                SimpleNamespace(item_id="G1-1-tb-amount", remark="123.45")]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "G1")
        assert reason == ""
        assert entries == {"G1-1-rows": '{"a":1}', "G1-1-tb-amount": "123.45"}


# ---------------------------------------------------------------------------
# _impl.check_g_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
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
    同时把 ``_load_tb_rows`` 替成 None（G 系勾稽右值走推送键快照，tb_rows 有意不用——签名兼容传参）。
    """
    from app.services.consistency_gate import _g_checks as mod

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
        _stub_loader(monkeypatch, {"G4": ({"G4-1-rows": "{}"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_g_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        g1_item = by_name[SUBJECT_NAMES["G1"]]
        assert g1_item.status == "not_applicable"
        assert g1_item.branch_id == "g_cycle_hub_checks.g1.nodata"
        assert BRANCHES[g1_item.branch_id].kind == "missing"
        assert g1_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"G6": (None, "G6 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_g_cycle_hub_checks("pid", 2025)
        g6_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["G6"]))
        assert g6_item.status == "not_executed"
        assert g6_item.branch_id == "g_cycle_hub_checks.g6.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _g_checks as mod
        _stub_loader(monkeypatch, {"G5": ({"G5-1-tb-amount": "1"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "G5"
            return []

        monkeypatch.setattr(mod, "build_g_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_g_cycle_hub_checks("pid", 2025)
        g5_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["G5"]))
        assert g5_item.status == "not_executed"
        assert g5_item.branch_id == "g_cycle_hub_checks.g5.nodata"
        assert "宁缺勿造" in g5_item.reason

    @pytest.mark.asyncio
    async def test_all_four_subjects_aggregated(self, monkeypatch):
        """四科目循环：有产出的科目逐条追加，其余科目各给一条 .nodata"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _g_checks as mod
        _stub_loader(monkeypatch, {"G1": ({"G1-1-rows": "{}"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "g1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], code)

        monkeypatch.setattr(mod, "build_g_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_g_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {
            SUBJECT_NAMES[c] for c in ("G4", "G5", "G6")}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + g_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_g_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "g_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（G1 走真 g1_subject_checks，不 mock 产出方；故障注在下一层）
# ---------------------------------------------------------------------------


def _g1_entries(tb_diff: float = 0.0, voucher: list | None = None):
    """G1 审定表 keyed store + 推送键快照 + 可选分录行。

    store 两 leaf（cost-x / fv-x 各 1000 审定，无超一年 footer 行）⇒ 合计 2000；
    tb_diff = 审定合计 − 推送键（正值 = 审定更大 ⇒ 与快照 0 差不等于 tb_diff，
    这里直接用推送键承载差额：快照 = 2000 − tb_diff）。
    """
    store = {
        "cost-row-1": {"closingUnadjusted": 1000.0, "closingAdjustment": 0.0},
        "fv-row-1": {"closingUnadjusted": 1000.0, "closingAdjustment": 0.0},
    }
    entries = {
        "G1-1-rows": json.dumps(store),
        "G1-1-tb-amount": f"{2000.0 - tb_diff}",
    }
    if voucher is not None:
        entries["G1-3-rows"] = json.dumps(voucher)
    return entries


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """审定合计 2000 与推送键 1900 差 100 ⇒ g1.tb_diff 产出 blocking 项"""
        from app.services.consistency_gate import _g_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_g_cycle_check(_FakeDb([]), "pid", 2025, "G1",
                                          _g1_entries(tb_diff=100.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "g1.tb_diff" in by_id
        assert by_id["g1.tb_diff"].passed is False
        assert by_id["g1.tb_diff"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """审定合计 = 推送键 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _g_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_g_cycle_check(_FakeDb([]), "pid", 2025, "G1", _g1_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["g1.tb_diff"].passed is True

    @pytest.mark.asyncio
    async def test_voucher_fail_is_warning_not_blocking(self, monkeypatch):
        """分录不平衡（表内核对，白名单外）⇒ g1.voucher_balance 不通过但 severity=warning"""
        from app.services.consistency_gate import _g_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_g_cycle_check(
            _FakeDb([]), "pid", 2025, "G1",
            _g1_entries(voucher=[{"debitAmount": 500.0, "creditAmount": 0.0}]))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["g1.voucher_balance"].passed is False
        assert by_id["g1.voucher_balance"].severity == "warning"

    @pytest.mark.asyncio
    async def test_missing_keys_not_produced(self, monkeypatch):
        """rows / 推送键均缺 ⇒ g1.tb_diff 不产出（宁缺勿造），全部缺 ⇒ 空列表（_impl 转 not_executed）"""
        from app.services.consistency_gate import _g_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_g_cycle_check(_FakeDb([]), "pid", 2025, "G1", {})
        assert items == []


def _async_return(value):
    async def _inner(*_a, **_k):
        return value
    return _inner


# ---------------------------------------------------------------------------
# 白名单成员守卫（钉 g_extra_checks 产出方常量）
# ---------------------------------------------------------------------------


class TestWhitelistMembershipGuard:
    def test_ids_match_producer_constants(self):
        """3 条白名单 id 与生产产出方常量逐字一致（产出方改 id ⇒ 这里红，防改名漂移）"""
        from app.services.formula_hub.g_extra_checks import (
            CHECK_G1_TB_DIFF, CHECK_G4_TB_DIFF, CHECK_G5_TB_CHECK,
        )
        assert G_CYCLE_BLOCKING_CHECK_IDS == {CHECK_G1_TB_DIFF, CHECK_G4_TB_DIFF, CHECK_G5_TB_CHECK}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.g_extra_checks import EXTRA_CHECK_IDS
        assert G_CYCLE_BLOCKING_CHECK_IDS < set(EXTRA_CHECK_IDS)

    def test_producers_registered_for_all_four_subjects(self):
        """四科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve
        for code in SUBJECT_NAMES:
            spec = SUBJECTS[code]
            assert spec.check_producer, code
            assert callable(resolve(spec.check_producer)), code

    def test_tb_codes_single_source(self):
        """科目码取推送侧单一来源 balance_adj._SPECS（不另抄字面量，防口径分裂）"""
        from app.services.consistency_gate._g_checks import _tb_codes
        from app.services.formula_push.bindings import balance_adj
        for code in SUBJECT_NAMES:
            assert _tb_codes(code) == tuple(balance_adj._SPECS[code].account_codes)


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。"""

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_g_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_g_cycle_hub_checks", None))

    def test_combo_gate_borrows_helper_and_suffixes(self):
        """🔴 组合类必须借齐 helper + SUFFIXES：_gate.ConsistencyGate 不是 _impl.ConsistencyGate
        子类，主方法体内 ``self._g_cycle_subject_items`` / ``self._G_CYCLE_STRUCTURAL_SUFFIXES``
        只会在 _Impl 上解析——只借主方法 ⇒ 生产入口（router/签字/导出走 _gate.ConsistencyGate）
        跑 hub 检查必 AttributeError，被 ``@_guarded`` 吞成单条 exception 条目，四科勾稽在生产路径
        恒不执行（tmp_i_gate/gate_rehearsal.py 实证）。"""
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for attr in ("_g_cycle_subject_items", "_G_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, attr), attr
        gate = ComboGate(SimpleNamespace())
        assert callable(gate._g_cycle_subject_items)
        assert gate._G_CYCLE_STRUCTURAL_SUFFIXES == ("底稿", "已裁剪或删除")

    def test_branches_registered(self):
        """5 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("g1", "g4", "g5", "g6"):
            spec = BRANCHES[f"g_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "g_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["g_cycle_hub_checks.exception"].kind == "exception"

    def test_old_triangle_branches_untouched(self):
        """旧体系 A g_cycle_triangle_reconciliation 并存不退役（GATE_RETIRE_TABLE.md 裁决）：
        分支 1~9 号全部保留"""
        from app.services.consistency_gate._branches import BRANCHES
        for n in (1, 2, 3, 4, 5, 6, 7, 8, 9):
            assert any(k.startswith(f"g_cycle_triangle_reconciliation.{n}.") for k in BRANCHES), n


# ---------------------------------------------------------------------------
# 仪表盘归集（不改生产代码，只加单测钉住「G1 …勾稽」归 G 循环）
# ---------------------------------------------------------------------------


class TestDashboardCycleInference:
    def test_g_subject_names_infer_g_cycle(self):
        """「G1 交易性金融资产勾稽:g1.tb_diff」等四科目名按编码前缀归 G 循环"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        for code, name in SUBJECT_NAMES.items():
            assert svc._infer_cycle_from_check(f"{name}:{code.lower()}.x") == "G", name

    def test_heatmap_map_has_both_g_methods(self):
        """热力图 G 循环同时列新旧两个方法（旧三角并存，4 条 VR 全保留）"""
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert _CYCLE_CHECK_MAP["G"] == ["check_g_cycle_triangle_reconciliation",
                                         "check_g_cycle_hub_checks"]