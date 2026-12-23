"""附件证据属性（来源 / 取得日期 / 提供方 / 关键证据）读写端点，以及底稿证据放行。

- GET    /api/projects/{project_id}/attachment-evidence-metadata   — 本项目附件的证据属性与完整状态
- PATCH  /api/attachments/{attachment_id}/evidence-metadata         — 补齐 / 修改证据属性
- POST   /api/projects/{project_id}/evidence-waivers                — 合伙人把一组底稿的某类证据标为线下留存 / 不适用
- DELETE /api/projects/{project_id}/evidence-waivers                — 撤销放行

关联正式证据（EvidenceRef）前，元数据完整门要求 ``metadata_status == 'complete'``；
此前平台没有补齐入口 ⇒ 任何附件都关联不了（见 ``services/attachment_evidence_metadata``）。
放行口径见 ``services/workpaper_evidence_waivers``（spec attachment-evidence-policy-closure R3）。
"""
from __future__ import annotations

from datetime import date
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access
from app.models.attachment_models import Attachment
from app.models.core import User
from app.services import attachment_evidence_metadata as evidence_metadata
from app.services import workpaper_evidence_waivers as waivers
from app.services.attachment_access import assert_linked_workpapers_writable, load_attachment
from app.services.wp_visibility.entry_integration import enforce_attachment_wp_visibility, gate_wp

router = APIRouter(tags=["attachments"])


class EvidenceMetadataBody(BaseModel):
    source_type: str | None = Field(None, max_length=50)
    provider: str | None = Field(None, max_length=200)
    obtained_date: date | None = None
    is_key_evidence: bool = False


@router.get("/api/projects/{project_id}/attachment-evidence-metadata")
async def list_attachment_evidence_metadata(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    rows = (await db.execute(sa.select(Attachment).where(
        Attachment.project_id == project_id,
        Attachment.is_deleted == sa.false(),
    ).order_by(Attachment.created_at.desc()))).scalars().all()
    return {
        "source_type_options": list(evidence_metadata.SOURCE_TYPE_OPTIONS),
        "items": [evidence_metadata.projection(att) for att in rows],
    }


@router.patch("/api/attachments/{attachment_id:uuid}/evidence-metadata")
async def update_attachment_evidence_metadata(
    attachment_id: UUID,
    body: EvidenceMetadataBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按附件真实所属项目判 edit（``assert_project_permission`` 含归档 423），关联底稿须可见且可写
    —— 与「确认识别结果」同一组门。"""
    att = await load_attachment(db, attachment_id)
    await assert_project_permission(db, current_user, att.project_id, "edit")
    # 可见性探针按读族登记的 GET 查，可写另由下一行判；传 POST 时九维键永不命中 ⇒ 关联了底稿的附件恒 404
    await enforce_attachment_wp_visibility(
        db, current_user, attachment_id=attachment_id,
        action="attach_read", method="GET", entrypoint="attachment.read",
    )
    await assert_linked_workpapers_writable(db, attachment_id)
    try:
        result = evidence_metadata.apply(
            att,
            source_type=body.source_type,
            provider=body.provider,
            obtained_date=body.obtained_date,
            is_key_evidence=body.is_key_evidence,
        )
    except evidence_metadata.EvidenceMetadataError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await db.commit()
    return result


class EvidenceWaiverBody(BaseModel):
    wp_id: UUID
    evidence_type: str = Field(..., min_length=1, max_length=40)
    kind: str = Field(..., min_length=1, max_length=20)
    reason: str = Field("", max_length=1000)


async def _gate_waiver_target(db: AsyncSession, user: User, project_id: UUID, wp_id: UUID) -> None:
    """项目可编辑（含归档 423）+ 底稿对当前用户可见（不可见统一 404）；合伙人级判定在服务层。

    底稿附件视图的 ``can_waive_evidence`` 按同一项目级判定 + ``_partner_role`` 算（``waivers.can_waive_evidence``），
    改这里的项目级判定须同步改那里。
    """
    await assert_project_permission(db, user, project_id, "edit")
    await gate_wp(
        db, user,
        entrypoint="attachment.read", action="attach_read", method="GET",
        wp_id=wp_id, entry_family="attachment",
    )


@router.post("/api/projects/{project_id}/evidence-waivers")
async def create_evidence_waiver(
    project_id: UUID,
    body: EvidenceWaiverBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _gate_waiver_target(db, current_user, project_id, body.wp_id)
    try:
        result = await waivers.create_waiver(
            db, user=current_user, project_id=project_id, wp_id=body.wp_id,
            evidence_type=body.evidence_type, kind=body.kind, reason=body.reason,
        )
        await db.commit()
    except waivers.EvidenceWaiverError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail())
    except IntegrityError:
        # 两人同时放行同一项：部分唯一索引 idx_cga_active（同项目 + 年度 + check_name 只留一条有效记录）
        # 拦下后到的那个，flush 或 commit 时都可能抛 ⇒ 回滚后 409，不再 500
        await db.rollback()
        raise HTTPException(status_code=409, detail={
            "error_code": "EVIDENCE_WAIVER_CONFLICT", "message": "同一项证据刚被其他人放行或撤销，请刷新后重试",
        })
    return result


@router.delete("/api/projects/{project_id}/evidence-waivers")
async def revoke_evidence_waiver(
    project_id: UUID,
    wp_id: UUID = Query(...),
    evidence_type: str = Query(..., min_length=1, max_length=40),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _gate_waiver_target(db, current_user, project_id, wp_id)
    try:
        result = await waivers.revoke_waiver(
            db, user=current_user, project_id=project_id, wp_id=wp_id, evidence_type=evidence_type,
        )
    except waivers.EvidenceWaiverError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail())
    await db.commit()
    return result
