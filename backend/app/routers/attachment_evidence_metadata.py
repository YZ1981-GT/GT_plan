"""附件证据属性（来源 / 取得日期 / 提供方 / 关键证据）读写端点。

- GET   /api/projects/{project_id}/attachment-evidence-metadata   — 本项目附件的证据属性与完整状态
- PATCH /api/attachments/{attachment_id}/evidence-metadata         — 补齐 / 修改证据属性

关联正式证据（EvidenceRef）前，元数据完整门要求 ``metadata_status == 'complete'``；
此前平台没有补齐入口 ⇒ 任何附件都关联不了（见 ``services/attachment_evidence_metadata``）。
"""
from __future__ import annotations

from datetime import date
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access
from app.models.attachment_models import Attachment
from app.models.core import User
from app.services import attachment_evidence_metadata as evidence_metadata
from app.services.attachment_access import assert_linked_workpapers_writable, load_attachment
from app.services.wp_visibility.entry_integration import enforce_attachment_wp_visibility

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
    await enforce_attachment_wp_visibility(
        db, current_user, attachment_id=attachment_id,
        action="attach_read", method="POST", entrypoint="attachment.read",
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
