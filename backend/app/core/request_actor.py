"""当前请求的操作人（事件 actor）上下文。

为什么需要它：``EventPayload.actor_id`` 是耐久任务（离屏附注刷新等）解析授权主体的
第一优先级（``durable_task_authorization.resolve_task_actor``），但全仓 69 处
``EventPayload(...)`` 构造没有一处传 actor_id（2026-12-04 AST 现扫），导致
「谁触发的事件」永远丢失、只能退回项目创建者 / 成员 —— 没有成员的项目就
「找不到授权主体」。

做法：``deps.get_current_user`` 鉴权通过后把用户 id 写入本 ContextVar；
``EventPayload.actor_id`` 的默认值读它；``event_bus._dispatch`` 派发时把载荷的
actor 写回本变量，使处理器里发布的下游事件（如 TB 重算后的 TRIAL_BALANCE_UPDATED）
自动继承同一操作人。

本模块不得 import 任何 app 模块（被 models 层引用，避免循环导入）。
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator
from uuid import UUID

_current_actor_id: ContextVar[UUID | None] = ContextVar("gt_current_actor_id", default=None)


def current_actor_id() -> UUID | None:
    """当前上下文的操作人 id；不在请求 / 事件派发上下文中时为 None。"""
    return _current_actor_id.get()


def set_current_actor_id(actor_id: UUID | None) -> None:
    """在当前上下文登记操作人（请求鉴权通过后调用）。"""
    _current_actor_id.set(actor_id)


@contextmanager
def actor_scope(actor_id: UUID | None) -> Iterator[None]:
    """临时把操作人设为 ``actor_id``（None 时保持现值），退出后还原。"""
    if actor_id is None:
        yield
        return
    token = _current_actor_id.set(actor_id)
    try:
        yield
    finally:
        _current_actor_id.reset(token)
