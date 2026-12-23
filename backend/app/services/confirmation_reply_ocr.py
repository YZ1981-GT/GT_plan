"""回函件识别前置（spec attachment-confirmation-evidence-loop 需求 2.1，ADR-ACE-02）。

函证附件抽屉「识别比对」原先只读附件已有的识别全文：回函件挂上后从不识别，``ocr_text`` 为空时比对恒为
「低置信度」并提示「请先完成 OCR 识别」，而页面上没有别的识别入口。这里在比对前补一步：没有全文就读原件识别
（平台 OCR 路由：本机优先、服务器兜底），写回附件后再交给比对；识别失败把附件标「识别失败」并抛
:class:`ReplyOcrFailed`，调用方据此报错，不产出比对结论。

只 flush 不 commit（路由统一提交；失败时路由先提交「识别失败」再返回错误）。
"""
from __future__ import annotations

import logging
from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment_models import Attachment

logger = logging.getLogger(__name__)


class ReplyOcrFailed(Exception):
    """识别失败：``status_code`` 503 = 识别服务不可用，422 = 原件读不到 / 没识别到文字。"""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def _local_original(db: AsyncSession, att: Attachment) -> Path | None:
    """优先读取附件确定版本的 blob；无 blob 时按项目根解析 legacy 本地原件。"""
    from app.services.asset_blob_service import AssetBlobReadRejected, AssetBlobService
    from app.services.attachment_asset_projection import asset_blob_read_authoritative
    from app.services.attachment_storage_resolver import resolve_project_attachment_file

    try:
        blob = await AssetBlobService(db).read_current_attachment_blob(att.id, project_id=att.project_id)
    except AssetBlobReadRejected:
        if att.storage_type == "asset_blob" or asset_blob_read_authoritative():
            return None
        blob = None
    if blob is not None:
        return blob.canonical_path
    return resolve_project_attachment_file(att.project_id, att.storage_type, att.file_path)


async def _recognize_original(db: AsyncSession, att: Attachment) -> str:
    from app.services.attachment_ocr_source import extract_original, fetch_original_bytes
    from app.services.unified_ocr_service import OCRServiceUnavailableError, UnifiedOCRService

    path = await _local_original(db, att)
    if path is None:
        if att.storage_type == "paperless":
            if att.paperless_document_id is None:
                raise ReplyOcrFailed("原件不在本地存储，也没有 Paperless 文档编号，无法识别")
            # 收口（spec ocr-unified-source-closure 任务 6）：不再取 Paperless 的识别结果，
            # 改为下载原件字节走提取管线（与 attachment_ocr_worker 同一入口）
            try:
                content = await fetch_original_bytes(
                    storage_type=att.storage_type,
                    file_path=att.file_path,
                    paperless_document_id=att.paperless_document_id,
                )
                extracted = await extract_original(att.file_name or "attachment", content)
            except RuntimeError as exc:
                # 下载失败（未配置/HTTP 错）= 503 服务不可达；提取失败（无文字等）= 422
                code = 503 if ("下载" in str(exc) or "缺少文档编号" in str(exc) or "Paperless 未配置" in str(exc)) else 422
                raise ReplyOcrFailed(str(exc), status_code=code) from exc
            if not extracted.ok:
                # 引擎全候选不可达 = 503 服务不可用；其余（无文字/超限等）= 422
                err = extracted.error or "识别失败"
                code = 503 if "不可用" in err or "不可达" in err else 422
                raise ReplyOcrFailed(err, status_code=code)
            return extracted.text
        raise ReplyOcrFailed("原件文件不存在，无法识别")
    try:
        result = await UnifiedOCRService().recognize(str(path))
    except OCRServiceUnavailableError as exc:
        raise ReplyOcrFailed(f"识别服务不可用：{exc}", status_code=503) from exc
    except Exception as exc:  # noqa: BLE001 — 引擎内部异常一律按识别失败报给用户
        logger.warning("回函识别失败 attachment=%s: %s", att.id, exc)
        raise ReplyOcrFailed(f"识别失败：{exc}") from exc
    return str((result or {}).get("text") or "")


async def ensure_reply_text(db: AsyncSession, attachment_id: UUID) -> str:
    """附件已有识别全文直接返回；否则识别原件并写回。附件不存在 ⇒ ValueError；识别失败 ⇒ ReplyOcrFailed。"""
    att = (await db.execute(
        sa.select(Attachment).where(Attachment.id == attachment_id, Attachment.is_deleted == sa.false())
    )).scalar_one_or_none()
    if att is None:
        raise ValueError("附件不存在")
    if (att.ocr_text or "").strip():
        return att.ocr_text
    try:
        text = await _recognize_original(db, att)
        if not text.strip():
            raise ReplyOcrFailed("原件里没有识别到文字（请确认是否为清晰的扫描件或照片）")
    except ReplyOcrFailed:
        att.ocr_status = "failed"  # 只记失败、令牌不动：在途 worker 仍可交付它的提取结果
        await db.flush()
        raise
    att.ocr_text = text
    att.ocr_status = "completed"
    # 写入回函识别文字时换新租约令牌（与底稿页识别回写同口径，复盘 B6）：后台 worker 写回前按
    # attachment_ocr_worker._lease_matches 比对认领时的令牌，对不上就放弃，不会盖掉这次写入的文字。
    # 换新而不是删掉：没有令牌按兼容口径当作匹配。其余 _extract_meta 与缓存里的字段原样保留。
    from app.services.attachment_ocr_writeback import _extract_meta_of

    cache = att.ocr_fields_cache if isinstance(att.ocr_fields_cache, dict) else {}
    meta = _extract_meta_of(cache)
    meta["lease_token"] = uuid4().hex
    att.ocr_fields_cache = {**cache, "_extract_meta": meta}
    await db.flush()
    return text
