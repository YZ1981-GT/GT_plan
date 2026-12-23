"""Redis Stream 补投防重：实时路径已在发布进程跑完全部处理器的事件，启动 / 热重载补投时不再重跑。

根因（2026-12-22，``tmp_consol_realrun/phase4/STALE_RCA.md`` 第 2 节）：``EventBus._dispatch_to_handlers``
先在进程内跑完处理器，**之后**才把事件 XADD 进 ``audit:events``；实时路径从不经过消费组
``event_handlers``。每次启动或热重载交接后，``replay_pending_events`` 用 ``XREADGROUP ... ">"``
把上次启动以来实时路径写入、**已经处理过**的条目全部读出，再把全部处理器跑一遍 ⇒ 附注又被
标成「因报表变化待刷新」等重复副作用。

修法：实时分发**全部成功**的条目写入时带 :data:`LIVE_DISPATCHED_FIELD`，补投读到就 ACK 跳过。
有处理器失败、或发布进程没有该事件的处理器时不带标记，补投照旧分发（保留「失败 / 跨进程补做」语义）。

本模块只依赖标准库：``event_bus`` 在模块顶层 import 它，反向 import 会成环。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

#: Stream 条目上的「已实时分发」标记字段，值恒为 ``"1"``。
#: ``deserialize_payload_from_stream`` 与 ``/events/since`` 的投影只读 ``payload_json`` 和扁平字段，
#: 多出这一个字段不影响它们。
LIVE_DISPATCHED_FIELD = "live_dispatched"
LIVE_DISPATCHED_VALUE = "1"


def should_mark_live_dispatched(handler_count: int, failed_count: int) -> bool:
    """实时路径跑过至少一个处理器且全部成功，才算「已处理过」、补投可跳过。

    没有处理器（发布进程没注册该事件）⇒ 不标记，留给有处理器的进程补投；有失败 ⇒ 不标记，补投重做。
    """
    return handler_count > 0 and failed_count == 0


def is_live_dispatched(data: Any) -> bool:
    """Stream 条目是否带实时分发标记。

    键与值都兼容 bytes / str：生产客户端 ``decode_responses=True`` 拿到 str，未解码的客户端拿到 bytes。
    条目形态不对（非映射）一律按「无标记」处理，交给原有的反序列化 / 丢弃计数逻辑。
    """
    if not isinstance(data, Mapping):
        return False
    value = data.get(LIVE_DISPATCHED_FIELD, data.get(LIVE_DISPATCHED_FIELD.encode("ascii")))
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode("ascii", errors="replace")
    return value == LIVE_DISPATCHED_VALUE


def new_replay_report(*, consumer: str | None, initial: bool = False) -> dict[str, Any]:
    """一轮补投的报告（原 ``EventBus._new_replay_report`` 的结构）。

    ``initial=True`` 给 ``EventBus.__init__`` 用：首次补投之前 /metrics、health 也会读这个字典，
    形状必须与每轮报告一致（缺键会 KeyError），只是检查时间 / Redis 可用性 / consumer 还未知。
    """
    return {
        "checked_at": None if initial else datetime.now(timezone.utc).isoformat(),
        "redis_available": None if initial else False,
        "read_count": 0,
        "success_count": 0,
        "failed_count": 0,
        "acked_count": 0,
        # Requirement 13.9：无法解析而被 ACK 跳过的条目必须可观测。旧实现把它们
        # 直接 xack 丢掉且只并入 failed_count，运维看不出"事件被丢弃"这件事。
        "dropped_unparseable_count": 0,
        # 本轮从 PEL 认领（XAUTOCLAIM）回来的条目数。
        "claimed_count": 0,
        # 本轮结束后组里还有多少 pending（取不到时 None）。
        "pending_remaining": None,
        "consumer": consumer,
        # True = 本轮之后既无 pending 也无新条目，可以停止后台续跑。
        "exhausted": None,
        "last_error": None,
        # 项目已不存在而 ACK 跳过的条目数（处理器跑下去只会撞外键）。
        "skipped_missing_project_count": 0,
        # 实时路径已在发布进程跑完全部处理器、补投时 ACK 跳过不重跑的条目数。
        "skipped_live_dispatched_count": 0,
    }
