"""OCR 字段提取服务 — Round 4 需求 12

提供 POST /api/attachments/{id}/ocr-fields 的业务逻辑：
- 若 attachment.ocr_status='completed'，直接返回 ocr_fields_cache
- 若 pending/failed，异步触发 OCR（unified_ocr_service.recognize + extract_fields）
- 结果缓存到 attachment.ocr_fields_cache JSONB
- 同一附件多次提取复用缓存结果

Validates: Requirements 12.2, 12.5
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment_models import Attachment

logger = logging.getLogger(__name__)

# 内存中的异步 OCR 任务状态（生产环境建议用 Redis）
_ocr_jobs: dict[str, dict[str, Any]] = {}


class OcrFieldsService:
    """OCR 字段提取服务"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_or_trigger_ocr_fields(
        self, attachment_id: UUID
    ) -> tuple[dict[str, Any], int]:
        """获取或触发 OCR 字段提取。

        Returns:
            (response_body, http_status_code)
            - 200 + fields: 已完成，直接返回缓存
            - 202 + job_id: 异步触发中
            - 404: 附件不存在
        """
        # 1. 查询附件
        result = await self.db.execute(
            sa.select(Attachment).where(
                Attachment.id == attachment_id,
                Attachment.is_deleted == sa.false(),
            )
        )
        attachment = result.scalar_one_or_none()
        if not attachment:
            return {"detail": "附件不存在"}, 404

        # 缓存里下划线开头的键是元数据（worker 的 _extract_meta），不是字段：
        # 只有它时按「没有字段」处理，否则 worker 提取过正文的附件永远拿不到字段。
        cache = attachment.ocr_fields_cache if isinstance(attachment.ocr_fields_cache, dict) else {}
        meta = cache.get("_extract_meta") if isinstance(cache.get("_extract_meta"), dict) else None
        cached_fields = {k: v for k, v in cache.items() if not str(k).startswith("_")}

        # 2. 若已完成且缓存里有字段，直接返回
        if attachment.ocr_status == "completed" and cached_fields:
            return {
                "status": "completed",
                "attachment_id": str(attachment_id),
                "fields": cached_fields,
            }, 200

        # 3. 若已完成但没有字段（旧数据 / worker 只提取了正文），用 ocr_text 提取字段；保留 _extract_meta
        #    （只写字段、不写文字 ⇒ 租约令牌原样保留：不放行、也不额外阻断在途 worker）
        if attachment.ocr_status == "completed" and attachment.ocr_text:
            fields = await self._extract_fields_from_text(
                attachment.ocr_text, attachment.file_name
            )
            # 缓存结果
            attachment.ocr_fields_cache = {**fields, "_extract_meta": meta} if meta is not None else fields
            attachment.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            await self.db.flush()
            return {
                "status": "completed",
                "attachment_id": str(attachment_id),
                "fields": fields,
            }, 200

        # 3b. worker 已判定该类型不支持提取（已完成、无正文）：没有可提取的内容，不再触发识别
        #     （触发会把它改成「失败」）
        if attachment.ocr_status == "completed" and meta is not None and meta.get("method") == "unsupported":
            return {
                "status": "completed",
                "attachment_id": str(attachment_id),
                "fields": {},
                "message": "该文件类型不支持提取文字和字段",
            }, 200

        # 4. 未完成，触发异步 OCR
        job_id = str(uuid.uuid4())
        _ocr_jobs[job_id] = {
            "status": "processing",
            "attachment_id": str(attachment_id),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "result": None,
            "error": None,
        }

        # 更新状态为 processing
        attachment.ocr_status = "processing"
        attachment.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        await self.db.flush()

        # 启动后台任务
        asyncio.create_task(
            self._run_ocr_async(attachment_id, job_id)
        )

        return {
            "status": "processing",
            "attachment_id": str(attachment_id),
            "job_id": job_id,
            "message": "OCR 处理已触发，请轮询获取结果",
        }, 202

    async def get_job_status(self, job_id: str) -> dict[str, Any] | None:
        """查询异步 OCR 任务状态"""
        return _ocr_jobs.get(job_id)

    async def _run_ocr_async(self, attachment_id: UUID, job_id: str) -> None:
        """后台异步执行 OCR 识别 + 字段提取"""
        from app.core.database import async_session

        try:
            async with async_session() as db:
                result = await db.execute(
                    sa.select(Attachment).where(Attachment.id == attachment_id)
                )
                attachment = result.scalar_one_or_none()
                if not attachment:
                    _ocr_jobs[job_id]["status"] = "failed"
                    _ocr_jobs[job_id]["error"] = "附件不存在"
                    return

                # 执行 OCR：先按附件所属项目解析存储位置，越界/跨项目/软链接逃逸均不触碰内容。
                from app.services.asset_blob_service import AssetBlobReadRejected, AssetBlobService
                from app.services.attachment_asset_projection import asset_blob_read_authoritative
                from app.services.attachment_storage_resolver import plan_project_attachment

                try:
                    blob = await AssetBlobService(db).read_current_attachment_blob(
                        attachment.id,
                        project_id=attachment.project_id,
                    )
                except AssetBlobReadRejected:
                    if attachment.storage_type == "asset_blob" or asset_blob_read_authoritative():
                        raise FileNotFoundError("附件不可变版本完整性校验失败") from None
                    blob = None
                plan = plan_project_attachment(
                    attachment.project_id, attachment.storage_type, attachment.file_path,
                )
                # 三条取件路径统一走提取管线（复盘 C-4/A-3/R-2）：docx/xlsx/text 直读、
                # 图像/扫描件 OCR、混合 PDF 页级合并——不再硬编码 method="ocr"。
                from app.services.attachment_ocr_source import (
                    extract_original,
                    fetch_original_bytes,
                )

                if blob is not None:
                    content = Path(blob.canonical_path).read_bytes()
                elif plan.kind == "local" and plan.canonical_path is not None:
                    content = Path(plan.canonical_path).read_bytes()
                elif plan.kind == "remote" and attachment.paperless_document_id is not None:
                    # 收口（spec ocr-unified-source-closure 任务 6）：不再取 Paperless 的识别结果，
                    # 改为下载原件字节走提取管线（与 attachment_ocr_worker 同一入口）
                    content = await fetch_original_bytes(
                        storage_type=attachment.storage_type,
                        file_path=attachment.file_path,
                        paperless_document_id=attachment.paperless_document_id,
                    )
                else:
                    raise FileNotFoundError("附件原件不存在或不在项目存储范围内")

                extracted = await extract_original(attachment.file_name or "attachment", content)
                if not extracted.ok or not (extracted.text or "").strip():
                    raise RuntimeError(extracted.error or "原件经提取管线未识别出文本")
                ocr_text = extracted.text
                extract_meta = {"method": extracted.method, "engine": extracted.engine}

                # 人工确认保护（复盘 C-4）：已人工确认的附件，正文与字段一律以用户
                # 核对过的文本为准，「提取字段」不得静默覆盖。注意判据是 is_confirmed
                # 本身——若只在「新旧文本相同」时跳过，覆盖就是同值写入（等于没保护），
                # 真正的丢数据场景恰恰是「重提取出不同文本」。
                from app.services.attachment_ocr_text import is_confirmed

                if is_confirmed(attachment) and (attachment.ocr_text or "").strip():
                    ocr_text = attachment.ocr_text

                # 提取字段
                fields = await self._extract_fields_from_text(
                    ocr_text, attachment.file_name
                )

                # 更新附件记录。这里总会写 ocr_text（已人工确认时写回确认稿），与底稿页识别回写同口径换新
                # 租约令牌（复盘 B6）：在途 worker 写回前比对令牌失配就放弃，不会盖掉本次写入的全文与字段。
                # 整块重建的 meta 不带令牌时，_lease_matches 按兼容口径当作匹配，等于放行在途 worker。
                attachment.ocr_status = "completed"
                attachment.ocr_text = ocr_text
                attachment.ocr_fields_cache = {
                    **fields,
                    "_extract_meta": {**extract_meta, "extracted_at": _now_iso(), "lease_token": uuid.uuid4().hex},
                }
                attachment.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                await db.commit()

                # 更新任务状态
                _ocr_jobs[job_id]["status"] = "completed"
                _ocr_jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
                _ocr_jobs[job_id]["result"] = fields

        except Exception as exc:
            logger.exception("OCR async job failed: attachment_id=%s", attachment_id)
            reason = failure_reason(exc)
            _ocr_jobs[job_id]["status"] = "failed"
            _ocr_jobs[job_id]["error"] = reason

            # 尝试将状态回退为 failed，并把原因记进 _extract_meta.last_error（附件管理页展示）
            try:
                from app.core.database import async_session
                async with async_session() as db:
                    result = await db.execute(
                        sa.select(Attachment).where(Attachment.id == attachment_id)
                    )
                    att = result.scalar_one_or_none()
                    if att:
                        cache = dict(att.ocr_fields_cache) if isinstance(att.ocr_fields_cache, dict) else {}
                        meta = dict(cache["_extract_meta"]) if isinstance(cache.get("_extract_meta"), dict) else {}
                        meta.pop("retry_at", None)
                        meta.update({"last_error": reason, "extracted_at": _now_iso()})
                        att.ocr_fields_cache = {**cache, "_extract_meta": meta}
                        att.ocr_status = "failed"
                        att.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                        await db.commit()
            except Exception:
                logger.exception("Failed to update attachment status to failed")

    async def _perform_ocr(self, file_path: str) -> str:
        """执行 OCR 识别；故障上抛，由任务状态机写 failed，禁止空文本假成功。"""
        from app.services.unified_ocr_service import UnifiedOCRService

        result = await UnifiedOCRService().recognize(file_path)
        return result.get("text", "")

    async def _extract_fields_from_text(
        self, ocr_text: str, file_name: str
    ) -> dict[str, Any]:
        """从 OCR 文本中提取结构化字段

        复用 ocr_service_v2 的 classify + extract_fields 能力。
        如果 AI 不可用，返回基于规则的 stub 结果。
        """
        if not ocr_text or len(ocr_text.strip()) < 5:
            return {"fields": [], "document_type": "other", "extracted_at": _now_iso()}

        try:
            from app.services.ocr_service_v2 import OCRService

            # OCRService 需要 db session，但这里只用其分类和提取方法
            # 创建一个轻量实例
            ocr_svc = OCRService(self.db)

            # 分类文档类型
            doc_type = await ocr_svc.classify_document(ocr_text)

            # 提取字段
            fields_list = await ocr_svc.extract_fields(ocr_text, doc_type)

            # 转换为 dict 格式便于前端使用
            fields_dict = {}
            for f in fields_list:
                field_name = f.get("field_name", "")
                if field_name:
                    fields_dict[field_name] = f.get("field_value")

            return {
                "fields": fields_list,
                "fields_dict": fields_dict,
                "document_type": doc_type,
                "extracted_at": _now_iso(),
            }

        except Exception as exc:
            logger.warning("OCR field extraction via AI failed: %s", exc)
            # Stub: 返回基于文件名的默认字段
            return self._stub_extract(file_name)

    def _stub_extract(self, file_name: str) -> dict[str, Any]:
        """Stub 提取 — AI 不可用时返回空结构"""
        file_lower = file_name.lower() if file_name else ""

        # 根据文件名猜测文档类型
        doc_type = "other"
        if any(kw in file_lower for kw in ("发票", "invoice", "vat")):
            doc_type = "sales_invoice"
        elif any(kw in file_lower for kw in ("银行", "bank", "回单")):
            doc_type = "bank_receipt"
        elif any(kw in file_lower for kw in ("合同", "contract")):
            doc_type = "contract"

        return {
            "fields": [],
            "fields_dict": {},
            "document_type": doc_type,
            "extracted_at": _now_iso(),
            "note": "OCR 引擎暂不可用，请稍后重试",
        }


def _now_iso() -> str:
    """当前 UTC 时间 ISO 格式"""
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


def failure_reason(exc: BaseException) -> str:
    """识别失败原因（给用户看）：本服务与提取管线自己抛的中文原因原样保留（截 500 字）；
    操作系统抛的文件错误、其他异常只给概括，不带文件路径等内部细节。"""
    if isinstance(exc, OSError) and getattr(exc, "filename", None):
        return "附件原件读取失败（文件不存在或无法访问）"
    message = str(exc).strip()
    if isinstance(exc, (RuntimeError, FileNotFoundError)) and message:
        return message[:500]
    return f"识别出错（{type(exc).__name__}）"
