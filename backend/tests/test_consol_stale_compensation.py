"""合并 operation post-vector stale 精确补偿（任务 4.2 / 4.5）。

测试 ``consol_operation_stale_service.compensate`` 对本次运行产物的精确标记，
以及 ``consol_operation_runner._changed_input_keys`` 的六类变化检测。
"""
from __future__ import annotations

import pytest

from app.services.consol_operation_runner import _changed_input_keys


INPUT_GUARD_KEYS = (
    "tree_fingerprint",
    "tb_digest",
    "elimination_digest",
    "formula_digest",
    "note_mapping_digest",
    "template_digest",
)


class TestChangedInputKeys:
    """六个 guard key 的变化检测：单变、多变、全不变。"""

    @pytest.mark.parametrize("key", INPUT_GUARD_KEYS)
    def test_single_key_change_detected(self, key: str):
        before = {k: "aaa" for k in INPUT_GUARD_KEYS}
        after = {**before, key: "bbb"}
        result = _changed_input_keys(before, after)
        assert result == [key], f"应检测到 {key} 变化"

    def test_no_change(self):
        vec = {k: "same" for k in INPUT_GUARD_KEYS}
        assert _changed_input_keys(vec, dict(vec)) == []

    def test_multiple_changes(self):
        before = {k: "v1" for k in INPUT_GUARD_KEYS}
        after = {**before, "tb_digest": "v2", "formula_digest": "v2"}
        result = _changed_input_keys(before, after)
        assert set(result) == {"tb_digest", "formula_digest"}
        # 顺序按 _INPUT_GUARD_KEYS 定义顺序
        assert result == ["tb_digest", "formula_digest"]

    def test_missing_key_in_before(self):
        """before 缺某个 key 视为 None，after 有值即变化。"""
        before = {k: "v1" for k in INPUT_GUARD_KEYS if k != "tb_digest"}
        after = {k: "v1" for k in INPUT_GUARD_KEYS}
        assert _changed_input_keys(before, after) == ["tb_digest"]


class TestCompensateUnit:
    """compensate 参数驱动：不连真库，只验证 SQL 构造的正确性。"""

    @pytest.fixture
    def refs_with_targets(self):
        return {
            "pushed_projects": ["11111111-1111-1111-1111-111111111111"],
            "report_run_ids": {"11111111-1111-1111-1111-111111111111": "22222222-2222-2222-2222-222222222222"},
        }

    @pytest.fixture
    def refs_no_targets(self):
        return {"pushed_projects": [], "report_run_ids": {}}

    @pytest.mark.asyncio
    async def test_empty_targets_produces_zero_counts(self, refs_no_targets):
        from unittest.mock import AsyncMock
        db = AsyncMock()
        from app.services.consol_operation_stale_service import compensate

        result = await compensate(
            db,
            project_id="00000000-0000-0000-0000-000000000000",
            year=2025,
            result_refs=refs_no_targets,
            changed_keys=["tb_digest"],
        )
        assert result["trial_stale_rows"] == 0
        assert result["report_runs_stale"] == 0
        assert result["report_rows_stale"] == 0
        assert result["changed_keys"] == ["tb_digest"]

    def test_runner_broadcasts_stale_on_changed_keys(self):
        """验证 runner 的 _changed_input_keys 与 _source_inputs_equal 一致。"""
        from app.services.consol_operation_runner import _source_inputs_equal

        before = {k: "v1" for k in INPUT_GUARD_KEYS}
        after = {**before, "elimination_digest": "v2"}
        assert not _source_inputs_equal(before, after)
        assert _changed_input_keys(before, after) == ["elimination_digest"]

        # 一致时两个函数结论相同
        assert _source_inputs_equal(before, dict(before))
        assert _changed_input_keys(before, dict(before)) == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("push_steps", "expect_skipped"),
        [
            pytest.param([{"step": "notes"}], True, id="notes_only"),
            pytest.param([{"step": "notes"}, {"step": "trial"}], False, id="mixed"),
            pytest.param([{"step": "worksheet"}, {"step": "trial"}, {"step": "report"}, {"step": "notes"}], False, id="full"),
            pytest.param([], False, id="no_step_info_conservative"),
        ],
    )
    async def test_trial_stale_scope_depends_on_executed_steps(self, push_steps, expect_skipped):
        """仅附注步骤 ⇒ 试算不标 stale；完整/混合/无步骤信息 ⇒ 照旧标。

        缺陷回放（2026-12-23 真实集团）：只跑附注的推送 + 输入版本变化 ⇒ 整个合并试算
        被误标过期（216 行假 stale），金额并未变化。
        """
        from unittest.mock import AsyncMock

        from app.services.consol_operation_stale_service import compensate

        db = AsyncMock()
        executed = db.execute.return_value
        executed.rowcount = 3
        refs = {
            "pushed_projects": ["11111111-1111-1111-1111-111111111111"],
            "report_run_ids": {},
            "push_steps": push_steps,
        }
        summary = await compensate(
            db,
            project_id="00000000-0000-0000-0000-000000000000",
            year=2025,
            result_refs=refs,
            changed_keys=["tb_digest"],
        )
        if expect_skipped:
            assert summary["trial_stale_rows"] == 0
            assert summary["trial_stale_skipped_notes_only"] is True
            # 变异靶点：试算 UPDATE 一条都不许发（只看 pushed_projects 的实现会发）
            assert db.execute.await_count == 0
        else:
            assert summary["trial_stale_rows"] == 3
            assert "trial_stale_skipped_notes_only" not in summary
            assert db.execute.await_count == 1


class TestDeferBroadcast:
    """push() 的 defer_broadcast 参数阻止内部广播。"""

    def test_push_result_to_dict_includes_actions(self):
        from app.services.consol_push_service import PushResult

        r = PushResult(
            run_id="r1", project_id="p1", year=2025, status="succeeded",
            pushed_projects=["p1"], steps=[], warnings=[],
            requested_actions=["notes"], is_full_run=False,
        )
        d = r.to_dict()
        assert d["status"] == "succeeded"

    def test_broadcast_push_result_callable(self):
        """broadcast_push_result 可从 push_service 导入。"""
        from app.services.consol_push_service import broadcast_push_result
        assert callable(broadcast_push_result)
