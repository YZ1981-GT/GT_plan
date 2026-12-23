"""事件操作人（actor_id）贯通守卫。

根因（2026-12-04）：全仓 69 处 ``EventPayload(...)`` 构造无一传 actor_id，
耐久离屏附注刷新据此解析授权主体时恒拿不到「谁触发的」，没有项目成员的项目
就「找不到授权主体，回退即时推送」。修复：请求鉴权登记当前操作人 →
EventPayload 缺省取它 → 事件派发时处理器继承，下游事件同一 actor。
"""
from __future__ import annotations

import asyncio
import contextvars
from uuid import uuid4

from app.core.request_actor import actor_scope, current_actor_id, set_current_actor_id
from app.models.audit_platform_schemas import EventPayload, EventType
from app.services.event_bus import EventBus


def _in_fresh_context(fn):
    return contextvars.Context().run(fn)


def test_payload_defaults_to_request_actor():
    uid = uuid4()

    def body():
        assert EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4()).actor_id is None
        set_current_actor_id(uid)
        assert EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4()).actor_id == uid
        other = uuid4()
        explicit = EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4(), actor_id=other)
        assert explicit.actor_id == other

    _in_fresh_context(body)


def test_actor_scope_restores_and_none_keeps_current():
    def body():
        a, b = uuid4(), uuid4()
        set_current_actor_id(a)
        with actor_scope(b):
            assert current_actor_id() == b
        assert current_actor_id() == a
        with actor_scope(None):
            assert current_actor_id() == a

    _in_fresh_context(body)


def test_chained_event_inherits_actor_through_dispatch():
    """处理器里发布的下游事件（未显式传 actor_id）继承上游事件的操作人。"""
    actor = uuid4()
    seen: list = []

    async def run():
        bus = EventBus()

        async def _noop_year(_p):
            return None

        bus._backfill_year = _noop_year  # type: ignore[assignment]

        async def _no_persist(_p, **_kwargs):
            return None

        async def _no_notify(_p):
            return None

        bus._persist_to_stream = _no_persist  # type: ignore[assignment]
        bus._notify_sse = _no_notify  # type: ignore[assignment]

        async def upstream(p):
            await bus.publish_immediate(EventPayload(
                event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=p.project_id, year=p.year,
            ))

        async def downstream(p):
            seen.append(p.actor_id)

        bus.subscribe(EventType.ADJUSTMENT_APPROVED, upstream)
        bus.subscribe(EventType.TRIAL_BALANCE_UPDATED, downstream)
        await bus.publish_immediate(EventPayload(
            event_type=EventType.ADJUSTMENT_APPROVED, project_id=uuid4(), year=2025, actor_id=actor,
        ))
        # 派发结束后不泄漏到外层上下文
        assert current_actor_id() is None

    _in_fresh_context(lambda: asyncio.run(run()))
    assert seen == [actor]
