"""同步批量导出的 ZIP、基线与事务边界。"""
from __future__ import annotations

import io
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.routers import wp_bulk_router
from app.services.bulk_tab.bulk_export_service import BulkExportResult
from app.services.bulk_tab.incremental_baseline import BaselineUpdate


class _Db:
    def __init__(self, events: list[str], *, commit_error: Exception | None = None):
        self.events = events
        self.commit_error = commit_error
        self.commit_calls = 0
        self.rollback_calls = 0

    async def commit(self):
        self.events.append("commit")
        self.commit_calls += 1
        if self.commit_error:
            raise self.commit_error

    async def rollback(self):
        self.events.append("rollback")
        self.rollback_calls += 1


def _project():
    return SimpleNamespace(
        name="测试项目",
        short_name="测试",
        audit_year=2025,
    )


def _allow_filter(*_args, **_kwargs):
    async def _allow(_wp_id, _sheet_code):
        return True

    return _allow


@pytest.mark.asyncio
async def test_sync_data_commits_baseline_after_zip_generation(monkeypatch):
    events: list[str] = []
    db = _Db(events)
    project_id = uuid.uuid4()
    update = BaselineUpdate("now", {"addr": "hash"})

    async def _export(**_kwargs):
        events.append("export")
        return BulkExportResult(io.BytesIO(b"zip"), update)

    async def _persist(session, pid, actual_update):
        assert session is db
        assert pid == project_id
        assert actual_update is update
        events.append("persist")

    monkeypatch.setattr(wp_bulk_router, "_load_project_meta", AsyncMock(return_value=(_project(), 2025)))
    monkeypatch.setattr(wp_bulk_router, "make_bulk_visible_filter", _allow_filter)
    monkeypatch.setattr(
        "app.services.bulk_tab.bulk_export_service.export_with_baseline",
        _export,
    )
    monkeypatch.setattr(
        "app.services.bulk_tab.incremental_baseline.persist_incremental_baseline",
        _persist,
    )

    response = await wp_bulk_router.bulk_export_data(
        project_id,
        wp_bulk_router.ExportDataRequest(cycles=["D"], incremental=True),
        SimpleNamespace(username="tester"),
        db,
    )

    assert response.media_type == "application/zip"
    assert events == ["export", "persist", "commit"]
    assert db.rollback_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_at", ["export", "persist", "commit"])
async def test_sync_data_failure_rolls_back_and_never_returns_stream(monkeypatch, failure_at):
    events: list[str] = []
    db = _Db(
        events,
        commit_error=RuntimeError("commit failed") if failure_at == "commit" else None,
    )
    update = BaselineUpdate("now", {"addr": "hash"})

    async def _export(**_kwargs):
        events.append("export")
        if failure_at == "export":
            raise RuntimeError("export failed")
        return BulkExportResult(io.BytesIO(b"zip"), update)

    async def _persist(*_args):
        events.append("persist")
        if failure_at == "persist":
            raise RuntimeError("persist failed")

    monkeypatch.setattr(wp_bulk_router, "_load_project_meta", AsyncMock(return_value=(_project(), 2025)))
    monkeypatch.setattr(wp_bulk_router, "make_bulk_visible_filter", _allow_filter)
    monkeypatch.setattr(
        "app.services.bulk_tab.bulk_export_service.export_with_baseline",
        _export,
    )
    monkeypatch.setattr(
        "app.services.bulk_tab.incremental_baseline.persist_incremental_baseline",
        _persist,
    )

    with pytest.raises(RuntimeError, match=failure_at):
        await wp_bulk_router.bulk_export_data(
            uuid.uuid4(),
            wp_bulk_router.ExportDataRequest(cycles=["D"]),
            SimpleNamespace(username="tester"),
            db,
        )

    assert events[-1] == "rollback"
    assert db.rollback_calls == 1
    if failure_at != "commit":
        assert db.commit_calls == 0


@pytest.mark.asyncio
async def test_sync_template_does_not_commit_or_touch_data_baseline(monkeypatch):
    events: list[str] = []
    db = _Db(events)

    async def _export(**_kwargs):
        events.append("template-export")
        return io.BytesIO(b"zip")

    persist = AsyncMock(side_effect=AssertionError("模板导出不得写数据基线"))
    monkeypatch.setattr(wp_bulk_router, "_load_project_meta", AsyncMock(return_value=(_project(), 2025)))
    monkeypatch.setattr(wp_bulk_router, "make_bulk_visible_filter", _allow_filter)
    monkeypatch.setattr("app.services.bulk_tab.bulk_export_service.export", _export)
    monkeypatch.setattr(
        "app.services.bulk_tab.incremental_baseline.persist_incremental_baseline",
        persist,
    )

    response = await wp_bulk_router.bulk_export_templates(
        uuid.uuid4(),
        wp_bulk_router.ExportTemplatesRequest(cycles=["D"]),
        SimpleNamespace(username="tester"),
        db,
    )

    assert response.media_type == "application/zip"
    assert events == ["template-export"]
    assert db.commit_calls == 0
    assert db.rollback_calls == 0
    persist.assert_not_awaited()
