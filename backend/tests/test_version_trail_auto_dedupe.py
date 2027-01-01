"""编辑后自动快照（snapshot_type='auto'）内容与上一份相同就不再建（spec page-4xx-and-open-without-write R4.5）。

每张底稿只留 5 份快照。B50 真实保存实测：保存失败（422）后宿主照样排了自动快照，建出一份「无变更」，
挤掉了最旧的一份。G8/G10/G12/G14/H10 等宿主在编辑时就排快照、不看保存结果，后端在这里统一兜住。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.version_trail_service import VersionTrailService

PREV_ID = uuid.uuid4()
USER = uuid.uuid4()
ROWS = [
    {"item_id": "B50-a", "conclusion": "Y", "remark": None, "wp_ref": None},
    {"item_id": "B50-b", "conclusion": None, "remark": "备注", "wp_ref": None},
]


def _result(*, all_rows=None, first=None):
    r = MagicMock()
    r.mappings.return_value.all.return_value = all_rows or []
    r.mappings.return_value.first.return_value = first
    return r


def _prev(data):
    return {
        "id": PREV_ID, "snapshot_type": "auto", "description": "编辑后自动快照", "change_summary": "修改1个字段",
        "item_count": len(data), "data_size_bytes": 100, "user_id": USER,
        "created_at": datetime(2026, 12, 30, 10, 0, 0), "data_json": data,
    }


async def _create(current, prev, snapshot_type="auto"):
    db = AsyncMock()
    db.execute.side_effect = [
        _result(all_rows=current), _result(first=prev), _result(first={"cnt": 1}),
    ]
    db.add = MagicMock()
    db.flush = AsyncMock()
    with patch("app.services.version_trail_service.WorkpaperSnapshot") as snap:
        inst = MagicMock(
            id=uuid.uuid4(), snapshot_type=snapshot_type, description="d", change_summary=None,
            item_count=len(current), data_size_bytes=1, user_id=USER, created_at=datetime(2026, 12, 30, 11),
        )
        snap.return_value = inst
        meta = await VersionTrailService.create_snapshot(
            db=db, project_id=uuid.uuid4(), workpaper_id=uuid.uuid4(), user_id=USER,
            snapshot_type=snapshot_type, description="编辑后自动快照",
        )
    return db, meta, snap


@pytest.mark.asyncio
async def test_auto_identical_to_previous_returns_previous_without_insert():
    # 顺序不同、内容相同（查询不带 ORDER BY）
    db, meta, snap = await _create(list(reversed(ROWS)), _prev(ROWS))
    assert meta.id == PREV_ID
    snap.assert_not_called()
    db.add.assert_not_called()
    # 只读了当前内容与上一份，没有走生命周期清理（不会删旧快照）
    assert db.execute.await_count == 2


_NEW = {"item_id": "B50-c", "conclusion": "Y", "remark": None, "wp_ref": None}


@pytest.mark.asyncio
@pytest.mark.parametrize(("current", "summary"), [
    ([dict(ROWS[0], conclusion="N"), ROWS[1]], "修改1个字段"),
    ([*ROWS, _NEW], "新增1项"),
    ([ROWS[0]], "删除1项"),
])
async def test_auto_with_changes_still_inserts(current, summary):
    db, meta, snap = await _create(current, _prev(ROWS))
    snap.assert_called_once()
    assert snap.call_args.kwargs["change_summary"] == summary
    db.add.assert_called_once()
    assert meta.id != PREV_ID


@pytest.mark.asyncio
async def test_sampling_snapshot_identical_to_previous_is_not_rebuilt():
    """抽凭写前快照同理：预检后确认、撤销后重抽时内容常与上一份相同（spec voucher-sampling-batch-hardening R3.3）。"""
    db, meta, snap = await _create(ROWS, _prev(ROWS), snapshot_type="auto_sampling")
    assert meta.id == PREV_ID
    snap.assert_not_called()
    db.add.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["manual", "auto_import", "review_sign", "status_change"])
async def test_other_types_insert_even_if_identical(kind):
    db, _meta, snap = await _create(ROWS, _prev(ROWS), snapshot_type=kind)
    snap.assert_called_once()
    assert snap.call_args.kwargs["change_summary"] == "无变更"
    db.add.assert_called_once()


@pytest.mark.asyncio
async def test_auto_without_previous_inserts():
    db, _meta, snap = await _create(ROWS, None)
    snap.assert_called_once()
    db.add.assert_called_once()
