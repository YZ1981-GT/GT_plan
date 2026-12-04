"""项目仪表盘聚合：子查询顺序执行 + 审计年度走单一来源（图 1「全循环进度」整块空白的根因）。

1. 五个子查询共用同一个 AsyncSession，会话不支持并发使用。原先 asyncio.gather 并发时
   ConsistencyGate 的 savepoint 与循环进度查询互相打断，循环进度报
   「Can't operate on closed transaction inside context manager」→ 降级为 null → 看板空白。
2. 页头年度原先 ``audit_period_end.year`` 缺失就回落到今天的年份（2025 年度项目显示成 2026）。
"""
from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.dashboard_aggregator_service import DashboardAggregatorService

SUBQUERIES = (
    "_aggregate_cycle_progress",
    "_aggregate_vr_summary",
    "_aggregate_open_reviews",
    "_aggregate_timeline",
    "_aggregate_trimming",
)


def _project(**kw):
    base = dict(name="某企业_2025", audit_year=2025, audit_period_start=None, audit_period_end=None, wizard_state=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _service(project, monkeypatch, tracker=None):
    service = DashboardAggregatorService(AsyncMock())
    service._get_project = AsyncMock(return_value=project)  # type: ignore[method-assign]

    def make(name):
        async def _sub(*_args, **_kwargs):
            if tracker is not None:
                tracker["running"] += 1
                tracker["max"] = max(tracker["max"], tracker["running"])
                await asyncio.sleep(0)  # 让出事件循环：若是并发调度，其他子查询此刻会进入
                await asyncio.sleep(0)
                tracker["running"] -= 1
            return {"ok": name}
        return _sub

    for name in SUBQUERIES:
        monkeypatch.setattr(service, name, make(name))
    return service


@pytest.mark.asyncio
async def test_subqueries_never_overlap_on_the_shared_session(monkeypatch):
    tracker = {"running": 0, "max": 0}
    service = _service(_project(), monkeypatch, tracker)
    result = await service.get_summary(project_id=uuid4(), user_id=uuid4())
    assert tracker["max"] == 1, "子查询并发使用了同一个 AsyncSession"
    assert result["errors"] is None
    assert result["cycle_progress"] == {"ok": "_aggregate_cycle_progress"}
    assert result["trimming_overview"] == {"ok": "_aggregate_trimming"}


@pytest.mark.asyncio
async def test_one_failing_subquery_still_degrades_only_itself(monkeypatch):
    service = _service(_project(), monkeypatch)

    async def boom(*_a, **_k):
        raise RuntimeError("vr 失败")

    monkeypatch.setattr(service, "_aggregate_vr_summary", boom)
    result = await service.get_summary(project_id=uuid4(), user_id=uuid4())
    assert result["vr_summary"] is None
    assert result["errors"] == {"vr_summary": "vr 失败"}
    assert result["cycle_progress"] == {"ok": "_aggregate_cycle_progress"}


@pytest.mark.asyncio
async def test_audit_year_comes_from_project_not_calendar(monkeypatch):
    # audit_year 有值、audit_period_end 为空：原实现回落到今年（2026）
    service = _service(_project(audit_year=2025, audit_period_end=None), monkeypatch)
    assert (await service.get_summary(project_id=uuid4(), user_id=uuid4()))["audit_year"] == 2025
    # 审计期末的年份与审计年度不同：以审计年度为准（单一来源优先级）
    service = _service(_project(audit_year=2024, audit_period_end=date(2025, 3, 31)), monkeypatch)
    assert (await service.get_summary(project_id=uuid4(), user_id=uuid4()))["audit_year"] == 2024


@pytest.mark.asyncio
async def test_audit_year_missing_is_none_not_current_year(monkeypatch):
    service = _service(_project(name="无年度项目", audit_year=None), monkeypatch)
    result = await service.get_summary(project_id=uuid4(), user_id=uuid4())
    assert result["audit_year"] is None


def test_response_model_accepts_missing_audit_year():
    from app.schemas.dashboard import DashboardSummaryResponse

    resp = DashboardSummaryResponse(project_name="x", audit_year=None, last_updated="2026-01-01T00:00:00")
    assert resp.audit_year is None
