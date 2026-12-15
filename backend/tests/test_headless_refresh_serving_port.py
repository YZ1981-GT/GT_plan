"""后台任务回连端口（spec consol-note-d1-refresh-integrity 任务 13 发现）。

统一刷新的「附注从底稿披露表刷新」与离屏刷新耐久任务没有请求上下文，按 ``settings.PORT`` 回连本后端。
``Settings`` 原先没有 ``PORT`` 字段，``getattr(settings, "PORT", 9980)`` 恒为 9980 ⇒ 在 9981 起的第二个实例
（隔离库）上跑统一刷新，离屏子进程会带着本实例签发的令牌去调 9980 的另一个后端。
"""
from __future__ import annotations

import uuid

import pytest

from app.core.config import Settings, settings


def test_settings_reads_port_from_environment(monkeypatch):
    monkeypatch.setenv("PORT", "9987")
    assert Settings().PORT == 9987
    monkeypatch.delenv("PORT", raising=False)
    assert Settings(_env_file=None).PORT == 9980


@pytest.mark.asyncio
async def test_refresh_notes_step_calls_back_the_serving_port(monkeypatch):
    from app.services import note_headless_refresh_service as headless
    from app.services.formula_hub import refresh

    seen: dict = {}

    async def fake_run(**kwargs):
        seen.update(kwargs)
        return {"ok": True, "elapsed_ms": 1, "outcomes": [], "pending": []}

    monkeypatch.setattr(headless, "run_headless_refresh", fake_run)
    monkeypatch.setattr(settings, "PORT", 9987)
    await refresh._notes_step(None, uuid.uuid4(), 2025, {"actor_id": uuid.uuid4()})
    assert seen["api_base"] == "http://127.0.0.1:9987"
