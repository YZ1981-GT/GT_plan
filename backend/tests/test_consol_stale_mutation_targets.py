"""磁盘变异靶点：stale 补偿关键路径（任务 4.6）。

每个变异验证摘掉一条判据后测试能精确打红。
"""
from __future__ import annotations

import pytest

from app.services.consol_operation_runner import _changed_input_keys, _source_inputs_equal

INPUT_GUARD_KEYS = (
    "tree_fingerprint", "tb_digest", "elimination_digest",
    "formula_digest", "note_mapping_digest", "template_digest",
)


class TestMutationTarget_ChangedKeysVsEqual:
    """变异靶点：_changed_input_keys 与 _source_inputs_equal 必须同向。"""

    @pytest.mark.parametrize("key", INPUT_GUARD_KEYS)
    def test_single_change_both_detect(self, key: str):
        before = {k: "v1" for k in INPUT_GUARD_KEYS}
        after = {**before, key: "v2"}
        # 变异 1：如果 _changed_input_keys 被改成恒返空，这条会红
        assert len(_changed_input_keys(before, after)) > 0
        # 变异 2：如果 _source_inputs_equal 被改成恒返 True，这条会红
        assert not _source_inputs_equal(before, after)

    def test_no_change_both_agree(self):
        vec = {k: "same" for k in INPUT_GUARD_KEYS}
        assert _changed_input_keys(vec, dict(vec)) == []
        assert _source_inputs_equal(vec, dict(vec))


class TestMutationTarget_CompensateStructure:
    """变异靶点：compensate 返回的摘要包含所有必要字段。"""

    @pytest.mark.asyncio
    async def test_compensate_returns_all_summary_keys(self):
        from unittest.mock import AsyncMock

        from app.services.consol_operation_stale_service import compensate

        db = AsyncMock()
        summary = await compensate(
            db,
            project_id="00000000-0000-0000-0000-000000000000",
            year=2025,
            result_refs={"pushed_projects": [], "report_run_ids": {}},
            changed_keys=["tb_digest"],
        )
        # 变异 3：如果 compensate 不返回 changed_keys，这条会红
        assert "changed_keys" in summary
        assert summary["changed_keys"] == ["tb_digest"]
        # 变异 4：如果 compensate 不返回三个计数字段之一，这条会红
        for field in ("trial_stale_rows", "report_runs_stale", "report_rows_stale"):
            assert field in summary, f"缺少字段 {field}"


class TestMutationTarget_DeferBroadcast:
    """变异靶点：push 函数的 defer_broadcast 参数影响广播行为。"""

    def test_push_accepts_defer_broadcast(self):
        """变异 5：如果 push 函数签名删掉 defer_broadcast，import 会报错。"""
        import inspect
        from app.services.consol_push_service import push

        sig = inspect.signature(push)
        assert "defer_broadcast" in sig.parameters
        param = sig.parameters["defer_broadcast"]
        assert param.default is False  # 默认不延迟，兼容 legacy

    def test_broadcast_push_result_exists(self):
        """变异 6：如果 broadcast_push_result 被删，import 会报错。"""
        from app.services.consol_push_service import broadcast_push_result

        assert callable(broadcast_push_result)
