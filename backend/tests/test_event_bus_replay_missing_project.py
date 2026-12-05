"""replay 跳过项目已不存在的事件（2026-12-05：共享 stream 里 1505 条事件属于 627 个不存在的项目，
后端启动时 ReportEngine.on_trial_balance_updated 逐条撞 report_generation_run_project_id_fkey）。"""
from __future__ import annotations

import uuid

import pytest

from app.models.audit_platform_schemas import EventPayload, EventType
from app.services.event_bus import EventBus, serialize_payload_for_stream

LIVE = uuid.uuid4()
GONE = uuid.uuid4()


class _Redis:
    def __init__(self, entries):
        self.fresh, self.acked = list(entries), []

    async def ping(self):
        return True

    async def xgroup_create(self, *a, **k):
        return True

    async def xautoclaim(self, *a, **k):
        return "0-0", [], []

    async def xreadgroup(self, *a, **k):
        batch, self.fresh = self.fresh, []
        return [("audit:events", batch)] if batch else []

    async def xack(self, _k, _g, msg_id):
        self.acked.append(msg_id)
        return 1

    async def xpending(self, *a, **k):
        return {"pending": 0}


def _entry(i, pid):
    p = EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=pid, year=2025)
    return f"{i}-0", {"payload_json": serialize_payload_for_stream(p)}


def _bus(redis, existing, *, fail=False):
    bus = EventBus(debounce_ms=0)
    bus._redis_available = True
    checks: list[str] = []

    async def _get_redis():
        return redis

    async def _exists(self, project_id, report):  # noqa: ARG001
        return None

    bus._get_redis = _get_redis  # type: ignore[assignment]
    return bus, checks


@pytest.mark.asyncio
async def test_skips_and_acks_events_of_missing_projects(monkeypatch):
    redis = _Redis([_entry(1, GONE), _entry(2, LIVE), _entry(3, GONE)])
    bus, _ = _bus(redis, {LIVE})
    seen: list = []

    async def handler(p):
        seen.append(p.project_id)

    bus.subscribe(EventType.TRIAL_BALANCE_UPDATED, handler)
    queries: list[str] = []

    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, _stmt, params):
            queries.append(params["pid"])

            class _R:
                def first(_s):
                    return (1,) if params["pid"] == str(LIVE) else None

            return _R()

    import app.core.database as database

    monkeypatch.setattr(database, "async_session", lambda: _Sess())
    count = await bus.replay_pending_events()
    report = bus._last_replay_report
    assert seen == [LIVE] and count == 1
    assert redis.acked == ["1-0", "2-0", "3-0"], "跳过的条目也必须 ACK，否则组队头卡住"
    assert report["skipped_missing_project_count"] == 2
    assert sorted(queries) == sorted({str(GONE), str(LIVE)}), "同一项目本轮只查一次"


@pytest.mark.asyncio
async def test_existence_check_failure_dispatches_as_before(monkeypatch):
    redis = _Redis([_entry(1, GONE)])
    bus, _ = _bus(redis, set())
    seen: list = []

    async def handler(p):
        seen.append(p.project_id)

    bus.subscribe(EventType.TRIAL_BALANCE_UPDATED, handler)
    import app.core.database as database

    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(database, "async_session", _boom)
    assert await bus.replay_pending_events() == 1
    assert seen == [GONE] and bus._last_replay_report["skipped_missing_project_count"] == 0


def test_conftest_keeps_event_bus_off_shared_redis():
    """本文件之外的用例默认不进共享 Redis：EventBus._get_redis 在非 fakeredis 时返回 None。"""
    import asyncio

    assert asyncio.run(EventBus()._get_redis()) is None
