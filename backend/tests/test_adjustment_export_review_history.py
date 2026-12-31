"""调整分录导出「复核历史」页：状态中文、人员显示姓名（spec trim-review-pending-decisions R2.3）。"""
from __future__ import annotations

import io
from uuid import uuid4

import openpyxl
import pytest

from app.services import adjustment_export_service as svc


def _history():
    reviewer, submitter, decider, unknown = (str(uuid4()) for _ in range(4))
    task = {
        "task_id": str(uuid4()), "status": "stale", "required_level": "manager", "revision": 2,
        "group_content_revision": 1, "assigned_reviewer_ids": [reviewer, unknown], "submitted_by": submitter,
        "submitted_at": "2026-12-31T09:00:00", "submit_note": None, "decided_by": decider,
        "decided_at": "2026-12-31T09:10:00", "decision_reason": "已撤回复核：金额有误",
    }
    names = {reviewer: "张三", submitter: "李四", decider: "王五"}
    return {str(uuid4()): [task]}, task, names, unknown


@pytest.mark.asyncio
async def test_attach_review_names_falls_back_to_id(monkeypatch):
    history, task, names, unknown = _history()
    seen: list = []

    async def fake_display_names(db, ids):
        seen.extend(ids)
        return names

    import app.services.adjustment_hall_notify as notify

    monkeypatch.setattr(notify, "display_names", fake_display_names)
    before = dict(task)
    await svc._attach_review_names(object(), history)
    assert task["assigned_reviewer_names"] == ["张三", unknown]
    assert (task["submitted_by_name"], task["decided_by_name"]) == ("李四", "王五")
    assert set(seen) == {*task["assigned_reviewer_ids"], task["submitted_by"], task["decided_by"]}
    # 原有的 id 字段不变（其他读者按 id）
    assert {k: task[k] for k in before} == before


def _review_sheet(task: dict) -> list:
    projection = {"aje": [{"adjustment_no": "AJE-1", "review_history": [task], "line_items": []}], "rje": []}
    wb = openpyxl.load_workbook(io.BytesIO(svc.export_excel(projection, 2025).getvalue()))
    return [c.value for c in wb["复核历史"][2]]


@pytest.mark.asyncio
async def test_review_sheet_writes_names_and_chinese_status(monkeypatch):
    history, task, names, unknown = _history()

    async def fake_display_names(db, ids):
        return names

    import app.services.adjustment_hall_notify as notify

    monkeypatch.setattr(notify, "display_names", fake_display_names)
    without = _review_sheet(dict(task))
    assert without[2] == "已作废" and without[5] == task["submitted_by"]  # 不带姓名时照旧写 id
    await svc._attach_review_names(object(), history)
    row = _review_sheet(task)
    assert row[2] == "已作废" and row[4] == f"张三、{unknown}" and row[5] == "李四" and row[8] == "王五"
    assert row[10] == "已撤回复核：金额有误"


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt,expected", [("excel", True), ("json", False)])
async def test_export_route_requests_names_only_for_excel(monkeypatch, fmt, expected):
    from types import SimpleNamespace

    from app.routers import adjustments as adj_router

    calls: list[bool] = []

    async def fake_projection(db, project_id, year, *, with_names=False):
        calls.append(with_names)
        return {"aje": [], "rje": [], "aje_count": 0, "rje_count": 0, "total_count": 0}

    monkeypatch.setattr(svc, "build_full_projection", fake_projection)
    await adj_router.export_adjustment_summary(project_id=uuid4(), year=2025, format=fmt, db=object(),
                                               current_user=SimpleNamespace(id=uuid4()))
    assert calls == [expected]
