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
        *(SimpleNamespace(action="skipped", reason=f"国企模板不写上市版披露表 {i}") for i in range(5)),
        SimpleNamespace(action="skipped", reason="银行存款明细尚未建立", rule_id="D1.cash"),
        SimpleNamespace(action="unchanged", reason=None),
    ]
    summary = {"written_count": 3, "unchanged_count": 1, "kept_count": 0, "skipped_count": 8,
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
    assert out["written"] == 3 and out["unchanged"] == 1 and out["skipped"] == 8 and out["note_sections"] == 1
    assert out["review_reasons"] == [
        {"category": "config", "reason": "附注尚未生成「八、9」章节", "count": 2},
        {"category": "data", "reason": "银行存款明细尚未建立", "count": 1},
    ]
    review = out["skip_review"]
    assert [(r["category"], r["count"], r["rules"]) for r in review] == [
        ("config", 2, []), ("data", 1, ["D1.cash"]),
    ]
    assert review[0]["wp_codes"] == [] and review[0]["missing_year"] is None
    assert review[1]["wp_codes"] == ["D1"] and review[1]["targets"] == []
    assert out["top_skip_reasons"][0] == {"reason": "附注尚未生成「八、9」章节", "count": 2}


@pytest.mark.asyncio
async def test_push_step_skip_review_has_structured_targets(monkeypatch):
    """跳过原因带底稿编码、附注章节/表名和缺失年度，供前端精准定位。"""
    from app.services.formula_push import engine as push_engine

    db = SimpleNamespace(commit=AsyncMock())
    items = [
        SimpleNamespace(action="skipped", rule_id="D4.note.main",
                        reason="附注「营业收入、营业成本」表中没有「其他业务」行（损益类上期发生额取上年试算表：本项目没有 2024 年试算表，没有上年项目）"),
    ]
    summary = {"written_count": 0, "unchanged_count": 0, "kept_count": 0, "skipped_count": 1,
               "note_sections": [], "warnings": []}

    async def fake_run_and_commit(db_, **kwargs):
        return SimpleNamespace(summary=lambda: summary, items=items)

    async def fake_seed(db_, pid, codes, *, year=None):
        return []

    monkeypatch.setattr(push_engine, "run_and_commit", fake_run_and_commit)
    monkeypatch.setattr("app.services.workpaper_detail_auto_seed.seed_empty_details", fake_seed)
    out = await ChainOrchestrator()._execute_step(db, uuid4(), 2025, ChainStep.PUSH_FORMULAS)

    row = out["skip_review"][0]
    assert row["wp_codes"] == ["D4"] and row["missing_year"] == 2024
    assert row["targets"][0]["rule_id"] == "D4.note.main"
    assert row["targets"][0]["wp_code"] == "D4"
    assert row["targets"][0]["sections"] and any("营业收入" in t for t in row["targets"][0]["tables"])


@pytest.mark.asyncio
async def test_push_step_receipt_covers_conflict_and_blocked(monkeypatch):
    """skipped_count = skipped + conflict + blocked；回执分类合计必须与之一致，冲突/拒写可解释。"""
    from app.services.formula_push import engine as push_engine

    db = SimpleNamespace(commit=AsyncMock())
    items = [
        SimpleNamespace(action="skipped", reason="国企模板没有按组合明细表，不写上市版组合明细"),
        SimpleNamespace(action="skipped", reason="附注「其他应收款」表中没有「应收股利」行（取数为 0，按实际内容出行，不补空行）"),
        SimpleNamespace(action="skipped", reason="本项目没有 2024 年试算表，没有上年项目"),
        SimpleNamespace(action="conflict", reason="并发修改：条目「a」在推送期间被保存，本底稿本次未写入"),
        SimpleNamespace(action="blocked", reason="写入归属矩阵没有这一格，按未登记拒写"),
        SimpleNamespace(action="write", reason=None),
        SimpleNamespace(action="unchanged", reason=None),
    ]
    summary = {"written_count": 1, "unchanged_count": 1, "kept_count": 0, "skipped_count": 5,
               "note_sections": [], "warnings": []}

    async def fake_run_and_commit(db_, **kwargs):
        return SimpleNamespace(summary=lambda: summary, items=items)

    async def fake_seed(db_, pid, codes, *, year=None):
        return []

    monkeypatch.setattr(push_engine, "run_and_commit", fake_run_and_commit)
    monkeypatch.setattr("app.services.workpaper_detail_auto_seed.seed_empty_details", fake_seed)
    out = await ChainOrchestrator()._execute_step(db, uuid4(), 2025, ChainStep.PUSH_FORMULAS)

    assert out["skipped"] == 5
    assert sum(out["skip_categories"].values()) == out["skipped"]
    assert out["skip_categories"] == {"design": 2, "data": 1, "conflict": 1, "blocked": 1}
    assert {row["category"] for row in out["review_reasons"]} == {"data", "conflict", "blocked"}
    assert all(row["category"] != "design" for row in out["review_reasons"])
    # Top 原因也来自同一批 skip-like 项
    assert sum(row["count"] for row in out["top_skip_reasons"]) == 5
