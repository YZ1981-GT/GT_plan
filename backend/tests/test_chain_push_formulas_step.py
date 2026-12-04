"""一键生成链路的「公式推送」步（生成底稿 / 附注只建结构，数要靠推送写入；原链路没有这一步）。"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.chain_orchestrator import DEPENDENCIES, STEP_ORDER, ChainOrchestrator, ChainStep


def test_push_runs_after_notes_and_is_part_of_full_chain():
    assert STEP_ORDER[-1] == ChainStep.PUSH_FORMULAS
    assert STEP_ORDER.index(ChainStep.GENERATE_NOTES) < STEP_ORDER.index(ChainStep.PUSH_FORMULAS)
    assert ChainOrchestrator()._resolve_steps(None)[-1] == ChainStep.PUSH_FORMULAS
    # 只请求推送：自动补重算试算表，不强行补生成底稿 / 附注
    assert ChainOrchestrator()._resolve_steps([ChainStep.PUSH_FORMULAS]) == [ChainStep.RECALC_TB, ChainStep.PUSH_FORMULAS]
    assert DEPENDENCIES[ChainStep.PUSH_FORMULAS] == [ChainStep.RECALC_TB]


@pytest.mark.asyncio
async def test_push_step_commits_previous_steps_then_runs_full_push(monkeypatch):
    from app.services.formula_push import engine as push_engine

    calls: list[str] = []
    db = SimpleNamespace(commit=AsyncMock(side_effect=lambda: calls.append("commit")))

    items = [
        SimpleNamespace(action="skipped", reason="附注尚未生成「八、9」章节"),
        SimpleNamespace(action="skipped", reason="附注尚未生成「八、9」章节"),
        SimpleNamespace(action="skipped", reason="银行存款明细尚未建立"),
        SimpleNamespace(action="unchanged", reason=None),
    ]
    summary = {"written_count": 3, "unchanged_count": 1, "kept_count": 0, "skipped_count": 3,
               "note_sections": ["八、9"], "warnings": []}

    async def fake_run_and_commit(db_, **kwargs):
        calls.append("push")
        assert kwargs["trigger"] == push_engine.MANUAL
        assert "codes" not in kwargs or kwargs["codes"] is None  # 全量
        return SimpleNamespace(summary=lambda: summary, items=items)

    async def fake_seed(db_, pid, codes, *, year=None):
        calls.append("seed")
        assert {"K1", "F1", "E1"} <= set(codes)  # 推送接入清单里的码都交给明细播种（它认 K1 / F1 / E1）
        assert year == 2025
        return [{"wp_code": "K1", "status": "seeded"}]

    monkeypatch.setattr(push_engine, "run_and_commit", fake_run_and_commit)
    monkeypatch.setattr("app.services.workpaper_detail_auto_seed.seed_empty_details", fake_seed)
    out = await ChainOrchestrator()._execute_step(db, uuid4(), 2025, ChainStep.PUSH_FORMULAS)

    # 先提交前面各步（推送失败回滚不连带丢掉试算表 / 底稿 / 附注），再播种空明细（不开底稿也有明细可推），最后推送
    assert calls == ["commit", "seed", "push"]
    assert out["detail_seed"] == [{"wp_code": "K1", "status": "seeded"}]
    assert out["written"] == 3 and out["unchanged"] == 1 and out["skipped"] == 3 and out["note_sections"] == 1
    assert out["top_skip_reasons"][0] == {"reason": "附注尚未生成「八、9」章节", "count": 2}
