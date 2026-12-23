"""补投防重：实时路径已在发布进程跑完全部处理器的事件，启动 / 热重载补投时不再重跑。

根因（2026-12-22，tmp_consol_realrun/phase4/STALE_RCA.md 第 2 节）：``_dispatch_to_handlers`` 先跑完处理器、
之后才 XADD 进 ``audit:events``，实时路径从不经过消费组；启动 / 热重载后 ``replay_pending_events`` 用
``XREADGROUP ... ">"`` 把这些已处理过的条目再全部分发一遍 ⇒ 附注又被标成「因报表变化待刷新」。

用 fakeredis 跑真实的 XADD / XGROUP / XREADGROUP / XACK / XPENDING 语义，每例一台独立 FakeServer；
不连库：项目存在性检查替身恒返回「存在」，载荷都带 year（不触发补年度查询）。
"""
from __future__ import annotations

import uuid

import fakeredis
import fakeredis.aioredis as fake_aioredis
import pytest

from app.models.audit_platform_schemas import EventPayload, EventType
from app.services import event_bus as event_bus_module
from app.services.event_bus import EventBus, serialize_payload_for_stream
from app.services.event_bus_replay_guard import (
    LIVE_DISPATCHED_FIELD,
    is_live_dispatched,
    new_replay_report,
    should_mark_live_dispatched,
)

PROJECT = uuid.UUID("22222222-3333-4444-5555-666666666666")
STREAM = event_bus_module.EVENT_STREAM_KEY
GROUP = event_bus_module._CONSUMER_GROUP
TB = EventType.TRIAL_BALANCE_UPDATED


def _install_fake_redis(monkeypatch: pytest.MonkeyPatch, *, decode: bool = True):
    """模块级 redis_client 换成独立 FakeServer 上的 fakeredis（conftest 只挡共享客户端，换进来的放行）。"""
    import app.core.redis as redis_module

    client = fake_aioredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=decode)
    monkeypatch.setattr(redis_module, "redis_client", client)
    return client


def _bus(*handlers, event_type: EventType = TB) -> EventBus:
    """一个「进程」：独立 EventBus + 一组处理器；项目存在性检查不连库。"""
    bus = EventBus(debounce_ms=0)

    async def _project_exists(_project_id, _report) -> bool:
        return True

    bus._replay_project_exists = _project_exists  # type: ignore[method-assign]
    for handler in handlers:
        bus.subscribe(event_type, handler)
    return bus


def _payload(event_type: EventType = TB, **extra) -> EventPayload:
    return EventPayload(event_type=event_type, project_id=PROJECT, year=2025, extra=extra)


async def _group_state(redis) -> tuple[str, int]:
    """(last-delivered-id, pending)：两者一起看才能区分「读过并 ACK」与「根本没读」。"""
    [group] = [g for g in await redis.xinfo_groups(STREAM) if g["name"] == GROUP]
    return str(group["last-delivered-id"]), int(group["pending"])


@pytest.mark.asyncio
async def test_live_success_is_acked_and_skipped_on_replay(monkeypatch):
    """① 实时分发全部成功 ⇒ 条目带标记；补投 ACK 跳过、不调处理器。"""
    redis = _install_fake_redis(monkeypatch)
    calls: list[str] = []

    async def handler(payload: EventPayload) -> None:
        calls.append(payload.event_type.value)

    await _bus(handler).publish_immediate(_payload())
    assert calls == ["trial_balance.updated"]
    [(msg_id, fields)] = await redis.xrange(STREAM)
    assert fields[LIVE_DISPATCHED_FIELD] == "1", "处理器全部成功的实时条目必须带标记"

    reloaded = _bus(handler)  # 热重载交接后的新 worker，同一组处理器
    assert await reloaded.replay_pending_events() == 0
    assert calls == ["trial_balance.updated"], "补投重跑了已实时处理过的事件"
    assert await _group_state(redis) == (msg_id, 0), "跳过的条目必须被读到并 XACK，否则 PEL 积压"
    report = reloaded.get_replay_report()
    assert (report["read_count"], report["skipped_live_dispatched_count"], report["acked_count"]) == (1, 1, 1)
    assert report["success_count"] == 0 and report["failed_count"] == 0


@pytest.mark.asyncio
async def test_live_handler_failure_is_redispatched_on_replay(monkeypatch):
    """② 实时有处理器失败 ⇒ 不带标记，补投照旧重新分发；SYNC_FAILED 通知同样不带标记。"""
    redis = _install_fake_redis(monkeypatch)
    calls: list[str] = []

    async def ok(_payload: EventPayload) -> None:
        calls.append("ok")

    async def flaky(_payload: EventPayload) -> None:
        calls.append("flaky")
        if calls.count("flaky") == 1:
            raise RuntimeError("实时第一次失败")

    await _bus(ok, flaky).publish_immediate(_payload())
    entries = await redis.xrange(STREAM)
    assert sorted(f["event_type"] for _, f in entries) == ["sync.failed", "trial_balance.updated"]
    assert not any(is_live_dispatched(f) for _, f in entries)

    reloaded = _bus(ok, flaky)
    await reloaded.replay_pending_events()
    assert calls == ["ok", "flaky", "ok", "flaky"], "实时有失败的事件补投必须重新分发"
    assert reloaded.get_replay_report()["skipped_live_dispatched_count"] == 0
    assert (await _group_state(redis))[1] == 0


@pytest.mark.asyncio
async def test_publisher_without_handlers_leaves_entry_for_replay(monkeypatch):
    """③ 发布进程没注册该事件的处理器（独立脚本 / worker）⇒ 不带标记，有处理器的进程补投照旧分发。"""
    redis = _install_fake_redis(monkeypatch)
    await _bus().publish_immediate(_payload())
    [(_msg_id, fields)] = await redis.xrange(STREAM)
    assert LIVE_DISPATCHED_FIELD not in fields

    seen: list[uuid.UUID] = []

    async def handler(payload: EventPayload) -> None:
        seen.append(payload.project_id)

    backend = _bus(handler)
    assert await backend.replay_pending_events() == 1
    assert seen == [PROJECT]
    assert backend.get_replay_report()["skipped_live_dispatched_count"] == 0


@pytest.mark.asyncio
async def test_legacy_entry_without_mark_is_dispatched(monkeypatch):
    """④ 修复前写入的旧条目（扁平四字段 + payload_json、无标记）补投照旧分发。"""
    redis = _install_fake_redis(monkeypatch)
    legacy = _payload(n=1)
    await redis.xadd(STREAM, {
        "event_type": legacy.event_type.value, "project_id": str(PROJECT), "year": "2025",
        "account_codes": "[]", "payload_json": serialize_payload_for_stream(legacy),
    })
    await redis.xadd(STREAM, {LIVE_DISPATCHED_FIELD: "0", "payload_json": serialize_payload_for_stream(_payload(n=2))})
    seen: list[int] = []

    async def handler(payload: EventPayload) -> None:
        seen.append(payload.extra["n"])

    bus = _bus(handler)
    assert await bus.replay_pending_events() == 2
    assert seen == [1, 2], "只有值为 \"1\" 的标记才跳过"
    assert (await _group_state(redis))[1] == 0


@pytest.mark.asyncio
async def test_replay_report_counts_each_kind(monkeypatch):
    """⑤ 混合积压：已实时分发 ×2、旧条目 ×1、无法解析 ×1，报告逐项计数；初始报告同形状。"""
    redis = _install_fake_redis(monkeypatch)
    seen: list[int] = []

    async def handler(payload: EventPayload) -> None:
        seen.append(payload.extra["n"])

    live = _bus(handler)
    await live.publish_immediate(_payload(n=1))
    await live.publish_immediate(_payload(n=2))
    await redis.xadd(STREAM, {"payload_json": serialize_payload_for_stream(_payload(n=3))})
    await redis.xadd(STREAM, {"event_type": "not-a-real-event"})

    reloaded = _bus(handler)
    assert await reloaded.replay_pending_events() == 1
    assert seen == [1, 2, 3]
    report = reloaded.get_replay_report()
    expected = {
        "read_count": 4, "skipped_live_dispatched_count": 2, "success_count": 1,
        "dropped_unparseable_count": 1, "failed_count": 1, "acked_count": 4, "pending_remaining": 0,
    }
    assert {key: report[key] for key in expected} == expected
    initial = EventBus().get_replay_report()
    assert set(report) == set(initial) == set(new_replay_report(consumer=None))
    assert initial["skipped_live_dispatched_count"] == 0 and initial["checked_at"] is None


@pytest.mark.asyncio
async def test_note_stale_is_not_remarked_after_reload(monkeypatch):
    """⑥ 附注场景替身：报表行变化 → 标附注待刷新 → 用户刷新清掉 → 热重载补投不得再标回去。"""
    redis = _install_fake_redis(monkeypatch)
    note_stale: dict[str, str | None] = {}
    stale_calls: list[list[str]] = []

    def start_worker() -> EventBus:
        bus = _bus()

        async def on_report_row_changed(payload: EventPayload) -> None:
            # 替身：_stale_engine_on_report_row_changed → stale_engine.on_change
            rows = list(payload.extra.get("changed_row_codes") or [])
            stale_calls.append(rows)
            note_stale["五、1"] = "report"
            # 真实 on_change 在处理器里再发一条 LINKAGE_STALE_CHANGED（嵌套派发，先于外层事件落 Stream）
            await bus.publish_immediate(_payload(EventType.LINKAGE_STALE_CHANGED, source_uri=f"REPORT:{rows[0]}::"))

        bus.subscribe(EventType.REPORT_ROW_CHANGED, on_report_row_changed)
        return bus

    await start_worker().publish_immediate(_payload(EventType.REPORT_ROW_CHANGED, changed_row_codes=["BS-001"]))
    assert note_stale == {"五、1": "report"} and len(stale_calls) == 1
    note_stale["五、1"] = None  # 用户「按公式刷新」后清掉 stale

    reloaded = start_worker()
    await reloaded.replay_pending_events()
    assert len(stale_calls) == 1, "补投重跑了已实时处理过的 report_row.changed"
    assert note_stale == {"五、1": None}, "附注被补投重新标成「因报表变化待刷新」"
    assert reloaded.get_replay_report()["skipped_live_dispatched_count"] == 1
    assert (await _group_state(redis))[1] == 0


@pytest.mark.asyncio
async def test_undecoded_client_entries_are_recognised(monkeypatch):
    """客户端不 decode_responses 时 Stream 字段是 bytes，标记照样识别。"""
    redis = _install_fake_redis(monkeypatch, decode=False)
    calls: list[int] = []

    async def handler(_payload: EventPayload) -> None:
        calls.append(1)

    await _bus(handler).publish_immediate(_payload())
    [(_msg_id, fields)] = await redis.xrange(STREAM)
    assert fields[LIVE_DISPATCHED_FIELD.encode()] == b"1"
    reloaded = _bus(handler)
    assert await reloaded.replay_pending_events() == 0
    assert calls == [1] and reloaded.get_replay_report()["skipped_live_dispatched_count"] == 1
    assert (await redis.xpending(STREAM, GROUP))["pending"] == 0


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({LIVE_DISPATCHED_FIELD: "1"}, True),
        ({LIVE_DISPATCHED_FIELD: b"1"}, True),
        ({LIVE_DISPATCHED_FIELD.encode(): b"1"}, True),
        ({LIVE_DISPATCHED_FIELD.encode(): "1"}, True),
        ({LIVE_DISPATCHED_FIELD: "0"}, False),
        ({LIVE_DISPATCHED_FIELD: ""}, False),
        ({"payload_json": "{}"}, False),
        ({}, False),
        (None, False),
        ([(LIVE_DISPATCHED_FIELD, "1")], False),
    ],
)
def test_is_live_dispatched_shapes(data, expected):
    assert is_live_dispatched(data) is expected


@pytest.mark.parametrize(
    ("handler_count", "failed_count", "expected"),
    [(0, 0, False), (1, 0, True), (3, 0, True), (1, 1, False), (3, 2, False)],
)
def test_should_mark_only_when_handlers_ran_and_none_failed(handler_count, failed_count, expected):
    assert should_mark_live_dispatched(handler_count, failed_count) is expected
