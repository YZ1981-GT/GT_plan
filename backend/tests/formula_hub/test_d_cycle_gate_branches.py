# -*- coding: utf-8 -*-
"""D 循环五科目统一勾稽接入门禁（spec d-cycle-formula-second-tier-closure R3 / tasks 6）。

照 ``test_d4_consistency_gate.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（D_CYCLE_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_d_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与各科目 EXTRA_CHECK_IDS / 产出方常量逐字一致（防手误拼错）
- 真实数据通路：D5 走 ``d5_extra_checks.subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）

observe/warning 语义：白名单外不通过 ⇒ warning（同 D1/D4，仅留痕级提示）。
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._d_cycle_checks import (
    D_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_d_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（d5.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "d5.tb_diff", "ok": False, "diff": 100.0,
                            "message": "D5-1 公允价值合计期末审定 1,200.00 与试算表 1124 1,100.00 差 100.00",
                            "warn": False}], "D5")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（借贷平衡等留痕项）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "d5.check_balance", "ok": False, "diff": 1.0,
                            "message": "借贷不平", "warn": False}], "D5")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_d2_tb_gap_not_in_whitelist(self):
        """d2.tb_gap 明确不在白名单（产出方跨模块、待真库演练，tasks 6.6 裁定）"""
        assert "d2.tb_gap" not in D_CYCLE_BLOCKING_CHECK_IDS
        items = _to_items([{"check_id": "d2.tb_gap", "ok": False, "diff": -1.0, "message": "m"}], "D2")
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(D_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于没门禁
        （D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 5 条初版成员齐。"""
        assert D_CYCLE_BLOCKING_CHECK_IDS, "D_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert D_CYCLE_BLOCKING_CHECK_IDS == {
            "d3.aging_tb_diff", "d5.tb_diff", "d6.tb_diff", "d7.aging_tb_diff", "d7.detail_tb_check"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "d7.aging_tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "D7")
        assert items[0].check_name == f"{SUBJECT_NAMES['D7']}:d7.aging_tb_diff"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "d5.tb_diff", "ok": False, "diff": None, "message": "m"}], "D5")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（d5.tb_diff ⇒ D5）→ 科目码。"""
    return "D" + check_id.split(".", 1)[0][1:]
# ---------------------------------------------------------------------------
# 替身 db（照 D1/D4 版 _FakeResult / _FakeDb）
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
        from app.services.consistency_gate._d_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "D5")
        assert entries is None and reason == "本项目没有 D5 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._d_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "D5")
        assert entries is None and reason == "D5 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._d_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "D6")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._d_cycle_checks import _load_entries
        rows = [SimpleNamespace(item_id="D5-2-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="D5-x", remark=None),
                SimpleNamespace(item_id="D5-4-rows", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "D5")
        assert reason == ""
        assert entries == {"D5-2-rows": '{"a":1}', "D5-4-rows": '{"b":2}'}


# ---------------------------------------------------------------------------
# _impl.check_d_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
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
    from app.services.consistency_gate import _d_cycle_checks as mod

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
        _stub_loader(monkeypatch, {"D2": ({"D2-detail-rows": "[]"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_d_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        d3_item = by_name[SUBJECT_NAMES["D3"]]
        assert d3_item.status == "not_applicable"
        assert d3_item.branch_id == "d_cycle_hub_checks.d3.nodata"
        assert BRANCHES[d3_item.branch_id].kind == "missing"
        assert d3_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"D6": (None, "D6 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_d_cycle_hub_checks("pid", 2025)
        d6_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["D6"]))
        assert d6_item.status == "not_executed"
        assert d6_item.branch_id == "d_cycle_hub_checks.d6.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _d_cycle_checks as mod
        _stub_loader(monkeypatch, {"D7": ({"D7-2-rows": "[]"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "D7"
            return []

        monkeypatch.setattr(mod, "build_d_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_d_cycle_hub_checks("pid", 2025)
        d7_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["D7"]))
        assert d7_item.status == "not_executed"
        assert d7_item.branch_id == "d_cycle_hub_checks.d7.nodata"
        assert "宁缺勿造" in d7_item.reason

    @pytest.mark.asyncio
    async def test_all_five_subjects_aggregated(self, monkeypatch):
        """五科目循环：有产出的科目逐条追加，其余科目各给一条 .nodata"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _d_cycle_checks as mod
        _stub_loader(monkeypatch, {"D5": ({"D5-3-rows": "[]"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "d5.check_balance", "ok": True, "diff": 0.0, "message": "平衡"}], code)

        monkeypatch.setattr(mod, "build_d_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_d_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {
            SUBJECT_NAMES[c] for c in ("D2", "D3", "D6", "D7")}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + d_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_d_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "d_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"
# ---------------------------------------------------------------------------
# 真实数据通路（D5 走真 subject_checks，不 mock 产出方；故障注在下一层 _load_tb_rows）
# ---------------------------------------------------------------------------


def _d5_entries():
    """D5-2 一行：期初审定 0、本期新增 1000、期末审定 1000（``recalc_row`` 同式；类别 = 应收票据）。"""
    return {"D5-2-rows": json.dumps(
        [{"rowId": "r1", "itemName": "甲", "category": "应收票据", "priorUnadjusted": 0,
          "priorAje": 0, "priorRje": 0, "periodIncrease": 1000.0, "periodDecrease": 0,
          "entityReclass": 0, "endUnadjusted": 1000.0, "endAje": 0, "endRje": 0,
          "endAudited": 1000.0}],
        ensure_ascii=False)}


def _tb_1124(ending=1000.0):
    """推送同款试算表附注行形状（D5 = 1124 单码）。"""
    return [{"key": "D5-note-1124", "ending": ending, "ending_resolved": True, "is_total": False}]


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """公允价值合计 1000 与试算表 1124 = 900 差 100 ⇒ d5.tb_diff 产出 blocking 项"""
        from app.services.consistency_gate import _d_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_1124(900.0)))
        items = await build_d_cycle_check(_FakeDb([]), "pid", 2025, "D5", _d5_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "d5.tb_diff" in by_id
        assert by_id["d5.tb_diff"].passed is False
        assert by_id["d5.tb_diff"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """公允价值合计 = 试算表 1124 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _d_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(_tb_1124(1000.0)))
        items = await build_d_cycle_check(_FakeDb([]), "pid", 2025, "D5", _d5_entries())
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["d5.tb_diff"].passed is True

    @pytest.mark.asyncio
    async def test_tb_unavailable_not_produced(self, monkeypatch):
        """试算表不可用 ⇒ d5.tb_diff 不产出（宁缺勿造），其余勾稽照常"""
        from app.services.consistency_gate import _d_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_return(None))
        items = await build_d_cycle_check(_FakeDb([]), "pid", 2025, "D5", _d5_entries())
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "d5.tb_diff" not in ids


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
        from app.services.formula_hub.d3_aging_tb_check import CHECK_AGING_TB_DIFF
        from app.services.formula_hub.d5_extra_checks import CHECK_TB_DIFF as D5_TB_DIFF
        from app.services.formula_hub.d6_extra_checks import CHECK_TB_DIFF as D6_TB_DIFF
        from app.services.formula_hub.d7_extra_checks import CHECK_AGING_TB_DIFF as D7_AGING
        from app.services.formula_hub.d7_extra_checks import CHECK_DETAIL_TB_CHECK
        assert D_CYCLE_BLOCKING_CHECK_IDS == {
            CHECK_AGING_TB_DIFF, D5_TB_DIFF, D6_TB_DIFF, D7_AGING, CHECK_DETAIL_TB_CHECK}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是各科目产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.d3_aging_tb_check import CHECK_AGING_TB_DIFF, CHECK_AGING_TB_DIFF_PRIOR
        from app.services.formula_hub.d5_extra_checks import EXTRA_CHECK_IDS as D5_IDS
        from app.services.formula_hub.d6_extra_checks import EXTRA_CHECK_IDS as D6_IDS
        from app.services.formula_hub.d7_extra_checks import EXTRA_CHECK_IDS as D7_IDS
        d3_roster = {CHECK_AGING_TB_DIFF, CHECK_AGING_TB_DIFF_PRIOR}
        assert D_CYCLE_BLOCKING_CHECK_IDS <= (d3_roster | set(D5_IDS) | set(D6_IDS) | set(D7_IDS))
        # d2.tb_gap 不在白名单（tasks 6.6 裁定：待真库演练校准）
        assert "d2.tb_gap" not in D_CYCLE_BLOCKING_CHECK_IDS

    def test_producers_registered_for_all_five_subjects(self):
        """五科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve
        for code in SUBJECT_NAMES:
            spec = SUBJECTS[code]
            assert spec.check_producer, code
            assert callable(resolve(spec.check_producer)), code


class TestImplMethodRegistered:
    """组合壳 / 生产入口都已注册新方法（mixin 借用链完整）。"""

    def test_method_exists_on_both_classes(self):
        from app.services.consistency_gate import ConsistencyGate as ProductionGate
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        assert callable(getattr(ProductionGate, "check_d_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_d_cycle_hub_checks", None))

    def test_combo_gate_borrows_helper_and_suffixes(self):
        """🔴 组合类必须借齐 helper + SUFFIXES：_gate.ConsistencyGate 不是 _impl.ConsistencyGate
        子类，主方法体内 ``self._d_cycle_subject_items`` / ``self._D_CYCLE_STRUCTURAL_SUFFIXES``
        只会在 _Impl 上解析——只借主方法 ⇒ 生产入口跑 hub 检查必 AttributeError，被 ``@_guarded``
        吞成单条 exception 条目，五科勾稽在生产路径恒不执行（tmp_i_gate/gate_rehearsal.py 实证）。"""
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for attr in ("_d_cycle_subject_items", "_D_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, attr), attr
        from types import SimpleNamespace
        gate = ComboGate(SimpleNamespace())
        assert callable(gate._d_cycle_subject_items)
        assert gate._D_CYCLE_STRUCTURAL_SUFFIXES == ("底稿", "已裁剪或删除")

    def test_branches_registered(self):
        """6 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("d2", "d3", "d5", "d6", "d7"):
            spec = BRANCHES[f"d_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "d_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["d_cycle_hub_checks.exception"].kind == "exception"