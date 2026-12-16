# -*- coding: utf-8 -*-
"""D1 应收票据勾稽接入门禁（spec d1-checks-consistency-gate 任务 1.2）。

覆盖：
- ``_to_items`` 映射：金额型白名单（D1_BLOCKING_CHECK_IDS）不通过 ⇒ blocking；白名单外不通过 ⇒ warning；通过 ⇒ passed
- 白名单成员守卫：钉住「白名单 4 条 id 确实在生产 subject_checks 产出全集里」（防手误拼错 id）
- ``load_d1_gate_inputs`` / ``build_d1_check`` 的分支（无底稿 / 无响应 / 空产出）用替身 db
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.consistency_gate._d1_checks import (
    D1_BLOCKING_CHECK_IDS,
    D1_CHECK_NAME,
    _to_items,
    build_d1_check,
    load_d1_gate_inputs,
)


async def _async_none():
    return None


class TestToItems:
    def test_whitelist_fail_is_blocking(self):
        """白名单金额型勾稽不通过 ⇒ blocking（用户拍板判据，不依赖 warn）"""
        items = _to_items([{"check_id": "d1.provision_gap", "ok": False, "diff": -3560000.0,
                            "message": "审定表坏账准备期末与 D1-4 不一致"}])
        assert len(items) == 1
        assert items[0].passed is False
        assert items[0].severity == "blocking"
        assert "-3,560,000.00" in items[0].reason  # 差异金额进 reason

    def test_non_whitelist_fail_is_warning(self):
        """白名单外（C 类留痕项）不通过 ⇒ warning，不 blocking"""
        items = _to_items([{"check_id": "d1.ecl_vs_d1_4", "ok": False, "diff": -3560000.0,
                            "message": "ECL 与 D1-4 不一致", "warn": False}])
        assert items[0].status == "failed"
        assert items[0].severity == "warning"

    def test_warn_flag_ignored_for_whitelist(self):
        """白名单项即便产出带 warn=False 也 blocking（判据只看白名单）"""
        items = _to_items([{"check_id": "d1.tb_check_current", "ok": False, "diff": -1.0,
                            "message": "m", "warn": False}])
        assert items[0].severity == "blocking"

    def test_whitelist_id_shape_and_diff_none(self):
        """白名单项 diff=None 也 blocking；非白名单项 diff=None 不带差异金额"""
        items = _to_items([{"check_id": "d1.tb_check_prior", "ok": False, "diff": None, "message": "m"}])
        assert items[0].severity == "blocking"
        assert "差异" not in items[0].reason  # diff=None 不带差异金额
        items2 = _to_items([{"check_id": "d1.ecl_vs_d1_4", "ok": False, "diff": None, "message": "m"}])
        assert items2[0].severity == "warning"

    def test_check_name_format(self):
        items = _to_items([{"check_id": "d1.provision_gap", "ok": False, "diff": -1.0, "message": "m"}])
        assert items[0].check_name == f"{D1_CHECK_NAME}:d1.provision_gap"

    def test_passed_items(self):
        items = _to_items([
            {"check_id": "d1.a", "ok": True, "diff": 0.0, "message": "一致"},
            {"check_id": "d1.b", "ok": True, "diff": None, "message": "一致", "warn": False},
        ])
        assert all(it.status == "passed" and it.passed for it in items)
        assert items[0].severity == "warning"  # 通过项 severity 不影响判定，保持 warning
        assert items[1].severity == "warning"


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


class TestLoadD1GateInputs:
    @pytest.mark.asyncio
    async def test_no_wp_index(self):
        db = _FakeDb([_FakeResult(scalar=None)])
        entries, reason = await load_d1_gate_inputs(db, "pid", 2025)
        assert entries is None and reason == "本项目没有 D1 底稿"

    @pytest.mark.asyncio
    async def test_wp_trimmed(self):
        # 第一次查 wp_index 命中，第二次查 working_paper 无未删行
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar=None)])
        entries, reason = await load_d1_gate_inputs(db, "pid", 2025)
        assert entries is None and reason == "D1 底稿已裁剪或删除"

    @pytest.mark.asyncio
    async def test_no_responses(self):
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=[])])
        entries, reason = await load_d1_gate_inputs(db, "pid", 2025)
        assert entries is None and "未编制" in reason

    @pytest.mark.asyncio
    async def test_entries_assembled(self):
        rows = [SimpleNamespace(item_id="D1-adj-rows", remark='{"a":1}'),
                SimpleNamespace(item_id="D1-x", remark=None),
                SimpleNamespace(item_id="D1-y", remark='{"b":2}')]
        db = _FakeDb([_FakeResult(scalar=object()), _FakeResult(scalar="wp-uuid"), _FakeResult(rows=rows)])
        entries, reason = await load_d1_gate_inputs(db, "pid", 2025)
        assert reason == ""
        assert entries == {"D1-adj-rows": '{"a":1}', "D1-y": '{"b":2}'}  # remark=None 不进


class TestBuildD1Check:
    @pytest.mark.asyncio
    async def test_empty_results_becomes_empty_list(self, monkeypatch):
        """subject_checks 空产出 ⇒ 返回空列表（_impl 转 not_executed）"""
        import app.services.formula_hub.d1_disclosure_extract as ext
        from app.services.consistency_gate import _d1_checks as mod
        monkeypatch.setattr(ext, "subject_checks", lambda entries, tb_rows: [])
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_none())
        items = await build_d1_check(_FakeDb([]), "pid", 2025, {"D1-adj-rows": "{}"})
        assert items == []

    @pytest.mark.asyncio
    async def test_results_mapped(self, monkeypatch):
        import app.services.formula_hub.d1_disclosure_extract as ext
        from app.services.consistency_gate import _d1_checks as mod
        monkeypatch.setattr(ext, "subject_checks", lambda entries, tb_rows: [
            {"check_id": "d1.provision_gap", "ok": False, "diff": -1.0, "message": "不一致"},
        ])
        monkeypatch.setattr(mod, "_load_tb_rows", lambda *a, **k: _async_none())
        items = await build_d1_check(_FakeDb([]), "pid", 2025, {"D1-adj-rows": "{}"})
        assert len(items) == 1 and items[0].severity == "blocking"


class TestWhitelistMembershipGuard:
    """白名单成员守卫：D1_BLOCKING_CHECK_IDS ⊆ subject_checks 产出全集（防手误拼错 id）。"""

    def test_whitelist_ids_exist_in_producer_constants(self):
        """4 条白名单 id 与生产产出方常量逐字一致（产出方改 id/常量 ⇒ 这里红）"""
        import app.services.formula_hub.d1_disclosure_extract as ext
        producer_ids = {
            ext.CHECK_GROSS_VS_D1_2, ext.CHECK_TB_CURRENT, ext.CHECK_TB_PRIOR,
            ext.CHECK_NOTE_TYPE, ext.CHECK_ECL, ext.CHECK_SAMPLING,
            ext.CHECK_REVERSAL, ext.CHECK_WRITEOFF_PROVISION,
        }
        # disclosure_checks 侧的常量（钉住拼写；产出方改常量 ⇒ 这里红）
        producer_ids |= {ext.CHECK_PROVISION_GAP, ext.CHECK_PRIOR_ADJUSTMENT}
        missing = D1_BLOCKING_CHECK_IDS - producer_ids
        assert not missing, f"白名单 id 不在产出方常量全集: {missing}"
        assert all(i.startswith("d1.") for i in D1_BLOCKING_CHECK_IDS)

    def test_quiet_still_warn_false(self):
        """C 类（_quiet 产出）仍一律 warn=False：白名单项虽不看 warn，但白名单外的降级依据是 warn 语义不变"""
        import app.services.formula_hub.d1_disclosure_extract as ext
        sample = ext._quiet("d1.x", True, 0.0, "m")
        assert sample["warn"] is False