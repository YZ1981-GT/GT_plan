"""知识文档属性读写（spec knowledge-retrieval-quality R3.3）。

读与预览同一套 ``_authorize_document_read``（不可读 404，不泄露存在性）。
写与改名同一套版本链管理权，另加只读角色上界。service 不 commit，由本路由提交。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user
from app.models.core import User
from app.models.knowledge_models import KnowledgeDocument
from app.routers.knowledge_folders import (
    _assert_chain_manageable,
    _authorize_document_read,
    _document_chain,
    _require_write_role,
)
from app.services.knowledge_access_policy import KnowledgeWritePolicy
from app.services.knowledge_doc_metadata import apply_metadata, metadata_view, validate_metadata
from app.services.wp_visibility.denial import ExternalNotFound

router = APIRouter(prefix="/api/knowledge-library", tags=["知识库管理"])


def _can_manage(subject, resource, current_user: User) -> bool:
    return KnowledgeWritePolicy.can_manage(
        subject,
        visible=True,
        owner_id=resource.created_by,
        role=getattr(current_user, "role", None),
    )


@router.get("/documents/{doc_id}/metadata")
async def get_document_metadata(
    doc_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """读文档属性。不可读（含不存在、已删除）与预览一样 404。"""
    subject, resource = await _authorize_document_read(db, current_user, doc_id)
    doc = await db.get(KnowledgeDocument, doc_id)
    return metadata_view(doc, _can_manage(subject, resource, current_user))


@router.put("/documents/{doc_id}/metadata")
async def update_document_metadata(
    doc_id: UUID,
    payload: Any = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """改文档属性，写入整条版本链。未出现的键保持原值；null / 空白清空。入参错 422。"""
    subject, _resource = await _authorize_document_read(db, current_user, doc_id)
    chain = await _document_chain(db, doc_id)
    if not chain:
        raise ExternalNotFound()
    _assert_chain_manageable(chain, subject, current_user)
    _require_write_role(current_user)
    try:
        values = validate_metadata(payload, currents=chain)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for version in chain:
        apply_metadata(version, values)
    await db.commit()
    target = next((version for version in chain if version.id == doc_id), chain[0] if chain else None)
    return metadata_view(target, True)
