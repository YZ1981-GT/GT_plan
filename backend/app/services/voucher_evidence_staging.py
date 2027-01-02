"""未确认的电子凭证：压缩包限额、多页 PDF 拆分方案、暂存超过 24 小时的清理。

不新建表。暂存标记放在附件缓存的 ``staging`` 里。确认挂载前不把文件算作正式证据。
清理时，仍被别的附件引用的资产块保留，避免留下无人引用的孤儿块，也不误删还在用的块。
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta
from pathlib import PurePath, PurePosixPath
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

MAX_ZIP_FILES = 30
MAX_ZIP_MEMBER_BYTES = 20 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 50 * 1024 * 1024
STAGING_HOURS = 24


def inspect_zip(members: list[tuple[str, int]]) -> dict[str, Any]:
    if len(members) > MAX_ZIP_FILES:
        return {"ok": False, "reason": f"压缩包超过 {MAX_ZIP_FILES} 个文件", "files": []}
    total = sum(size for _, size in members)
    if total > MAX_ZIP_TOTAL_BYTES:
        return {"ok": False, "reason": "压缩包超过 50MB", "files": []}
    too_big = [name for name, size in members if size > MAX_ZIP_MEMBER_BYTES]
    if too_big:
        return {"ok": False, "reason": "有单个文件超过 20MB", "files": [], "rejected": too_big}
    return {"ok": True, "reason": "", "files": [name for name, _ in members]}


def plan_pdf_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按凭证号把页分成几张待确认的凭证。``confirmed`` 恒为 False，拆分结果先给人看。"""
    groups: list[dict[str, Any]] = []
    for page in pages:
        number = str(page.get("voucher_no") or "")
        if groups and number and groups[-1]["voucher_no"] == number:
            groups[-1]["pages"].append(page.get("page"))
            continue
        groups.append({
            "voucher_no": number,
            "voucher_date": str(page.get("voucher_date") or ""),
            "pages": [page.get("page")],
            "confirmed": False,
        })
    return groups


def stage_marker(now: datetime) -> dict[str, Any]:
    return {"at": now.isoformat(), "confirmed": False}


def due_staging(rows: list[dict[str, Any]], now: datetime, *, hours: int = STAGING_HOURS) -> list[dict[str, Any]]:
    cutoff = now - timedelta(hours=hours)
    due = []
    for row in rows:
        if row.get("confirmed"):
            continue
        staged_at = row.get("staged_at")
        if isinstance(staged_at, datetime) and staged_at <= cutoff:
            due.append(row)
    return due


def blobs_to_release(deleted_blob_ids: list[str], still_referenced: set[str]) -> list[str]:
    """只释放已经没有任何附件引用的块。"""
    return [blob_id for blob_id in deleted_blob_ids if blob_id not in still_referenced]


class ZipRejected(Exception):
    """整包拒绝：一个成员不合法就不解压、不落库。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def zip_member_name(filename: str) -> str:
    """成员只能是包内的相对文件名。绝对路径或 ``..`` 会逃出解压目录，整包拒绝。"""
    raw = (filename or "").replace("\\", "/").strip()
    path = PurePosixPath(raw)
    if not raw or path.is_absolute() or ".." in path.parts or not path.name or path.name in {".", ".."}:
        raise ZipRejected("压缩包路径不合法")
    if ":" in path.parts[0]:
        raise ZipRejected("压缩包路径不合法")
    return path.name


def unpack_zip(content: bytes) -> list[tuple[str, bytes]]:
    """先看声明的个数和大小，通过后才读成员字节。路径不合法则一个文件都不收。"""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ZipRejected("压缩包打不开") from exc
    infos = [info for info in archive.infolist() if not info.is_dir()]
    named: list[tuple[Any, str]] = []
    for info in infos:
        named.append((info, zip_member_name(info.filename)))
    verdict = inspect_zip([(name, info.file_size) for info, name in named])
    if not verdict["ok"]:
        raise ZipRejected(verdict["reason"] or "压缩包超过上限")
    files: list[tuple[str, bytes]] = []
    for info, name in named:
        try:
            data = archive.read(info)
        except RuntimeError as exc:
            raise ZipRejected("压缩包有加密文件，不能解压") from exc
        if len(data) > MAX_ZIP_MEMBER_BYTES:
            raise ZipRejected("有单个文件超过 20MB")
        files.append((name, data))
    if sum(len(data) for _, data in files) > MAX_ZIP_TOTAL_BYTES:
        raise ZipRejected("压缩包超过 50MB")
    return files


def pdf_page_texts(content: bytes) -> list[dict[str, Any]]:
    """用已安装的 pymupdf 按页抽出文字。打不开就当没有页。"""
    import fitz

    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 — 坏 PDF 不让整批上传失败
        raise ZipRejected("PDF 打不开") from exc
    try:
        return [{"page": index + 1, "text": page.get_text("text") or ""} for index, page in enumerate(doc)]
    finally:
        doc.close()


def slice_pdf(content: bytes, pages: list[int]) -> bytes:
    """按 1 起的页码抽出一组，成为单独的 PDF。页码无效则不产出。"""
    import fitz

    if not pages:
        raise HTTPException(status_code=400, detail="没有要挂的页")
    src = fitz.open(stream=content, filetype="pdf")
    out = fitz.open()
    try:
        for page in pages:
            if page < 1 or page > src.page_count:
                raise HTTPException(status_code=400, detail="页码不在这份 PDF 里")
            out.insert_pdf(src, from_page=page - 1, to_page=page - 1)
        return out.tobytes()
    finally:
        out.close()
        src.close()


def match_payload(found: Any) -> dict[str, Any]:
    """只有文件名唯一对上才带回 voucher_key。建议和多候选都不自动挂。"""
    key = found.voucher_key if found.status == "matched" else None
    return {
        "file_name": found.file_name,
        "status": found.status,
        "voucher_key": key,
        "reason": found.reason,
        "candidates": [{"key": voucher.key, "label": voucher.label} for voucher in found.candidates],
    }


def _parse_staged_at(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _role_name(user: Any) -> str:
    role = getattr(user, "role", None)
    value = getattr(role, "value", role)
    return str(value or "auditor")


async def _has_table(db: AsyncSession, name: str) -> bool:
    connection = await db.connection()
    return await connection.run_sync(lambda sync: sa.inspect(sync).has_table(name))


async def voucher_link_count(db: AsyncSession, attachment_id: UUID) -> int:
    """凭证级证据链接（带 voucher_key）。确认前必须是 0。"""
    from app.models.wp_optimization_models import EvidenceLink

    if not await _has_table(db, EvidenceLink.__tablename__):
        return 0
    return int((await db.execute(
        sa.select(sa.func.count()).select_from(EvidenceLink).where(
            EvidenceLink.attachment_id == attachment_id,
            EvidenceLink.voucher_key.is_not(None),
        )
    )).scalar_one() or 0)


async def _ledger_context(db: AsyncSession, project_id: UUID, user: Any, batch_ids: list[UUID] | None):
    from app.services.voucher_identity import to_decimal
    from app.services.voucher_sampling_ledger import collect, match_vouchers

    collected = await collect(db, project_id, user, batch_ids=batch_ids)
    vouchers = match_vouchers(collected.places)
    amounts: dict[str, list] = {}
    for place in collected.places:
        if not place.key or not place.facts.amount:
            continue
        amounts.setdefault(place.key, []).append(abs(to_decimal(place.facts.amount)))
    return vouchers, amounts


async def _extract_bytes(name: str, content: bytes) -> str:
    import tempfile
    from pathlib import Path

    from app.services.attachment_content_extractor import extract

    suffix = PurePath(name).suffix
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix or ".bin")
    handle.write(content)
    handle.close()
    path = handle.name
    try:
        result = await extract(path, name)
        return result.text or ""
    finally:
        Path(path).unlink(missing_ok=True)


async def _recognize_file(name: str, content: bytes, *, role: str) -> tuple[str, list[dict[str, Any]] | None, Any]:
    from app.core.config import settings
    from app.services import gt_notes_ocr
    from app.services.voucher_evidence_extract import (
        extract_from_text,
        image_input_supported,
        text_needs_vision,
        vision_images,
    )
    from app.services.voucher_sampling_ledger_match import Recognized

    vision_on = image_input_supported()

    def _images(text: str, pages: list[int] | None = None) -> list[tuple[str, bytes]]:
        """文字不够时才渲染 / 取图；``pages`` 为 0 起页号。"""
        if not vision_on or not text_needs_vision(text):
            return []
        return vision_images(name, content, pages=pages)

    ocr_left = max(0, int(settings.GT_NOTES_OCR_MAX_PAGES))

    async def _ocr_page(page: dict[str, Any]) -> None:
        nonlocal ocr_left
        if ocr_left <= 0 or not text_needs_vision(page["text"]):
            return
        ocr_left -= 1
        page["text"] = await gt_notes_ocr.enrich_voucher_text(
            name, content, page["text"], pages=[page["page"]],
        )

    if PurePath(name).suffix.lower() == ".pdf":
        pages = pdf_page_texts(content)
        for page in pages:
            await _ocr_page(page)
        if len(pages) > MAX_ZIP_FILES:
            text = "\n".join(page["text"] for page in pages[:MAX_ZIP_FILES])
            rec = (await extract_from_text(text, role=role, images=_images(text))).recognized
            return text, None, rec
        recognized_pages = []
        for page in pages:
            page_images = _images(page["text"], [page["page"] - 1])
            rec = (await extract_from_text(page["text"], role=role, images=page_images)).recognized
            recognized_pages.append({
                "page": page["page"],
                "voucher_no": rec.voucher_no,
                "voucher_date": rec.voucher_date,
            })
        plan = plan_pdf_pages(recognized_pages)
        text = "\n".join(page["text"] for page in pages)
        if len(plan) == 1:
            full = (await extract_from_text(text, role=role, images=_images(text))).recognized
            full.voucher_no = full.voucher_no or plan[0]["voucher_no"]
            full.voucher_date = full.voucher_date or plan[0]["voucher_date"]
            return text, plan, full
        rec = (await extract_from_text(text, role=role, images=_images(text))).recognized
        return text, plan, rec
    text = await _extract_bytes(name, content)
    if text_needs_vision(text):
        text = await gt_notes_ocr.enrich_voucher_text(name, content, text)
    images = _images(text)
    if not text.strip() and not images:
        return text, None, Recognized(method="none")
    rec = (await extract_from_text(text, role=role, images=images)).recognized
    return text, None, rec


def _suggest(name: str, rec: Any, vouchers: list, amounts: dict, plan: list[dict[str, Any]] | None):
    from app.services.voucher_sampling_ledger_match import FileMatch, match_file, match_recognized

    if plan is not None and len(plan) > 1:
        return FileMatch(name, "ambiguous", reason="这份 PDF 里有多张凭证，请按页确认")
    found = match_file(name, vouchers)
    if found.status == "unmatched":
        found = match_recognized(
            name, rec.voucher_no, rec.voucher_date, list(rec.amounts), vouchers, amounts,
        )
    if plan is not None and len(plan) > 1:
        found.voucher_key = None
    return found


async def _store_staged(db: AsyncSession, project_id: UUID, user: Any, name: str, content: bytes):
    from app.models.attachment_models import Attachment
    from app.services.attachment_service import AttachmentService
    from app.services.attachment_upload_policy import UploadRejected

    try:
        created = await AttachmentService(db).upload_attachment_file(
            project_id=project_id,
            file_name=name[:255] or "电子凭证",
            content=content,
            metadata={"attachment_type": "voucher", "ocr_status": "completed"},
            created_by=getattr(user, "id", None),
            version_chain=False,
        )
    except UploadRejected as exc:
        raise ZipRejected(exc.message) from exc
    att = await db.get(Attachment, UUID(created["id"]))
    if att is None:
        raise HTTPException(status_code=500, detail="暂存附件没有写上")
    return att


def _write_cache(att: Any, text: str, rec: Any, now: datetime, plan: list[dict[str, Any]] | None) -> None:
    from app.services.voucher_evidence_extract import merge_recognition

    cache = merge_recognition(att.ocr_fields_cache, rec)
    marker = stage_marker(now)
    if plan is not None:
        marker["plan"] = plan
    cache["staging"] = marker
    att.ocr_text = text[:20000] or None
    att.ocr_fields_cache = cache
    att.ocr_status = "completed"


async def stage_uploads(
    db: AsyncSession,
    project_id: UUID,
    user: Any,
    uploads: list[UploadFile],
    *,
    batch_ids: list[UUID] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """先全部看完（含整包限额和路径），再逐个暂存并识别。此处不挂凭证。"""
    staged_at = now or datetime.now().astimezone()
    raw: list[tuple[str, bytes]] = []
    for upload in uploads:
        from app.services.workpaper_evidence_intake import read_upload_limited

        name = (upload.filename or "电子凭证").strip().replace("\\", "/").split("/")[-1][:255]
        raw.append((name, await read_upload_limited(upload)))
    files: list[tuple[str, bytes]] = []
    for name, content in raw:
        if name.lower().endswith(".zip"):
            members = unpack_zip(content)
            if not members:
                raise ZipRejected("压缩包是空的")
            files.extend(members)
        else:
            files.append((name, content))
    vouchers, amounts = await _ledger_context(db, project_id, user, batch_ids)
    items = []
    for name, content in files:
        items.append(await _stage_one(
            db, project_id, user, name, content, vouchers, amounts, staged_at,
        ))
    return {
        "items": items,
        "vouchers": [{"key": voucher.key, "label": voucher.label} for voucher in vouchers],
        "mounted": False,
    }


async def _stage_one(
    db: AsyncSession, project_id: UUID, user: Any, name: str, content: bytes,
    vouchers: list, amounts: dict, now: datetime,
) -> dict[str, Any]:
    try:
        text, plan, rec = await _recognize_file(name, content, role=_role_name(user))
    except ZipRejected as exc:
        return {
            "file_name": name, "attachment_id": None, "status": "unmatched",
            "voucher_key": None, "reason": exc.reason, "candidates": [], "plan": None,
        }
    try:
        att = await _store_staged(db, project_id, user, name, content)
    except ZipRejected as exc:
        return {
            "file_name": name, "attachment_id": None, "status": "unmatched",
            "voucher_key": None, "reason": exc.reason, "candidates": [], "plan": None,
        }
    found = _suggest(name, rec, vouchers, amounts, plan)
    if plan is not None and len(plan) > MAX_ZIP_FILES:
        plan = None
    _write_cache(att, text, rec, now, plan)
    if await voucher_link_count(db, att.id):
        raise HTTPException(status_code=500, detail="暂存时不应挂上凭证")
    payload = match_payload(found)
    if plan is not None and len(plan) > 1 and payload["status"] == "matched":
        payload["status"] = "ambiguous"
        payload["voucher_key"] = None
        payload["reason"] = "这份 PDF 里有多张凭证，请按页确认"
    payload["attachment_id"] = str(att.id)
    payload["plan"] = plan
    payload["mounted"] = False
    return payload


async def _staged_attachment(db: AsyncSession, project_id: UUID, attachment_id: UUID):
    from app.models.attachment_models import Attachment

    att = await db.get(Attachment, attachment_id)
    if att is None or att.is_deleted or att.project_id != project_id:
        raise HTTPException(status_code=404, detail="暂存文件不存在")
    cache = att.ocr_fields_cache if isinstance(att.ocr_fields_cache, dict) else {}
    staging = cache.get("staging")
    if not isinstance(staging, dict):
        raise HTTPException(status_code=404, detail="这不是待确认的暂存文件")
    if staging.get("confirmed"):
        raise HTTPException(status_code=409, detail="这份暂存已经确认过")
    if await voucher_link_count(db, att.id):
        raise HTTPException(status_code=409, detail="确认前不应已有凭证链接")
    return att, cache, dict(staging)


async def _read_bytes(db: AsyncSession, att: Any) -> bytes:
    from pathlib import Path

    from app.services.workpaper_evidence_intake import _local_file

    path = await _local_file(db, att.id, att.project_id, att.storage_type, att.file_path)
    if path and Path(path).is_file():
        return Path(path).read_bytes()
    from app.workers.attachment_ocr_worker import fetch_original_bytes

    try:
        return await fetch_original_bytes(
            storage_type=att.storage_type or "",
            file_path=att.file_path or "",
            paperless_document_id=getattr(att, "paperless_document_id", None),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail="读不到暂存文件") from exc


def _assign_cache(att: Any, cache: dict, staging: dict) -> None:
    cache = dict(cache)
    cache["staging"] = staging
    att.ocr_fields_cache = cache


async def confirm_staged(
    db: AsyncSession, project_id: UUID, user: Any, *,
    attachment_id: UUID, voucher_key: str = "", groups: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """确认后才调用现有 ``attach_file``。多页方案按组挂，挂之前不建凭证链接。"""
    from app.services.voucher_sampling_ledger_evidence import attach_file

    att, cache, staging = await _staged_attachment(db, project_id, attachment_id)
    content = await _read_bytes(db, att)
    plan = [dict(group) for group in staging.get("plan") or []]
    chosen = list(groups or [])
    if chosen:
        if not plan:
            raise HTTPException(status_code=400, detail="这份文件没有按页拆分方案")
        mounted = []
        for group in chosen:
            pages = [int(page) for page in group.get("pages") or []]
            target = next((item for item in plan if item.get("pages") == pages and not item.get("confirmed")), None)
            if target is None:
                raise HTTPException(status_code=400, detail="拆分方案里没有这一组，或已经确认过")
            part = slice_pdf(content, pages)
            target["confirmed"] = True
            staging["plan"] = plan
            if all(item.get("confirmed") for item in plan):
                staging["confirmed"] = True
            _assign_cache(att, cache, staging)
            await db.flush()
            stem = PurePath(att.file_name or "电子凭证").stem
            mounted.append(await attach_file(
                db, project_id, user, voucher_key=str(group.get("voucher_key") or ""),
                file_name=f"{stem}-第{pages[0]}页.pdf"[:255], content=part,
            ))
        return {"mounted": True, "confirmed": bool(staging.get("confirmed")), "items": mounted}
    if len(plan) > 1:
        raise HTTPException(status_code=400, detail="这份 PDF 有多张凭证，请按页确认后再挂")
    key = (voucher_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="请选择要挂的凭证")
    staging["confirmed"] = True
    _assign_cache(att, cache, staging)
    await db.flush()
    result = await attach_file(
        db, project_id, user, voucher_key=key,
        file_name=att.file_name or "电子凭证", content=content,
    )
    return {"mounted": True, "confirmed": True, "items": [result]}


async def _version_blob_ids(db: AsyncSession, attachment_id: UUID) -> list[UUID]:
    from app.models.evidence_governance_models import AttachmentVersion

    if not await _has_table(db, AttachmentVersion.__tablename__):
        return []
    rows = (await db.execute(
        sa.select(AttachmentVersion).where(AttachmentVersion.attachment_id == attachment_id)
    )).scalars().all()
    blob_ids = [row.blob_id for row in rows if row.blob_id is not None]
    for row in rows:
        await db.delete(row)
    return blob_ids


async def _drop_alias(db: AsyncSession, attachment_id: UUID) -> None:
    from app.models.evidence_governance_models import LegacyAttachmentAlias

    if not await _has_table(db, LegacyAttachmentAlias.__tablename__):
        return
    await db.execute(sa.delete(LegacyAttachmentAlias).where(sa.or_(
        LegacyAttachmentAlias.old_attachment_id == attachment_id,
        LegacyAttachmentAlias.attachment_id == attachment_id,
    )))


async def cleanup_expired_staging(
    db: AsyncSession, *, now: datetime, project_id: UUID | None = None,
) -> dict[str, Any]:
    """只删未确认且已超过 24 小时的暂存附件，再释放已经没人引用的资产块。"""
    from app.models.attachment_models import Attachment
    from app.services.attachment_permanent_delete_service import delete_unreferenced_blobs, drop_kept_blob_files
    from app.services.attachment_storage_resolver import StoredAttachmentRef

    stmt = sa.select(Attachment).where(
        Attachment.is_deleted == sa.false(),
        Attachment.ocr_fields_cache.is_not(None),
    )
    if project_id is not None:
        stmt = stmt.where(Attachment.project_id == project_id)
    rows = []
    for att in (await db.execute(stmt)).scalars().all():
        cache = att.ocr_fields_cache if isinstance(att.ocr_fields_cache, dict) else {}
        staging = cache.get("staging")
        if not isinstance(staging, dict):
            continue
        rows.append({
            "id": str(att.id),
            "staged_at": _parse_staged_at(staging.get("at")),
            "confirmed": bool(staging.get("confirmed")),
            "attachment": att,
        })
    due = due_staging(rows, now)
    blob_ids: list[UUID] = []
    refs = []
    deleted: list[str] = []
    for row in due:
        att = row["attachment"]
        if await voucher_link_count(db, att.id):
            continue
        refs.append(StoredAttachmentRef(att.project_id, att.storage_type, att.file_path))
        att.current_version_id = None
        await db.flush()
        blob_ids.extend(await _version_blob_ids(db, att.id))
        await _drop_alias(db, att.id)
        await db.delete(att)
        deleted.append(str(att.id))
    await db.flush()
    released, kept = await delete_unreferenced_blobs(db, blob_ids)
    return {
        "deleted": deleted,
        "blobs_released": released,
        "blobs_kept": len(kept),
        "_file_refs": drop_kept_blob_files(refs, kept),
    }


def unlink_released_files(refs: list[Any]) -> None:
    """提交之后再删已经释放的本地字节。仍被引用的块不在这份清单里。"""
    from app.services.attachment_storage_resolver import resolve_project_attachment_file

    for ref in refs:
        path = resolve_project_attachment_file(ref.project_id, ref.storage_type, ref.storage_key)
        if path is not None and path.is_file():
            path.unlink()
