"""Tests for advanced-query audit throttling strategy (Task 15.4).

design.md §Components 11 / R14.3 / R14.4:
- 回写 (writeback) 与跨 sheet 溯源 (cross_sheet_trace)：逐次记录（不节流），
  记录 操作者 / UTC 秒级时间戳 / 操作类型 / 目标 addr_id 集合 / 新旧值 / 结果。
- 查询执行 (query_execution)：按 60s 窗口节流为 1 条（audit_throttle.should_record）。
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests")

import fakeredis.aioredis
import pytest
import pytest_asyncio

from app.services.custom_query import audit_helper
from app.services.custom_query.audit_helper import (
    ACTION_QUERY_EXECUTE,
    QUERY_EXECUTION_THROTTLE_WINDOW_SECONDS,
    _utc_second_timestamp,
    record_query_execution,
)


@pytest_asyncio.fixture
async def fake_redis():
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
def captured_logs(monkeypatch):
    """Capture calls to audit_logger.log_action (async)."""
    calls: list[dict] = []

    async def _fake_log_action(**kwargs):
        calls.append(kwargs)
        return kwargs

    monkeypatch.setitem(vars(audit_helper.audit_logger), "log_action", _fake_log_action)
    return calls


# ---------------------------------------------------------------------------
# Helpers: timestamp
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_utc_second_timestamp_has_no_microseconds(self):
        ts = _utc_second_timestamp()
        parsed = datetime.fromisoformat(ts)
        assert parsed.microsecond == 0
        assert parsed.tzinfo is not None
        # UTC offset zero
        assert parsed.utcoffset() == timezone.utc.utcoffset(None)

# ---------------------------------------------------------------------------
# Query execution: throttled to 1 per 60s window
# ---------------------------------------------------------------------------


class TestRecordQueryExecution:
    @pytest.mark.asyncio
    async def test_query_execution_throttled_within_window(self, fake_redis, captured_logs):
        """R14.4: same (user, source, filters) within 60s → only first recorded."""
        source = "workpaper:D2|审定表D2-1"
        filters = {"year": "2025"}

        r1 = await record_query_execution(
            redis=fake_redis, user_id="user-1", source=source,
            filters=filters, details={"row_count": 3},
        )
        r2 = await record_query_execution(
            redis=fake_redis, user_id="user-1", source=source,
            filters=filters, details={"row_count": 3},
        )
        assert r1 is True
        assert r2 is False
        assert len(captured_logs) == 1
        assert captured_logs[0]["action"] == ACTION_QUERY_EXECUTE

    @pytest.mark.asyncio
    async def test_query_execution_uses_60s_window(self, captured_logs):
        """Verify should_record is called with window_seconds=60."""
        with patch.object(
            audit_helper, "should_record", new=AsyncMock(return_value=True)
        ) as mock_sr:
            await record_query_execution(
                redis=None, user_id="user-1", source="s", filters={},
                details={},
            )
        assert mock_sr.await_args.kwargs["window_seconds"] == 60
        assert QUERY_EXECUTION_THROTTLE_WINDOW_SECONDS == 60
        # throttle key action is the non-sensitive execute action (so it throttles)
        assert mock_sr.await_args.kwargs["action"] == ACTION_QUERY_EXECUTE

    @pytest.mark.asyncio
    async def test_query_execution_custom_action_label(self, fake_redis, captured_logs):
        """A caller-supplied action label is what gets logged, while throttling still applies.

        (The original caller of a custom label, ``custom_query.batch_execute``, was deleted in
        advanced-query-linkage-closure task 6; the parameter itself is kept and tested here.)
        """
        await record_query_execution(
            redis=fake_redis, user_id="user-1", source="workpaper:D2",
            filters={}, details={"total": 2}, action="custom_query.template_execute",
        )
        assert captured_logs[0]["action"] == "custom_query.template_execute"

    @pytest.mark.asyncio
    async def test_different_source_not_throttled(self, fake_redis, captured_logs):
        await record_query_execution(
            redis=fake_redis, user_id="u", source="workpaper:D2",
            filters={"y": "2025"}, details={},
        )
        await record_query_execution(
            redis=fake_redis, user_id="u", source="workpaper:D3",
            filters={"y": "2025"}, details={},
        )
        assert len(captured_logs) == 2

    @pytest.mark.asyncio
    async def test_redis_none_degrades_to_always_record(self, captured_logs):
        """R12.7-style degradation: redis None → should_record returns True → records."""
        r1 = await record_query_execution(
            redis=None, user_id="u", source="s", filters={}, details={},
        )
        r2 = await record_query_execution(
            redis=None, user_id="u", source="s", filters={}, details={},
        )
        assert r1 is True and r2 is True
        assert len(captured_logs) == 2

    @pytest.mark.asyncio
    async def test_throttle_check_failure_returns_false(self, captured_logs):
        """If throttle check raises, do not record and do not raise to caller."""
        with patch.object(
            audit_helper, "should_record", new=AsyncMock(side_effect=RuntimeError("x"))
        ):
            ok = await record_query_execution(
                redis="whatever", user_id="u", source="s", filters={}, details={},
            )
        assert ok is False
        assert len(captured_logs) == 0
