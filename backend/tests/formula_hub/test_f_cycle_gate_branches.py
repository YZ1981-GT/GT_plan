# -*- coding: utf-8 -*-
"""F 循环四科目统一勾稽接入门禁（spec f-cycle-formula-second-tier-closure R3 / tasks 7）。

照 ``test_d_cycle_gate_branches.py`` 结构，覆盖：
- ``_to_items`` 映射：金额型白名单（F_CYCLE_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外 ⇒ warning；通过 ⇒ passed
- ``_load_entries`` 四态（无底稿 / 已裁剪 / 无响应 / 正常组装）用替身 db
- ``_impl.check_f_cycle_hub_checks`` 的四类出口（not_applicable / not_executed(未编制) /
  not_executed(空产出) / 正常产出聚合 + 方法级异常）用生产入口
- 白名单成员守卫：钉住白名单 id 与产出方常量逐字一致（防手误拼错）
- 真实数据通路：F5 走 ``f_extra_checks.f5_subject_checks`` 真函数（不 mock 产出方本身——
  故障注在被测函数下一层：只替 ``_load_tb_rows`` 与 db，产出方照常跑）

observe/warning 语义：白名单外不通过 ⇒ warning（同 D1/D4/D-cycle，仅留痕级提示）。
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services.consistency_gate._f_cycle_checks import (
    F_CYCLE_BLOCKING_CHECK_IDS,
    SUBJECT_NAMES,
    _to_items,
    build_f_cycle_check,
)


async def _async_none(*_a, **_k):
    return None


# ---------------------------------------------------------------------------
# _to_items 映射
# ---------------------------------------------------------------------------


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽（f5.tb_diff）不通过 ⇒ blocking，差异金额进 reason"""
        items = _to_items([{"check_id": "f5.tb_diff", "ok": False, "diff": 100.0,
                            "message": "F5-1 审定合计 1,200.00 与试算表 6401 1,100.00 差 100.00，须查明",
                            "warn": False}], "F5")
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].status == "failed"
        assert items[0].severity == "blocking"
        assert "100.00" in items[0].reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（借贷平衡等留痕项）不通过 ⇒ warning，不 blocking（observe 语义）"""
        items = _to_items([{"check_id": "f5.balance_check", "ok": False, "diff": 1.0,
                            "message": "借贷不平", "warn": False}], "F5")
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_cross_check_not_in_whitelist(self):
        """f4.cross_check 明确不在白名单（design §4.3 待真库演练校准，tasks 8）"""
        assert "f4.cross_check" not in F_CYCLE_BLOCKING_CHECK_IDS
        items = _to_items([{"check_id": "f4.cross_check", "ok": False, "diff": -1.0, "message": "m"}], "F4")
        assert items[0].severity == "warning"

    @pytest.mark.parametrize("check_id", sorted(F_CYCLE_BLOCKING_CHECK_IDS))
    def test_every_whitelist_id_blocks(self, check_id):
        items = _to_items([{"check_id": check_id, "ok": False, "diff": -1.0, "message": "m", "warn": False}],
                          _code_of(check_id))
        assert items[0].severity == "blocking", check_id

    def test_whitelist_not_empty(self):
        """白名单不得为空（变异反证靶）：置空后 severity 判定恒 warning、blocking 恒 0 = 永红门禁等于没门禁
        （D1 教训）；parametrize 对空集合会静默零参数通过，这里显式钉非空 + 3 条初版成员齐。"""
        assert F_CYCLE_BLOCKING_CHECK_IDS, "F_CYCLE_BLOCKING_CHECK_IDS 被置空"
        assert F_CYCLE_BLOCKING_CHECK_IDS == {"f1.tb_diff", "f3.tb_diff", "f5.tb_diff"}

    def test_check_name_format(self):
        items = _to_items([{"check_id": "f1.tb_diff", "ok": True, "diff": 0.0, "message": "一致"}], "F1")
        assert items[0].check_name == f"{SUBJECT_NAMES['F1']}:f1.tb_diff"
        assert items[0].status == "passed" and items[0].severity == "warning"

    def test_diff_none_no_amount_suffix(self):
        items = _to_items([{"check_id": "f1.tb_diff", "ok": False, "diff": None, "message": "m"}], "F1")
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason


def _code_of(check_id: str) -> str:
    """check_id 前缀（f5.tb_diff ⇒ F5）→ 科目码。"""
    prefix = check_id.split(".", 1)[0]
    return prefix[0].upper() + prefix[1:]


# ---------------------------------------------------------------------------
# 替身 db（照 D1/D4/D-cycle 版 _FakeResult / _FakeDb）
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
        from app.services.consistency_gate._f_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[]), _FakeResult(scalar=None)])
        entries, reason = await _load_entries(db, "pid", "F5")
        assert entries is None and reason == "本项目没有 F5 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        from app.services.consistency_gate._f_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[]), _FakeResult(scalar=object())])
        entries, reason = await _load_entries(db, "pid", "F5")
        assert entries is None and reason == "F5 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        from app.services.consistency_gate._f_cycle_checks import _load_entries
        db = _FakeDb([_FakeResult(rows=[("wp-uuid", "F4")]), _FakeResult(rows=[])])
        entries, reason = await _load_entries(db, "pid", "F4")
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        from app.services.consistency_gate._f_cycle_checks import _load_entries
        rows = [SimpleNamespace(item_id="F5-1-adj-tb-6401", remark="1000"),
                SimpleNamespace(item_id="F5-x", remark=None),
                SimpleNamespace(item_id="F5-4-rows", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(rows=[("wp-uuid", "F5")]), _FakeResult(rows=rows)])
        entries, reason = await _load_entries(db, "pid", "F5")
        assert reason == ""
        assert entries == {"F5-1-adj-tb-6401": "1000", "F5-4-rows": '{"b":2}'}


# ---------------------------------------------------------------------------
# _impl.check_f_cycle_hub_checks 的四类出口（生产入口 + @_guarded 保存点）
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
    from app.services.consistency_gate import _f_cycle_checks as mod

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
        _stub_loader(monkeypatch, {"F1": ({"F1-adj-trial-balance-amount": "100"}, "")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_f_cycle_hub_checks("pid", 2025)
        by_name = {it.check_name.split(":")[0]: it for it in items}
        f3_item = by_name[SUBJECT_NAMES["F3"]]
        assert f3_item.status == "not_applicable"
        assert f3_item.branch_id == "f_cycle_hub_checks.f3.nodata"
        assert BRANCHES[f3_item.branch_id].kind == "missing"
        assert f3_item.severity == "warning"

    @pytest.mark.asyncio
    async def test_not_executed_when_unprepared(self, monkeypatch):
        """「未编制」= 数据缺失 ⇒ not_executed + 同科目 .nodata 分支"""
        from app.services.consistency_gate import _impl
        _stub_loader(monkeypatch, {"F4": (None, "F4 底稿还没有任何核对表响应（未编制）")})

        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_f_cycle_hub_checks("pid", 2025)
        f4_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["F4"]))
        assert f4_item.status == "not_executed"
        assert f4_item.branch_id == "f_cycle_hub_checks.f4.nodata"

    @pytest.mark.asyncio
    async def test_not_executed_when_empty_produce(self, monkeypatch):
        """勾稽空产出（两侧数据均不足）⇒ not_executed（宁缺勿造）"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _f_cycle_checks as mod
        _stub_loader(monkeypatch, {"F5": ({"F5-4-rows": "[]"}, "")})

        async def _empty_build(db, pid, year, code, entries):
            assert code == "F5"
            return []

        monkeypatch.setattr(mod, "build_f_cycle_check", _empty_build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_f_cycle_hub_checks("pid", 2025)
        f5_item = next(it for it in items if it.check_name.startswith(SUBJECT_NAMES["F5"]))
        assert f5_item.status == "not_executed"
        assert f5_item.branch_id == "f_cycle_hub_checks.f5.nodata"
        assert "宁缺勿造" in f5_item.reason

    @pytest.mark.asyncio
    async def test_all_four_subjects_aggregated(self, monkeypatch):
        """四科目循环：有产出的科目逐条追加，其余科目各给一条 .nodata"""
        from app.services.consistency_gate import _impl
        from app.services.consistency_gate import _f_cycle_checks as mod
        _stub_loader(monkeypatch, {"F5": ({"F5-1-adj-tb-6401": "1000"}, "")})

        async def _build(db, pid, year, code, entries):
            return _to_items([{"check_id": "f5.balance_check", "ok": True, "diff": 0.0, "message": "平衡"}], code)

        monkeypatch.setattr(mod, "build_f_cycle_check", _build)
        gate = _impl.ConsistencyGate(_SavepointDb())
        items = await gate.check_f_cycle_hub_checks("pid", 2025)
        assert sum(1 for it in items if it.status == "passed") == 1
        nodata = [it for it in items if it.status in ("not_applicable", "not_executed")]
        assert {it.check_name.split(":")[0] for it in nodata} == {
            SUBJECT_NAMES[c] for c in ("F1", "F3", "F4")}

    @pytest.mark.asyncio
    async def test_exception_via_guarded_savepoint(self):
        """方法级异常经 @_guarded 保存点出口 ⇒ error + f_cycle_hub_checks.exception（不冒充数据不完整）"""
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
        items = await gate.check_f_cycle_hub_checks("pid", 2025)
        assert isinstance(items, list) and len(items) == 1
        assert items[0].status == "error"
        assert items[0].branch_id == "f_cycle_hub_checks.exception"
        assert BRANCHES[items[0].branch_id].kind == "exception"


# ---------------------------------------------------------------------------
# 真实数据通路（F5 走真 f5_subject_checks，不 mock 产出方；故障注在下一层 _load_tb_rows）
# ---------------------------------------------------------------------------


def _f5_entries(tb_current=901500.0, tb_prior=850000.0):
    """F5-1 审定表两区各一行 + TB 标量条目（``_f5_grand_totals`` 同式）。"""
    return {
        "F5-1-adj-main-rows": json.dumps(
            [{"rowKey": "r1", "currentUnadjusted": 901500.0, "currentAje": 0, "currentRje": 0,
              "priorUnadjusted": 850000.0, "priorAje": 0, "priorRje": 0}], ensure_ascii=False),
        "F5-1-adj-tb-6401": str(tb_current),
        "F5-1-adj-tb-6401-prior": str(tb_prior),
    }


class TestRealDataPath:
    @pytest.mark.asyncio
    async def test_blocking_when_tb_differs(self, monkeypatch):
        """审定合计 901500 与试算表 6401 = 900000 差 1500 ⇒ f5.tb_diff 产出 blocking 项"""
        from app.services.consistency_gate import _f_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_f_cycle_check(_FakeDb([]), "pid", 2025, "F5", _f5_entries(tb_current=900000.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert "f5.tb_diff" in by_id
        assert by_id["f5.tb_diff"].passed is False
        assert by_id["f5.tb_diff"].severity == "blocking"

    @pytest.mark.asyncio
    async def test_passed_when_reconciled(self, monkeypatch):
        """审定合计 = 试算表 6401 ⇒ 白名单项 passed"""
        from app.services.consistency_gate import _f_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        items = await build_f_cycle_check(_FakeDb([]), "pid", 2025, "F5", _f5_entries(tb_current=901500.0))
        by_id = {it.check_name.rsplit(":", 1)[1]: it for it in items}
        assert by_id["f5.tb_diff"].passed is True

    @pytest.mark.asyncio
    async def test_tb_missing_not_produced(self, monkeypatch):
        """TB 条目缺 ⇒ f5.tb_diff 不产出（宁缺勿造），其余勾稽照常"""
        from app.services.consistency_gate import _f_cycle_checks as mod
        monkeypatch.setattr(mod, "_load_tb_rows", _async_none)
        entries = _f5_entries()
        del entries["F5-1-adj-tb-6401"]
        items = await build_f_cycle_check(_FakeDb([]), "pid", 2025, "F5", entries)
        ids = {it.check_name.rsplit(":", 1)[1] for it in items}
        assert "f5.tb_diff" not in ids


# ---------------------------------------------------------------------------
# 白名单成员守卫（钉产出方常量）
# ---------------------------------------------------------------------------


class TestWhitelistMembershipGuard:
    def test_ids_match_producer_constants(self):
        """3 条白名单 id 与生产产出方常量逐字一致（产出方改 id ⇒ 这里红）"""
        from app.services.formula_hub.f_extra_checks import (
            CHECK_F1_TB_DIFF, CHECK_F3_TB_DIFF, CHECK_F5_TB_DIFF,
        )
        assert F_CYCLE_BLOCKING_CHECK_IDS == {CHECK_F1_TB_DIFF, CHECK_F3_TB_DIFF, CHECK_F5_TB_DIFF}

    def test_ids_are_subset_of_producer_rosters(self):
        """白名单是产出全集 EXTRA_CHECK_IDS 的真子集（防手误拼错 / 拼到别科）"""
        from app.services.formula_hub.f_extra_checks import EXTRA_CHECK_IDS
        assert F_CYCLE_BLOCKING_CHECK_IDS < set(EXTRA_CHECK_IDS)
        # f4.cross_check 不在白名单（tasks 8 真库演练校准后再议）
        assert "f4.cross_check" not in F_CYCLE_BLOCKING_CHECK_IDS

    def test_producers_registered_for_all_four_subjects(self):
        """四科目 check_producer 全部登记在 formula_subjects.SUBJECTS（登记路径可 resolve）"""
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
        assert callable(getattr(ProductionGate, "check_f_cycle_hub_checks", None))
        assert callable(getattr(ComboGate, "check_f_cycle_hub_checks", None))

    def test_combo_gate_borrows_helper_and_suffixes(self):
        """🔴 组合类必须借齐 helper + SUFFIXES：_gate.ConsistencyGate 不是 _impl.ConsistencyGate
        子类，主方法体内的 ``self._f_cycle_subject_items`` / ``self._F_CYCLE_STRUCTURAL_SUFFIXES``
        只会在 _Impl 上解析——只借主方法 ⇒ 生产入口跑 hub 检查必 AttributeError，被 ``@_guarded``
        吞成单条 exception 条目，四科勾稽在生产路径恒不执行（tmp_i_gate/gate_rehearsal.py 实证）。"""
        from app.services.consistency_gate._gate import ConsistencyGate as ComboGate
        for attr in ("_f_cycle_subject_items", "_F_CYCLE_STRUCTURAL_SUFFIXES"):
            assert hasattr(ComboGate, attr), attr
        from types import SimpleNamespace
        gate = ComboGate(SimpleNamespace())
        assert callable(gate._f_cycle_subject_items)
        assert gate._F_CYCLE_STRUCTURAL_SUFFIXES == ("底稿", "已裁剪或删除")

    def test_branches_registered(self):
        """5 条新分支键全部登记且 kind 正确"""
        from app.services.consistency_gate._branches import BRANCHES
        for code in ("f1", "f3", "f4", "f5"):
            spec = BRANCHES[f"f_cycle_hub_checks.{code}.nodata"]
            assert spec.check == "f_cycle_hub_checks" and spec.kind == "missing"
        assert BRANCHES["f_cycle_hub_checks.exception"].kind == "exception"


@pytest.mark.asyncio
async def test_load_entries_merges_sibling_then_main_with_main_precedence():
    from app.services.consistency_gate._f_cycle_checks import _load_entries

    child = [SimpleNamespace(item_id="F5-1-adj-main-rows", remark='[{"rowKey":"child"}]'),
             SimpleNamespace(item_id="shared", remark="child")]
    main = [SimpleNamespace(item_id="F5-1-tb-amount", remark="900"),
            SimpleNamespace(item_id="shared", remark="main")]
    db = _FakeDb([
        _FakeResult(rows=[("child-wp", "F5-1"), ("main-wp", "F5")]),
        _FakeResult(rows=child),
        _FakeResult(rows=main),
    ])
    entries, reason = await _load_entries(db, "pid", "F5")
    assert reason == ""
    assert entries["F5-1-adj-main-rows"] == '[{"rowKey":"child"}]'
    assert entries["F5-1-tb-amount"] == "900"
    assert entries["shared"] == "main"
