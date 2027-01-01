# -*- coding: utf-8 -*-
"""I 循环五科目统一勾稽接入门禁（spec i-cycle-formula-second-tier-closure R3 / tasks 4.2~4.5）。

照 ``test_h_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（I_CYCLE_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_i_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与各科目 EXTRA_CHECK_IDS / 产出方常量逐字一致（防手误拼错）
- 仪表盘归集单测：「I1 无形资产勾稽:…」按编码前缀归 I 循环（tasks 4.5 裁定不改生产代码，只钉住）
- 真实数据通路：I1 走 ``i1_extra_checks.subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）
- I 组特有：I6 是损益类不在 balance_adj._SPECS ⇒ _tb_codes 走 I_CYCLE_SEGMENTS 兜底码（6604）；
  I5 无勾稽产出方不扫（SUBJECT_NAMES 只含 I1/I2/I3/I4/I6）；旧三角 5/6 号分支已删守卫
  （tasks 4.4 VR-I6-01 退役）；组合类 helper 借用完整（tmp_i_gate 演练实证缺陷防回潮）

observe/warning 语义：白名单外不通过 ⇒ warning（同 D1/D4/D-cycle/F/H，仅留痕级提示）。
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._i_checks import (
    I_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_i_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（i1.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "i1.tb_diff", "ok": False, "diff": 100.0,
                            "message": "I1-1 审定小计与试算表 1701/1702/1703 差 100.00",
                            "warn": False}], "I1")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（i1.triangle 三角恒等式）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "i1.triangle", "ok": False, "diff": 1.0,
                            "message": "三层行级三角核对不符", "warn": False}], "I1")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(I_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于没门禁
        （D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 5 条初版成员齐。"""
        assert I_CYCLE_BLOCKING_CHECK_IDS, "I_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert I_CYCLE_BLOCKING_CHECK_IDS == {
            "i1.tb_diff", "i2.tb_diff", "i3.tb_diff", "i4.tb_diff", "i6.tb_diff"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "i1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "I1")
        assert items[0].check_name == f"{SUBJECT_NAMES['I1']}:i1.tb_diff"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "i2.tb_diff", "ok": False, "diff": None, "message": "m"}], "I2")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（i2.tb_diff ⇒ I2）→ 科目码。"""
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
        from app.services.consistency_gate._i_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[]), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "I1")
        assert entries is None and reason == "本项目没有 I1 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._i_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[]), _FakeResult(scalar=object())])
        entries, reason = await _load_entries(db, "pid", "I2")
        assert entries is None and reason == "I2 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._i_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[("wp-uuid", "I3")]), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "I3")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._i_checks import _load_entries
        rows = [SimpleNamespace(item_id="I1-adj-cost-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="I1-x", remark=None),
                SimpleNamespace(item_id="I1-adj-amort-rows", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(rows=[("wp-uuid", "I1")]), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "I1")
        assert reason == ""
        assert entries == {"I1-adj-cost-rows": '{"a":1}', "I1-adj-amort-rows": '{"b":2}'}


# ---------------------------------------------------------------------------
# _impl.check_i_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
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
    from app.services.consistency_gate import _i_checks as mod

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
        _stub_loader(monkeypatch, {"I2": ({"I2-1-rows": "[]"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_i_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        i1_item = by_name[SUBJECT_NAMES["I1"]]
        assert i1_item.status == "not_applicable"
        assert i1_item.branch_id == "i_cycle_hub_checks.i1.nodata"
        assert BRANCHES[i1_item.branch_id].kind == "missing"
        assert i1_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"I5": (None, "I5 底稿还没有任何核对表响应（未编制）")})
        _stub_loader(monkeypatch, {"I3": (None, "I3 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_i_cycle_hub_checks("pid", 2025)
        i3_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["I3"]))
        assert i3_item.status == "not_executed"
        assert i3_item.branch_id == "i_cycle_hub_checks.i3.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _i_checks as mod
        _stub_loader(monkeypatch, {"I6": ({"I6-adj-expensed": "1"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "I6"
            return []

        monkeypatch.setattr(mod, "build_i_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_i_cycle_hub_checks("pid", 2025)
        i6_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["I6"]))
        assert i6_item.status == "not_executed"
        assert i6_item.branch_id == "i_cycle_hub_checks.i6.nodata"
        assert "宁缺勿造" in i6_item.reason

    @pytest.mark.asyncio
    async def test_all_five_subjects_aggregated(self, monkeypatch):
        """五科目循环：有产出的科目逐条追加，其余科目各给一条 .nodata（I5 不在 SUBJECT_NAMES）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _i_checks as mod
        _stub_loader(monkeypatch, {"I1": ({"I1-adj-cost-rows": "[]"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "i1.triangle", "ok": True, "diff": 0.0, "message": "平衡"}], code)

        monkeypatch.setattr(mod, "build_i_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_i_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {
            SUBJECT_NAMES[c] for c in ("I2", "I3", "I4", "I6")}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + i_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_i_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "i_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（I1 走真 subject_checks，不 mock 产出方；故障注在下一层 _load_tb_rows）
# ---------------------------------------------------------------------------


def _i1_entries(tb_diff: float = 0.0):
    """I1 三区块各一行；tb_diff = 审定小计 − TB（正值 = 审定更大 ⇒ 不通过）。

    行数据自洽：原值 期初 1000 + 增 50 = 期末 1050（无减少）；摊销/减值两行平进平出
    ⇒ triangle 不干扰断言；tb_diff 只加在原值行 audited 上。
    """
    cost = [{"rowId": "c1", "category": "无形资产", "beginBalance": 1000.0, "increase": 50.0,
             "decrease": 0.0, "endBalance": 1050.0, "audited": 1050.0 + tb_diff}]
    amort = [{"rowId": "d1", "category": "累计摊销", "beginBalance": 1050.0, "increase": 0.0,
              "decrease": 0.0, "endBalance": 1050.0, "audited": 1050.0}]
    impair = [{"rowId": "i1", "category": "减值准备", "beginBalance": 1050.0, "increase": 0.0,
               "decrease": 0.0, "endBalance": 1050.0, "audited": 1050.0}]
    return {
        "I1-adj-cost-rows": json.dumps(cost),
        "I1-adj-amort-rows": json.dumps(amort),
        "I1-adj-impair-rows": json.dumps(impair),
    }


def _tb_rows_1701_1703():
    """推送同款试算表附注行形状（I1 = 1701/1702/1703 三码，各 1050）。"""
    return [{"key": f"I1-note-{code}", "ending": 1050.0, "ending_resolved": True, "is_total": False}
            for code in ("1701", "1702", "1703")]


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """原值审定 1150 与试算表 1701 = 1050 差 100 ⇒ i1.tb_diff 产出 blocking 项"""
        from app.services.consistency_gate import _i_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1701_1703()))
        items = await build_i_cycle_check(_FakeDb([]), "pid", 2025, "I1", _i1_entries(tb_diff=100.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "i1.tb_diff" in by_id
        assert by_id["i1.tb_diff"].passed is False
        assert by_id["i1.tb_diff"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """三区块审定 = 试算表 1701/1702/1703 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _i_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_rows_1701_1703()))
        items = await build_i_cycle_check(_FakeDb([]), "pid", 2025, "I1", _i1_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["i1.tb_diff"].passed is True

    @pytest.mark.asyncio
    async def test_tb_unavailable_not_produced(self, monkeypatch):
        """试算表不可用 ⇒ i1.tb_diff 不产出（宁缺勿造），其余勾稽照常"""
        from app.services.consistency_gate import _i_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(None))
        items = await build_i_cycle_check(_FakeDb([]), "pid", 2025, "I1", _i1_entries())
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "i1.tb_diff" not in ids
        assert "i1.triangle" in ids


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
        """5 条白名单 id 与生产产出方常量逐字一致（产出方改 id ⇒ 这里红）"""
        from app.services.formula_hub.i_extra_checks import (
            CHECK_I1_TB_DIFF, CHECK_I2_TB_DIFF, CHECK_I3_TB_DIFF, CHECK_I4_TB_DIFF, CHECK_I6_TB_DIFF,
        )
        assert I_CYCLE_BLOCKING_CHECK_IDS == {
            CHECK_I1_TB_DIFF, CHECK_I2_TB_DIFF, CHECK_I3_TB_DIFF, CHECK_I4_TB_DIFF, CHECK_I6_TB_DIFF}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是各科目产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.i_extra_checks import EXTRA_CHECK_IDS
        assert I_CYCLE_BLOCKING_CHECK_IDS <= set(EXTRA_CHECK_IDS)

    def test_producers_registered_for_all_five_subjects(self):
        """五科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve
        for code in SUBJECT_NAMES:
            spec = SUBJECTS[code]
            assert spec.check_producer, code
            assert callable(resolve(spec.check_producer)), code

    def test_tb_codes_single_source(self):
        """I1~I4 科目码取推送侧单一来源 balance_adj._SPECS（不另抄字面量，防口径分裂）"""
        from app.services.consistency_gate._i_checks import _tb_codes
        from app.services.formula_push.bindings import balance_adj
        for code in ("I1", "I2", "I3", "I4"):
            assert _tb_codes(code) == tuple(balance_adj._SPECS[code].account_codes)

    def test_tb_codes_i6_pnl_from_segments(self):
        """I6 是损益类不在 balance_adj._SPECS（只登记资产类）⇒ 走 I_CYCLE_SEGMENTS 段兜底码 6604"""
        from app.services.consistency_gate._i_checks import _tb_codes
        assert _tb_codes("I6") == ("6604",)

    def test_i5_not_in_subject_names(self):
        """I5 无标准科目无勾稽产出方（CHECKS_FINAL 裁决）⇒ 不在 SUBJECT_NAMES（门禁不扫）"""
        assert "I5" not in SUBJECT_NAMES


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。"""

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_i_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_i_cycle_hub_checks", None))

    def test_combo_gate_borrows_helper_and_suffixes(self):
        """🔴 组合类必须借齐 helper + SUFFIXES：_gate.ConsistencyGate 不是 _impl.ConsistencyGate
        子类，主方法体内 ``self._i_cycle_subject_items`` / ``self._I_CYCLE_STRUCTURAL_SUFFIXES``
        只会在 _Impl 上解析——只借主方法 ⇒ 生产入口跑 hub 检查必 AttributeError，被 ``@_guarded``
        吞成单条 exception 条目，五科勾稽在生产路径恒不执行（tmp_i_gate/gate_rehearsal.py 实证）。"""
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for attr in ("_i_cycle_subject_items", "_I_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, attr), attr
        gate = ComboGate(SimpleNamespace())
        assert callable(gate._i_cycle_subject_items)
        assert gate._I_CYCLE_STRUCTURAL_SUFFIXES == ("底稿", "已裁剪或删除")

    def test_branches_registered(self):
        """6 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("i1", "i2", "i3", "i4", "i6"):
            spec = BRANCHES[f"i_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "i_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["i_cycle_hub_checks.exception"].kind == "exception"

    def test_old_triangle_branches_trimmed(self):
        """旧三角勾稽退役 VR-I6-01 后：方法现只出 I1/I3 两条（1/2=I1、3/4=I3 与方法重排后编号一致），
        VR-I6-01 段（旧 5/6 号分支）不存在

        （照 test_h_cycle_gate_branches.test_old_triangle_branches_trimmed 先例钉「退役段分支已删、
        保留段与方法实际产出一致」。）
        """
        from app.services.consistency_gate._branches import BRANCHES
        # 现存：1/2（VR-I1-01）+ 3/4（VR-I3-01）+ 方法级异常
        for n, kind in ((1, "missing"), (2, "exception"), (3, "missing"), (4, "exception")):
            assert f"i_cycle_triangle_reconciliation.{n}.{kind}" in BRANCHES, (n, kind)
        # VR-I6-01 段已退役：方法体已无第 5/6 号分支产出，登记表不得残留
        for n in (5, 6):
            for kind in ("missing", "exception"):
                assert f"i_cycle_triangle_reconciliation.{n}.{kind}" not in BRANCHES, (n, kind)

    @pytest.mark.asyncio
    async def test_old_triangle_produces_two_rules_matching_registry(self):
        """旧方法空库产出 2 条（I1/I3）且 branch_id 与登记表一一对应（重排编号后防漂移）"""
        from app.services.consistency_gate._branches import BRANCHES
        from app.services.consistency_gate import _impl

        class _NoDataDb:
            @asynccontextmanager
            async def _nested(self):
                yield None

            def begin_nested(self):
                return self._nested()

        async def _none(*_a, **_k):
            return None

        gate = _impl.ConsistencyGate(_NoDataDb())
        # get_wp_parsed_data 已改为模块级函数，mock 它而非实例方法
        import unittest.mock as _um
        with _um.patch("app.services.consistency_gate._i_triangle.get_wp_parsed_data", _none):
            items = await gate.check_i_cycle_triangle_reconciliation("pid", 2025)
        assert len(items) == 2
        produced = {it.branch_id for it in items}
        assert produced == {"i_cycle_triangle_reconciliation.1.missing",
                            "i_cycle_triangle_reconciliation.3.missing"}
        for b in produced:
            assert b in BRANCHES


# ---------------------------------------------------------------------------
# 仪表盘归集（tasks 4.5：不改生产代码，只加单测钉住「I1 …勾稽」归 I 循环）
# ---------------------------------------------------------------------------


class TestDashboardCycleInference:
    def test_i_subject_names_infer_i_cycle(self):
        """「I1 无形资产勾稽:i1.tb_diff」等五科目名按编码前缀归 I 循环"""
        from app.services.dashboard_aggregator_service import DashboardAggregatorService
        svc = DashboardAggregatorService.__new__(DashboardAggregatorService)
        for code, name in SUBJECT_NAMES.items():
            assert svc._infer_cycle_from_check(f"{name}:{code.lower()}.x") == "I", name

    def test_heatmap_map_has_both_i_methods(self):
        """热力图 I 循环同时列新旧两个方法（旧三角并存，VR-I6-01 已在旧方法内退役）"""
        from app.routers.qc_vr_heatmap import _CYCLE_CHECK_MAP
        assert _CYCLE_CHECK_MAP["I"] == ["check_i_cycle_triangle_reconciliation",
                                         "check_i_cycle_hub_checks"]
