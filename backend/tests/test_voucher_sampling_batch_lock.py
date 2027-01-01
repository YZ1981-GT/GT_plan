"""一键抽凭遇到底稿开着（有效编辑锁）：确认写入跳过该表不写库，预检只提示（spec voucher-sampling-batch-hardening R9）。"""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import voucher_sampling_batch as batch

PID = uuid4()
WP_ID = uuid4()
LOCK = SimpleNamespace(holder_name="张三", heartbeat_at=datetime(2027, 1, 1, 6, 5, tzinfo=timezone.utc))


def _db():
    return SimpleNamespace(execute=AsyncMock(side_effect=[
        Mock(first=lambda: (2025, date(2025, 12, 31))),
        Mock(first=lambda: (str(WP_ID),)),
        Mock(first=lambda: None),
        Mock(first=lambda: None),
    ]), begin_nested=AsyncMock())


def _sample() -> dict:
    return {"voucher_no": "记-1", "voucher_date": "2025-06-01", "debit_amount": "10", "credit_amount": None,
            "summary": "测试", "line_fp": "a", "voucher_key": "k-1", "counterpart_account": "1002"}


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    monkeypatch.setattr(batch, "project_phase", AsyncMock(return_value="final"))
    from app.services import voucher_sampling_batch_plan as batch_plan

    async def planned(**kwargs):
        return batch_plan.Extracted([_sample()], 10, {"population_count": 10}, seed=1,
                                    plan_resolved={"method": "random"})

    monkeypatch.setattr(batch_plan, "planned_extract", planned)
    fill = AsyncMock()
    monkeypatch.setattr(batch, "stage_cutoff_fill", fill)
    return fill


@pytest.mark.asyncio
async def test_confirm_skips_locked_workpaper_without_writing(monkeypatch, patched):
    lookup = AsyncMock(return_value=LOCK)
    monkeypatch.setattr(batch, "find_active_lock", lookup)
    with pytest.raises(HTTPException) as err:
        await batch._process_target(PID, batch.BatchRunRequest(item_id="K1-12-voucher-check", wp_id=WP_ID, sample_size=5),
                                    _db(), SimpleNamespace(id=uuid4()), preview=False)
    assert err.value.status_code == 409
    assert "张三" in err.value.detail and "未写入" in err.value.detail
    lookup.assert_awaited_once()
    assert lookup.await_args.args[1:] == ("workpaper", str(WP_ID))
    patched.assert_not_awaited()


@pytest.mark.asyncio
async def test_preview_reports_lock_but_still_previews(monkeypatch, patched):
    monkeypatch.setattr(batch, "find_active_lock", AsyncMock(return_value=LOCK))
    result = await batch._process_target(PID, batch.BatchRunRequest(item_id="K1-12-voucher-check", wp_id=WP_ID, sample_size=5),
                                         _db(), SimpleNamespace(id=uuid4()), preview=True)
    assert result["ok"] and result["sample_count"] == 1
    assert "张三" in result["lock_note"] and "正在编辑" in result["lock_note"]
    patched.assert_not_awaited()


@pytest.mark.asyncio
async def test_preview_without_lock_has_no_note(monkeypatch, patched):
    monkeypatch.setattr(batch, "find_active_lock", AsyncMock(return_value=None))
    result = await batch._process_target(PID, batch.BatchRunRequest(item_id="K1-12-voucher-check", wp_id=WP_ID, sample_size=5),
                                         _db(), SimpleNamespace(id=uuid4()), preview=True)
    assert result["ok"] and "lock_note" not in result
