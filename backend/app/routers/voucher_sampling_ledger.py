"""项目抽凭台账（spec voucher-sampling-ledger-evidence）。

GET  /api/projects/{project_id}/sampling/ledger                  — 台账；batch_ids 为空 = 汇总全部抽凭表
GET  /api/projects/{project_id}/sampling/ledger/export           — 同口径 Excel
POST /api/projects/{project_id}/sampling/ledger/attachments/match — 按文件名匹配凭证（不上传字节）
POST /api/projects/{project_id}/sampling/ledger/attachments      — 上传一份电子凭证，挂到抽中它的每张底稿
POST /api/projects/{project_id}/sampling/ledger/recognize        — 识别一张凭证的电子凭证并填进抽凭表
POST /api/projects/{project_id}/sampling/ledger/rows/delete      — 从抽凭表删除凭证行（台账随之减少）
"""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import require_project_access
from app.models.core import User
from app.services.formula_management.delivery_export import content_disposition_attachment
from app.services.voucher_sampling_ledger import build_ledger, collect, match_vouchers
from app.services.voucher_sampling_ledger_delete import DeleteTarget, delete_rows
from app.services.voucher_sampling_ledger_evidence import attach_file, recognize_voucher
from app.services.voucher_sampling_ledger_export import build_workbook, export_file_name
from app.services.voucher_sampling_ledger_match import match_file
from app.services.workpaper_evidence_intake import read_upload_limited

router = APIRouter(prefix="/api/projects/{project_id}/sampling/ledger", tags=["sampling"])

_MAX_BATCHES = 200
_MAX_FILES = 500
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _batch_ids(raw: str | None) -> list[UUID]:
    parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
    if len(parts) > _MAX_BATCHES:
        raise HTTPException(status_code=400, detail=f"一次最多 {_MAX_BATCHES} 个批次")
    try:
        return [UUID(p) for p in dict.fromkeys(parts)]
    except ValueError:
        raise HTTPException(status_code=400, detail="批次号格式错误")


@router.get("")
async def get_ledger(
    project_id: UUID,
    batch_ids: str | None = Query(None, description="逗号分隔的一键抽凭批次号；空 = 汇总全部抽凭表"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    return await build_ledger(db, project_id, current_user, batch_ids=_batch_ids(batch_ids))


@router.get("/export")
async def export_ledger(
    project_id: UUID,
    batch_ids: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    ledger = await build_ledger(db, project_id, current_user, batch_ids=_batch_ids(batch_ids))
    name = (await db.execute(
        sa.text("SELECT name FROM projects WHERE id = :pid"), {"pid": str(project_id)},
    )).scalar() or "项目"
    content = build_workbook(ledger, project_name=str(name))
    file_name = export_file_name(str(name), ledger["scope"])
    return Response(
        content=content, media_type=_XLSX,
        headers={"Content-Disposition": content_disposition_attachment(file_name, ascii_fallback="sampling_ledger.xlsx")},
    )


class MatchRequest(BaseModel):
    file_names: list[str] = Field(default_factory=list, max_length=_MAX_FILES)
    batch_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_BATCHES)


@router.post("/attachments/match")
async def match_attachments(
    project_id: UUID,
    body: MatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    collected = await collect(db, project_id, current_user, batch_ids=body.batch_ids or None)
    vouchers = match_vouchers(collected.places)
    items = []
    for name in body.file_names:
        m = match_file(str(name)[:255], vouchers)
        items.append({
            "file_name": m.file_name,
            "status": m.status,
            "voucher_key": m.voucher_key,
            "reason": m.reason,
            "candidates": [{"key": v.key, "label": v.label} for v in m.candidates],
        })
    return {"items": items, "vouchers": [{"key": v.key, "label": v.label} for v in vouchers]}


@router.post("/attachments")
async def upload_attachment(
    project_id: UUID,
    file: UploadFile = File(...),
    voucher_key: str = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    content = await read_upload_limited(file)
    return await attach_file(
        db, project_id, current_user, voucher_key=voucher_key,
        file_name=(file.filename or "电子凭证").strip()[:255], content=content,
    )


class DeleteRow(BaseModel):
    wp_id: UUID
    entry_id: str = Field(..., min_length=1, max_length=64)
    container: str = Field("", max_length=64)
    index: int = Field(..., ge=0)
    line_fp: str = Field("", max_length=600)
    row_id: str = Field("", max_length=200)


class DeleteRequest(BaseModel):
    rows: list[DeleteRow] = Field(..., min_length=1, max_length=_MAX_FILES)
    force: bool = False


@router.post("/rows/delete")
async def delete_ledger_rows(
    project_id: UUID,
    body: DeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    targets = [
        DeleteTarget(wp_id=str(r.wp_id), entry_id=r.entry_id, container=r.container, index=r.index,
                     line_fp=r.line_fp, row_id=r.row_id)
        for r in body.rows
    ]
    return await delete_rows(db, project_id, current_user, targets, force=body.force)


class RecognizeRequest(BaseModel):
    voucher_key: str = Field(..., max_length=600)


@router.post("/recognize")
async def recognize(
    project_id: UUID,
    body: RecognizeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    return await recognize_voucher(db, project_id, current_user, voucher_key=body.voucher_key)
