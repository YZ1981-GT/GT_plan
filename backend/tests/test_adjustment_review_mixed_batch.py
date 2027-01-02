"""调整分录混批提交：复核人逐笔按风险分配（spec real-project-eval-defect-closure R6）。

2026-12-22 重药安徽实测：一批里同时有 2,000 元（经理级）和 10 万元（合伙人级）两笔，原实现只要批内有一笔
合伙人级就把整批复核人收窄成合伙人 ⇒ 经理级那笔经理批不了（NOT_ASSIGNED_REVIEWER）。现按每笔风险分别派：
经理级派给全部所选复核人，合伙人级只派给其中的合伙人；每个复核人一条通知，只列派给他的分录。

夹具复用 ``test_adjustment_review_flow``（SQLite 内存库 + 真请求 + 真实鉴权链）。
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.models.adjustment_review_models import AdjustmentReviewTask
from app.models.audit_platform_models import Materiality, ReviewStatus
from app.models.base import PermissionLevel, UserRole
from app.models.core import Notification
from app.services import notification_types as nt
from tests.test_adjustment_review_flow import YEAR, _entry, _member, _status, _url, _user

pytest_plugins = ["tests.test_adjustment_review_flow"]


async def _materiality(db, w, by) -> None:
    """执行重要性 100：金额 ≥100 为合伙人级，60 为经理级（高于明显微小 50）。"""
    db.add(Materiality(
        project_id=w.pid, year=YEAR, benchmark_type="revenue",
        benchmark_amount=Decimal("10000"), overall_percentage=Decimal("10"),
        overall_materiality=Decimal("1000"), performance_ratio=Decimal("10"),
        performance_materiality=Decimal("100"), trivial_ratio=Decimal("5"),
        trivial_threshold=Decimal("50"), calculated_by=by.id,
    ))
    await db.commit()


async def _partner(db, w, name: str):
    partner = await _user(db, name, UserRole.partner)
    await _member(db, w.pid, partner, "partner", PermissionLevel.edit)
    await db.commit()
    return partner


async def _task(db, gid: str) -> AdjustmentReviewTask:
    return (await db.execute(sa.select(AdjustmentReviewTask).where(
        AdjustmentReviewTask.entry_group_id == uuid.UUID(gid),
    ))).scalar_one()


async def _submitted_notes(db) -> dict[str, list[list[str]]]:
    """接收人 → 每条「待复核」通知列出的分录组（按写入顺序）。"""
    rows = (await db.execute(
        sa.select(Notification.recipient_id, Notification.notification_metadata)
        .where(Notification.message_type == nt.ADJ_REVIEW_SUBMITTED)
        .order_by(Notification.created_at)
    )).all()
    out: dict[str, list[list[str]]] = {}
    for recipient, meta in rows:
        out.setdefault(str(recipient), []).append(sorted((meta or {}).get("entry_group_ids") or []))
    return out


@pytest.mark.asyncio
async def test_mixed_batch_assigns_reviewers_per_entry(db, world):
    w = world
    partner = await _partner(db, w, "partner_mixed")
    await _materiality(db, w, partner)
    small, large = await _entry(db, w, "60"), await _entry(db, w, "100")

    w.current = w.preparer
    resp = await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [small, large], "reviewer_ids": [str(w.reviewer.id), str(partner.id)],
    })
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["succeeded"]) == 2 and resp.json()["failed"] == []

    small_task, large_task = await _task(db, small), await _task(db, large)
    assert small_task.required_level == "manager"
    assert small_task.assigned_reviewer_ids == sorted([str(w.reviewer.id), str(partner.id)])
    assert large_task.required_level == "partner"
    assert large_task.assigned_reviewer_ids == [str(partner.id)]

    # 每人一条通知，只列派给他的分录
    assert await _submitted_notes(db) == {
        str(w.reviewer.id): [[small]],
        str(partner.id): [sorted([small, large])],
    }
    names = {n["user_id"] for n in resp.json()["notified"]}
    assert names == {str(w.reviewer.id), str(partner.id)}

    # 经理批得了经理级那笔（原实现：NOT_ASSIGNED_REVIEWER）；合伙人级那笔不归他
    w.current = w.reviewer
    out = await w.client.post(_url(w, "/review-batch"), json={
        "entry_group_ids": [small, large], "status": "approved",
    })
    body = out.json()
    assert [s["entry_group_id"] for s in body["succeeded"]] == [small], out.text
    assert [(f["entry_group_id"], f["error_code"]) for f in body["failed"]] == [(large, "NOT_ASSIGNED_REVIEWER")]
    assert await _status(db, small) == ReviewStatus.approved
    assert await _status(db, large) == ReviewStatus.pending_review


@pytest.mark.asyncio
async def test_mixed_batch_without_partner_rejects_whole_batch(db, world):
    w = world
    partner = await _partner(db, w, "partner_absent")
    await _materiality(db, w, partner)
    small, large = await _entry(db, w, "60"), await _entry(db, w, "100")

    w.current = w.preparer
    resp = await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [small, large], "reviewer_ids": [str(w.reviewer.id)],
    })
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["error_code"] == "PARTNER_REVIEWER_REQUIRED"
    assert await _status(db, small) == ReviewStatus.draft, "整批不提交，经理级那笔也不单独提交"
    assert await _status(db, large) == ReviewStatus.draft
    assert (await db.execute(sa.select(sa.func.count()).select_from(AdjustmentReviewTask))).scalar_one() == 0


@pytest.mark.asyncio
async def test_partner_submitting_own_material_entry_needs_another_partner(db, world):
    """合伙人自己提交合伙人级分录：自己不能复核自己，所选里没有别的合伙人 ⇒ PARTNER_REVIEWER_REQUIRED。"""
    w = world
    partner = await _partner(db, w, "partner_self")
    await _materiality(db, w, partner)
    large = await _entry(db, w, "100", creator=partner)

    w.current = partner
    resp = await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [large], "reviewer_ids": [str(partner.id), str(w.reviewer.id)],
    })
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["error_code"] == "PARTNER_REVIEWER_REQUIRED"
    assert await _status(db, large) == ReviewStatus.draft

    other = await _partner(db, w, "partner_other")
    ok = await w.client.post(_url(w, "/submit-review"), json={
        "entry_group_ids": [large], "reviewer_ids": [str(partner.id), str(other.id), str(w.reviewer.id)],
    })
    assert ok.status_code == 200, ok.text
    assert (await _task(db, large)).assigned_reviewer_ids == [str(other.id)]
