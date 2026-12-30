"""项目抽凭台账（spec voucher-sampling-ledger-evidence）。

GET  /api/projects/{project_id}/sampling/ledger                  — 台账；batch_ids 为空 = 汇总全部抽凭表
GET  /api/projects/{project_id}/sampling/ledger/export           — 同口径 Excel
POST /api/projects/{project_id}/sampling/ledger/attachments/match — 按文件名匹配凭证（不上传字节）
POST /api/projects/{project_id}/sampling/ledger/attachments      — 上传一份电子凭证，挂到抽中它的每张底稿
POST /api/projects/{project_id}/sampling/ledger/recognize        — 识别一张凭证的电子凭证并填进抽凭表
POST /api/projects/{project_id}/sampling/ledger/recognize-job    — 批量识别（耐久任务，关页面不中断）
POST /api/projects/{project_id}/sampling/ledger/adopt            — 采纳核对建议（批量只放行「是」且依据完整）
POST /api/projects/{project_id}/sampling/ledger/opened           — 记录打开过附件（不改核对列）
POST /api/projects/{project_id}/sampling/ledger/rows/delete      — 从抽凭表删除凭证行（台账随之减少）
POST /api/projects/{project_id}/sampling/ledger/drafts/check-note[/confirm]     — 单笔检查记录 AI 草稿 / 确认
POST /api/projects/{project_id}/sampling/ledger/drafts/sample-summary[/confirm] — 表级抽凭小结 AI 草稿 / 确认
GET  /api/projects/{project_id}/sampling/ledger/drafts/sample-summary           — 读一张抽凭表的小结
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
from app.services.voucher_identity import to_decimal
from app.services.voucher_sampling_ledger import build_ledger, collect, match_vouchers
from app.services.voucher_sampling_ledger_delete import DeleteTarget, delete_rows
from app.services.voucher_evidence_staging import (
    ZipRejected,
    cleanup_expired_staging,
    confirm_staged,
    stage_uploads,
    unlink_released_files,
)
from app.services.voucher_sampling_ledger_evidence import attach_file, recognize_voucher
from app.services.voucher_sampling_ledger_export import build_workbook, export_file_name
from app.services.voucher_sampling_ledger_match import match_file, match_recognized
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


class RecognizedHint(BaseModel):
    voucher_no: str = ""
    voucher_date: str = ""
    amounts: list[str] = Field(default_factory=list, max_length=20)


class MatchRequest(BaseModel):
    file_names: list[str] = Field(default_factory=list, max_length=_MAX_FILES)
    batch_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_BATCHES)
    recognized: list[RecognizedHint] = Field(default_factory=list, max_length=_MAX_FILES)


@router.post("/attachments/match")
async def match_attachments(
    project_id: UUID,
    body: MatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    collected = await collect(db, project_id, current_user, batch_ids=body.batch_ids or None)
    vouchers = match_vouchers(collected.places)
    amounts_by_key: dict[str, list] = {}
    for place in collected.places:
        if not place.key or not place.facts.amount:
            continue
        amounts_by_key.setdefault(place.key, []).append(abs(to_decimal(place.facts.amount)))
    items = []
    for index, name in enumerate(body.file_names):
        m = match_file(str(name)[:255], vouchers)
        hint = body.recognized[index] if index < len(body.recognized) else None
        if m.status == "unmatched" and hint and (hint.voucher_no or hint.voucher_date or hint.amounts):
            parsed = []
            for raw in hint.amounts:
                try:
                    parsed.append(abs(to_decimal(raw)))
                except Exception:
                    continue
            m = match_recognized(m.file_name, hint.voucher_no, hint.voucher_date, parsed, vouchers, amounts_by_key)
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


class StageConfirmGroup(BaseModel):
    pages: list[int] = Field(..., min_length=1, max_length=30)
    voucher_key: str = Field(..., min_length=1, max_length=600)


class StageConfirmRequest(BaseModel):
    attachment_id: UUID
    voucher_key: str = Field("", max_length=600)
    groups: list[StageConfirmGroup] = Field(default_factory=list, max_length=30)


@router.post("/attachments/stage")
async def stage_attachment_uploads(
    project_id: UUID,
    files: list[UploadFile] = File(...),
    batch_ids: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """先暂存并识别。不挂到凭证；压缩包超限或路径不合法则整包拒绝。"""
    if not files:
        raise HTTPException(status_code=400, detail="没有文件")
    if len(files) > _MAX_FILES:
        raise HTTPException(status_code=400, detail=f"一次最多 {_MAX_FILES} 个文件")
    try:
        result = await stage_uploads(
            db, project_id, current_user, files, batch_ids=_batch_ids(batch_ids) or None,
        )
    except ZipRejected as exc:
        raise HTTPException(status_code=400, detail=exc.reason) from exc
    await db.commit()
    return result


@router.post("/attachments/stage/confirm")
async def confirm_staged_attachment(
    project_id: UUID,
    body: StageConfirmRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """人确认之后才挂到凭证。多页 PDF 按组挂。"""
    result = await confirm_staged(
        db, project_id, current_user, attachment_id=body.attachment_id,
        voucher_key=body.voucher_key,
        groups=[{"pages": group.pages, "voucher_key": group.voucher_key} for group in body.groups],
    )
    await db.commit()
    return result


@router.post("/attachments/stage/cleanup")
async def cleanup_staged_attachments(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """删掉本项目超过 24 小时仍未确认的暂存。仍被引用的资产块留下。"""
    from datetime import datetime

    result = await cleanup_expired_staging(db, now=datetime.now().astimezone(), project_id=project_id)
    refs = result.pop("_file_refs", [])
    await db.commit()
    unlink_released_files(refs)
    return result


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


class RecognizeJobRequest(BaseModel):
    voucher_keys: list[str] = Field(..., min_length=1, max_length=200)
    operation_id: str = Field(..., min_length=8, max_length=80)


@router.post("/recognize-job")
async def recognize_job(
    project_id: UUID,
    body: RecognizeJobRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    from app.services.voucher_evidence_jobs import enqueue

    return await enqueue(db, project_id, current_user, body.operation_id.strip(), body.voucher_keys)


@router.get("/recognize-job")
async def recognize_job_status(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """本人最近一次批量识别。页面重新打开时用来接上进度。"""
    from app.models.platform_job_models import PlatformJob
    from app.services import platform_job_service as jobs
    from app.services.voucher_evidence_jobs import OPERATION

    job = await db.scalar(sa.select(PlatformJob).where(
        PlatformJob.operation == OPERATION,
        PlatformJob.project_id == project_id,
        PlatformJob.actor_id == current_user.id,
    ).order_by(PlatformJob.queued_at.desc(), PlatformJob.id.desc()).limit(1))
    return {"job": jobs.job_snapshot(job) if job is not None else None}


class AdoptRow(BaseModel):
    wp_id: UUID
    # 台账传精确位置；底稿页只有分录指纹或行号，二者给一种即可
    entry_id: str = Field("", max_length=200)
    container: str = Field("", max_length=80)
    index: int = Field(0, ge=0)
    line_fp: str = Field("", max_length=600)
    row_id: str = Field("", max_length=200)
    keys: list[str] = Field(default_factory=list, max_length=40)


class AdoptRequest(BaseModel):
    mode: str = Field("batch", pattern="^(one|batch)$")
    rows: list[AdoptRow] = Field(default_factory=list, max_length=2000)
    batch_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_BATCHES)


@router.post("/adopt")
async def adopt(
    project_id: UUID,
    body: AdoptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """单行或批量采纳核对建议。批量在服务端再校验「是 + 依据完整」，不满足的不写核对列。"""
    from app.services.voucher_check_adopt import adopt_ledger

    if any(not row.entry_id and not row.line_fp.strip() and not row.row_id.strip() for row in body.rows):
        raise HTTPException(status_code=400, detail="缺少行标识")
    targets = [
        {"wp_id": str(row.wp_id), "entry_id": row.entry_id, "container": row.container,
         "index": row.index, "line_fp": row.line_fp.strip(), "row_id": row.row_id.strip(), "keys": row.keys}
        for row in body.rows
    ]
    return await adopt_ledger(
        db, project_id, current_user, mode=body.mode, targets=targets or None, batch_ids=body.batch_ids or None,
    )


class OpenedRequest(BaseModel):
    wp_id: UUID
    line_fp: str = Field("", max_length=600)
    row_id: str = Field("", max_length=200)


@router.post("/opened")
async def mark_opened(
    project_id: UUID,
    body: OpenedRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """打开附件预览时记下 opened。不改核对列。"""
    from app.services.voucher_check_adopt import mark_opened_ledger

    return await mark_opened_ledger(
        db, project_id, current_user, wp_id=str(body.wp_id), line_fp=body.line_fp.strip(), row_id=body.row_id.strip(),
    )


# ─── AI 草稿（spec voucher-evidence-recognition-ai R4.1–R4.4）─────────────────


class DraftRow(BaseModel):
    """与 AdoptRow 同样的定位：精确位置，或底稿 + 分录指纹 / 行号。"""

    wp_id: UUID
    entry_id: str = Field("", max_length=200)
    container: str = Field("", max_length=80)
    index: int = Field(0, ge=0)
    line_fp: str = Field("", max_length=600)
    row_id: str = Field("", max_length=200)


def _draft_target(body: DraftRow) -> dict:
    if not body.entry_id and not body.line_fp.strip() and not body.row_id.strip():
        raise HTTPException(status_code=400, detail="缺少行标识")
    return {"wp_id": str(body.wp_id), "entry_id": body.entry_id, "container": body.container,
            "index": body.index, "line_fp": body.line_fp.strip(), "row_id": body.row_id.strip()}


@router.post("/drafts/check-note")
async def draft_check_note(
    project_id: UUID,
    body: DraftRow,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """生成单笔检查记录草稿（带「【AI 草稿】」前缀）。事实校验不过不写库，返回原因。"""
    from app.services.voucher_evidence_draft_writes import draft_check_note as run

    return await run(db, project_id, current_user, _draft_target(body))


@router.post("/drafts/check-note/confirm")
async def confirm_check_note(
    project_id: UUID,
    body: DraftRow,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """人确认后去掉检查记录的草稿前缀。"""
    from app.services.voucher_evidence_draft_writes import confirm_check_note as run

    return await run(db, project_id, current_user, _draft_target(body))


class SummaryRequest(BaseModel):
    wp_id: UUID
    item_id: str = Field(..., min_length=1, max_length=64)
    batch_ids: list[UUID] = Field(default_factory=list, max_length=_MAX_BATCHES)


@router.post("/drafts/sample-summary")
async def draft_sample_summary(
    project_id: UUID,
    body: SummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """生成表级抽凭小结草稿，存为独立条目，不写页面结论栏。状态待复核。"""
    from app.services.voucher_evidence_draft_writes import draft_sample_summary as run

    return await run(db, project_id, current_user, wp_id=str(body.wp_id), item_id=body.item_id,
                     batch_ids=body.batch_ids or None)


class SummaryConfirmRequest(BaseModel):
    wp_id: UUID
    item_id: str = Field(..., min_length=1, max_length=64)


@router.post("/drafts/sample-summary/confirm")
async def confirm_sample_summary(
    project_id: UUID,
    body: SummaryConfirmRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """去掉小结的草稿前缀。状态仍是待复核，不代替人工确认抽样结论。"""
    from app.services.voucher_evidence_draft_writes import confirm_sample_summary as run

    return await run(db, project_id, current_user, wp_id=str(body.wp_id), item_id=body.item_id)


@router.get("/drafts/sample-summary")
async def get_sample_summary(
    project_id: UUID,
    wp_id: UUID = Query(...),
    item_id: str = Query(..., min_length=1, max_length=64),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    from app.services.voucher_evidence_draft_writes import get_sample_summary as run

    return await run(db, project_id, current_user, wp_id=str(wp_id), item_id=item_id)
