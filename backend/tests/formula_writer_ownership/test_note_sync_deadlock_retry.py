"""死锁兜底重试验收（任务 3.1）：只重试死锁、有限次、超限如实失败。

判据（对应 R4）：
  - 死锁异常 → 重试到成功为止，返回值正确；
  - 非死锁异常（业务性 ValueError / 冲突）→ **一次都不重试**，原样抛出；
  - 死锁持续发生 → 到 ``NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS`` 上限后抛原异常（不返回假成功）；
  - 开关关闭 → 一次都不重试；
  - 异常识别覆盖三种形态（sqlstate 属性 / DBAPIError.orig / 文本描述）。
"""
from __future__ import annotations

import pytest
import sqlalchemy as sa
from unittest.mock import patch

from app.services.disclosure.note_sync_deadlock_retry import (
    is_deadlock_error,
    run_with_deadlock_retry,
)


class _FakeDeadlock(Exception):
    """模拟 asyncpg DeadlockDetectedError：带 sqlstate 属性。"""

    sqlstate = "40P01"


class _FakeOther(Exception):
    sqlstate = "23505"  # unique_violation


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """退避 sleep 不打真实时间（否则 3 次重试要等零点几秒，测试变慢且不稳定）。"""
    async def _fast(_delay):
        return None
    monkeypatch.setattr(
        "app.services.disclosure.note_sync_deadlock_retry.asyncio.sleep", _fast
    )


@pytest.mark.asyncio
async def test_deadlock_is_retried_until_success():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _FakeDeadlock("deadlock detected")
        return {"synced": 1}

    result = await run_with_deadlock_retry(op, label="t")
    assert result == {"synced": 1}
    assert calls["n"] == 3


@pytest.mark.asyncio
async def test_non_deadlock_error_is_not_retried():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeOther("unique violation")

    with pytest.raises(_FakeOther):
        await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 1, "非死锁异常重试只是拖延失败，必须一次抛出"


@pytest.mark.asyncio
async def test_persistent_deadlock_raises_after_max_attempts():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeDeadlock("deadlock detected")

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_RETRY_ENABLED = True
        cfg.NOTE_SYNC_DEADLOCK_MAX_ATTEMPTS = 3
        cfg.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS = 0.01
        cfg.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS = 0.02
        with pytest.raises(_FakeDeadlock):
            await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 3, "重试次数必须等于配置上限（超限如实失败）"


@pytest.mark.asyncio
async def test_retry_disabled_does_not_retry():
    calls = {"n": 0}

    async def op():
        calls["n"] += 1
        raise _FakeDeadlock("deadlock detected")

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_RETRY_ENABLED = False
        with pytest.raises(_FakeDeadlock):
            await run_with_deadlock_retry(op, label="t")
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_backoff_is_capped():
    from app.services.disclosure.note_sync_deadlock_retry import _backoff_seconds

    with patch("app.services.disclosure.note_sync_deadlock_retry.settings") as cfg:
        cfg.NOTE_SYNC_DEADLOCK_BASE_BACKOFF_SECONDS = 1.0
        cfg.NOTE_SYNC_DEADLOCK_MAX_BACKOFF_SECONDS = 0.3
        delays = [_backoff_seconds(i) for i in range(1, 8)]
    assert all(d <= 0.3 * 1.5 + 1e-9 for d in delays), f"退避超出上限封顶：{delays}"


def test_is_deadlock_error_covers_three_shapes():
    # ① sqlstate 属性
    assert is_deadlock_error(_FakeDeadlock("x"))
    # ② DBAPIError 包装（orig 带 sqlstate）
    orig = _FakeDeadlock("deadlock detected")
    wrapped = sa.exc.DBAPIError("stmt", {}, orig, hide_parameters=True)
    assert is_deadlock_error(wrapped)
    # ③ 纯文本描述（事件流/字符串形态）
    assert is_deadlock_error(RuntimeError("DeadlockDetectedError: deadlock detected"))
    # 反例：非死锁一律 False
    assert not is_deadlock_error(_FakeOther("unique violation"))
    assert not is_deadlock_error(ValueError("附注未同步"))
