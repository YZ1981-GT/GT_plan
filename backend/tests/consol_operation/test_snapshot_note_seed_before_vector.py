"""入队快照：合并附注种子公式须在拍起始版本向量之前同步。

背景：运行里的「附注」步骤会 ensure_seeded 把 consol_note_formula 同步到当前模板；
若这发生在起始向量之后，formula_digest 必变 ⇒ 整次运行 INPUT_VERSION_CHANGED（stale），
合并报表没有「已发布结果」。
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import consol_operation_service as service


def _install(monkeypatch, order: list[str], *, seed_error: Exception | None = None):
    context = SimpleNamespace(template_type="soe")
    context.with_resolution = lambda **_: context
    vector = SimpleNamespace(digest="d", formula_digest="f", template_digest="t")

    async def build_tree(db, project_id):
        return object()

    async def build_context(db, project_id, year, *, tree, seed):
        return context

    async def ensure_seeded(db, tt):
        order.append(f"seed:{tt}")
        if seed_error is not None:
            raise seed_error

    async def build_vector(db, *, context, tree):
        order.append("vector")
        return vector

    monkeypatch.setattr("app.services.consol_tree_service.build_tree", build_tree)
    monkeypatch.setattr("app.services.consol_context_service.build_consol_context", build_context)
    monkeypatch.setattr("app.services.consol_note_formula_service.ensure_seeded", ensure_seeded)
    monkeypatch.setattr(service, "build_version_vector", build_vector)
    return context, vector


@pytest.mark.asyncio
async def test_seed_runs_before_version_vector(monkeypatch):
    order: list[str] = []
    _install(monkeypatch, order)
    await service._snapshot(AsyncMock(), uuid4(), 2025, uuid4())
    assert order == ["seed:soe", "vector"]


@pytest.mark.asyncio
async def test_seed_failure_does_not_block_enqueue(monkeypatch):
    order: list[str] = []
    _install(monkeypatch, order, seed_error=RuntimeError("seed boom"))
    _, vector = await service._snapshot(AsyncMock(), uuid4(), 2025, uuid4())
    assert order == ["seed:soe", "vector"]
    assert vector.digest == "d"
