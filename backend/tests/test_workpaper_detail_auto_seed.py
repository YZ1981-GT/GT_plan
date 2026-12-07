"""附注刷新补做 K1-2 / F1-2 明细自动归集（workpaper_detail_auto_seed）。

浏览器打开底稿时 ``useK1DetailAutoSeed`` / ``useF1DetailAutoSeed`` 把空明细从辅助余额表归集落库；
附注刷新（含公式管理触发的离屏刷新）不开底稿 ⇒ 必须在取数 prepare 阶段补同一步，否则附注账龄 / 前五名恒空。
"""
from __future__ import annotations

import json
import uuid

import pytest

from app.services import note_workpaper_pull_service as pull
from app.services import workpaper_detail_auto_seed as seed

PID = uuid.uuid4()


# ── 判空口径与前端逐条一致 ──────────────────────────────────────────────

@pytest.mark.parametrize("remark, empty", [
    (None, True), ("", True), ("[]", True), ("{not json", True), (json.dumps({"a": 1}), True),
    (json.dumps([{"id": "1"}]), False),
])
def test_k1_empty_predicate_matches_frontend(remark, empty):
    # useK1DetailAutoSeed.shouldAutoSeedK1Detail：坏 JSON / 非数组都算空（宁可尝试归集）
    assert seed.k1_detail_is_empty(remark) is empty


@pytest.mark.parametrize("remark, empty", [
    (None, True), ("", True), ("   ", True), ("[]", True), ("null", True), ("{}", True),
    ("不是JSON", False), (json.dumps([{"rowId": "a"}]), False),
])
def test_f1_empty_predicate_matches_frontend(remark, empty):
    # useF1DetailAutoSeed.shouldAutoSeedF1Detail：坏 JSON 保守算非空（不覆盖不明数据）
    assert seed.f1_detail_is_empty(remark) is empty


# ── 编排 ──────────────────────────────────────────────────────────────

class _Db:
    def __init__(self):
        self.rollbacks = 0

    async def rollback(self):
        self.rollbacks += 1


def _wire(monkeypatch, candidates, *, fail_codes=()):
    calls: list[tuple[str, str]] = []

    async def fake_candidates(db, project_id, codes):
        return [(s, wp, r) for (s, wp, r) in candidates if s.wp_code in codes]

    async def fake_import_fn(wp_code):
        async def fn(wp_id, *, db, current_user):
            calls.append((wp_code, wp_id))
            assert current_user is None
            if wp_code in fail_codes:
                raise RuntimeError("boom")
            return {"imported_count": 3, "reason": "ok", "message": "m"}
        return fn

    monkeypatch.setattr(seed, "_candidates", fake_candidates)
    monkeypatch.setattr(seed, "_import_fn", fake_import_fn)
    return calls


K1, F1 = seed.SEED_SPECS


@pytest.mark.asyncio
async def test_only_empty_details_are_seeded(monkeypatch):
    calls = _wire(monkeypatch, [(K1, "wk", None), (F1, "wf", json.dumps([{"rowId": "x"}]))])
    out = await seed.seed_empty_details(_Db(), PID, ["K1", "F1", "D2"])
    assert calls == [("K1", "wk")], "已有明细的 F1 不得再归集（手工优先）"
    assert [(r["wp_code"], r["status"], r["imported"]) for r in out] == [("K1", "seeded", 3), ("F1", "kept", 0)]


@pytest.mark.asyncio
async def test_codes_without_k1_f1_do_nothing(monkeypatch):
    calls = _wire(monkeypatch, [(K1, "wk", None)])
    assert await seed.seed_empty_details(_Db(), PID, ["D2", "E1"]) == []
    assert calls == []


@pytest.mark.asyncio
async def test_failure_is_isolated_and_rolled_back(monkeypatch):
    calls = _wire(monkeypatch, [(K1, "wk", None), (F1, "wf", "[]")], fail_codes=("K1",))
    db = _Db()
    out = await seed.seed_empty_details(db, PID, ["K1", "F1"])
    assert calls == [("K1", "wk"), ("F1", "wf")], "K1 失败不阻断 F1"
    assert [r["status"] for r in out] == ["failed", "seeded"]
    assert db.rollbacks == 1


# ── 接线：prepare / all 补归集，push 不补 ──────────────────────────────

@pytest.mark.parametrize("phase, expect_seed", [("prepare", True), ("all", True), ("push", False)])
@pytest.mark.asyncio
async def test_pull_sections_wires_seed_before_push(monkeypatch, phase, expect_seed):
    order: list[str] = []

    async def fake_seed(db, project_id, codes, *, year=None):
        order.append("seed")
        assert {"K1", "F1"} <= set(codes)
        assert year is not None  # E1 明细归集要年度
        return [{"wp_code": "K1", "status": "seeded"}]

    async def fake_push(db, project_id, year, codes, user_id):
        order.append("push")
        return None, None

    async def fake_prepare(*_a, **_k):
        order.append("prepare")
        return None, {"ran": False, "error": None}

    monkeypatch.setattr(pull, "_prepare_workpapers", fake_prepare)

    async def fake_variant(db, project_id):
        return "soe"

    async def fake_marks(db, project_id, year, sections, mutate_source=True):
        return {"synced": 0, "skipped": 0, "skipped_never_synced": 0, "states": {}}

    async def empty(*a, **kw):
        return {}

    class _Proj:
        pass

    class _Sess:
        async def get(self, model, pk):
            return _Proj()

    monkeypatch.setattr(seed, "seed_empty_details", fake_seed)
    monkeypatch.setattr(pull, "_push", fake_push)
    monkeypatch.setattr(pull, "resolve_active_note_template_type", fake_variant)
    monkeypatch.setattr(pull, "codes_by_section", lambda variant, sections: {"八、9": ["K1"], "八、7": ["F1"]})
    monkeypatch.setattr(pull, "_mark_synced_sections", fake_marks)
    monkeypatch.setattr(pull, "_apply_note_formulas", empty)
    monkeypatch.setattr(pull, "_other_section_states", empty)
    monkeypatch.setattr(pull, "_workpaper_ids", empty)
    monkeypatch.setattr(pull, "_applicable_standards", empty)

    out = await pull.pull_sections(_Sess(), PID, 2025, sections=None, user_id=None, phase=phase)
    if expect_seed:
        assert order[0] == "seed", f"归集必须是第一步（之前无待提交写入）：{order}"
        assert out["detail_seed"] == [{"wp_code": "K1", "status": "seeded"}]
    else:
        assert "seed" not in order and out["detail_seed"] == []
