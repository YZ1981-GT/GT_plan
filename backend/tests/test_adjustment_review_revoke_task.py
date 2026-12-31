"""撤回复核把已批准的复核任务作废（spec trim-review-pending-decisions R2）。

夹具复用 ``test_adjustment_review_flow``（SQLite 内存库 + 真请求 + 真实鉴权链）。原文件已到 800 行门禁，新例单列。
"""
from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.models.adjustment_review_models import AdjustmentReviewTask
from tests.test_adjustment_review_flow import _entry, _url, db, world  # noqa: F401  db / world 是夹具


@pytest.mark.asyncio
async def test_revoke_voids_the_approved_task_keeping_the_approver(db, world):
    """撤回复核后复核任务不再是「已批准」：改为作废，批准人与批准时间保留；可以重新提交。"""
    w = world
    gid = await _entry(db, w)
    w.current = w.preparer
    await w.client.post(_url(w, "/submit-review"), json={"entry_group_ids": [gid]})
    w.current = w.reviewer
    assert (await w.client.post(_url(w, f"/{gid}/review"), json={"status": "approved"})).status_code == 200

    async def _tasks():
        # 只取列值（不取 ORM 对象、不 expire 会话：会话与被测应用共用）
        return (await db.execute(sa.select(
            AdjustmentReviewTask.status, AdjustmentReviewTask.decided_by,
            sa.cast(AdjustmentReviewTask.decided_at, sa.String), AdjustmentReviewTask.decision_reason,
        ).where(AdjustmentReviewTask.entry_group_id == uuid.UUID(gid))
         .order_by(AdjustmentReviewTask.submitted_at).execution_options(populate_existing=True))).all()

    [(status, approver, approved_at, _reason)] = await _tasks()
    assert status == "approved"
    resp = await w.client.post(_url(w, f"/{gid}/revoke-review"), json={"reason": "期后事项需重估"})
    assert resp.status_code == 200, resp.text
    [(status, decided_by, decided_at, reason)] = await _tasks()
    assert status == "stale" and reason == "已撤回复核：期后事项需重估"
    assert (decided_by, decided_at) == (approver, approved_at), "批准人与批准时间保留"

    w.current = w.preparer
    assert (await w.client.post(_url(w, "/submit-review"), json={"entry_group_ids": [gid]})).status_code == 200
    assert [row[0] for row in await _tasks()] == ["stale", "pending"]
