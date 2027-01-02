"""
IndexingPipeline: 文档上传后的索引流水线
提取 → 分块 → 嵌入 → 入库

生产路径由知识索引 worker 认领后调用。``attempt is None`` 的直接调用
（测试、迁移脚本）保持原先的终态写法，不进入退避队列。
"""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy import update

from app.core.database import async_session
from app.models.ai_models import KnowledgeIndex
from app.models.knowledge_models import KnowledgeAccessLevel, KnowledgeDocument, KnowledgeFolder
from app.services.content_extractor import ContentExtractor
from app.services.knowledge_index_service import KnowledgeIndexService

logger = logging.getLogger(__name__)

# 全局公共文档哨兵 UUID
GLOBAL_KB_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000000")

_PRIVATE_SKIP = "private document is not indexed (served by lexical retrieval)"
_ERROR_MAX = 500


async def run_indexing_pipeline(
    doc_id: UUID,
    attempt: int | None = None,
    *,
    session_factory=None,
) -> str | None:
    """完整索引流水线。

    ``attempt is None``：直接调用。终态写在文档对象上，与改队列前一致。
    ``attempt`` 有值：worker 已把文档认领为 indexing。终态按
    ``index_status='indexing' AND index_attempts=attempt`` 围栏写回；
    对不上就丢弃这次结果（返回 ``stale``）。限流 / 服务不可用回到 pending 并退避，
    次数用尽才记 failed。私有文档标 skipped，不重试。
    """
    factory = session_factory or async_session
    async with factory() as db:
        try:
            # 🔴 旧实现 joinedload(KnowledgeDocument.folder) —— 模型没有 folder 关系，
            #    每次都在第一行 AttributeError，流水线从未跑通过（spec
            #    knowledge-base-retrieval-and-authz-closure 5.11）。文件夹按 folder_id 单独取。
            doc = await db.get(KnowledgeDocument, doc_id)
            if not doc or doc.is_deleted:
                logger.warning(f"[IndexingPipeline] doc_id={doc_id} not found or deleted, skip")
                return None
            document_id = doc.id
            folder = await db.get(KnowledgeFolder, doc.folder_id) if doc.folder_id else None
            effective = _effective_access(doc, folder)
            if effective is None or effective == KnowledgeAccessLevel.private:
                # 私有文档不进任何项目分区 / 全局哨兵分区：索引是按项目检索的共享层，
                # 私有内容一旦入索引，任何能查该分区的调用方都能召回它。
                # 文档正文词法检索仍按「创建者本人可读」照常召回，不依赖索引。
                return await _write_index_status(
                    db, document_id, doc, attempt, status="skipped", error=_PRIVATE_SKIP
                )

            content = doc.content_text
            version = doc.version
            if not content and doc.storage_path:
                extract_result = await ContentExtractor.extract(doc.storage_path)
                if extract_result.status != "extracted":
                    logger.info(
                        f"[IndexingPipeline] doc_id={doc_id} extraction failed: "
                        f"status={extract_result.status}, error={extract_result.error}"
                    )
                    return await _write_index_status(
                        db, document_id, doc, attempt,
                        status=extract_result.status, error=extract_result.error,
                    )
                content = extract_result.content_text
                # 抽出的正文先落库。带 attempt 时只在仍持有租约时写，且不改 indexing 状态。
                saved = await _write_index_status(
                    db, document_id, doc, attempt,
                    status=None, error=None, content_text=content, keep_status=True,
                )
                if saved == "stale":
                    return "stale"

            if not content:
                return await _write_index_status(
                    db, document_id, doc, attempt,
                    status="extraction_failed", error="no content_text and no storage_path",
                )

            svc = KnowledgeIndexService(db)
            project_id = _resolve_index_project_id(doc, folder)
            await svc.incremental_update(
                project_id=project_id,
                source_type="knowledge_doc",
                source_id=document_id,
                content=content,
                doc_version=version,
            )
            written = await _write_index_status(
                db, document_id, doc, attempt, status="indexed", error=None
            )
            if written == "indexed":
                logger.info(f"[IndexingPipeline] doc_id={doc_id} indexed successfully")
            return written

        except Exception as exc:
            logger.error(f"[IndexingPipeline] doc_id={doc_id} failed: {exc}", exc_info=True)
            if attempt is None:
                try:
                    doc = await db.get(KnowledgeDocument, doc_id)
                    if doc:
                        doc.index_status = "failed"
                        doc.index_error = str(exc)[:_ERROR_MAX]
                        await db.commit()
                except Exception:
                    pass
                return None
            try:
                await db.rollback()
            except Exception:
                pass
            failure = exc
    return await _fail_attempt(factory, doc_id, attempt, failure)


async def _write_index_status(
    db,
    document_id: UUID,
    doc: KnowledgeDocument,
    attempt: int | None,
    *,
    status: str | None,
    error: str | None,
    content_text: str | None = None,
    due=None,
    keep_status: bool = False,
) -> str:
    """写索引终态。无 attempt 时改对象并提交；有 attempt 时只按租约围栏更新。"""
    error_text = (str(error)[:_ERROR_MAX] if error else None)
    if attempt is None:
        if content_text is not None:
            doc.content_text = content_text
        if not keep_status:
            doc.index_status = status
            doc.index_error = error_text
            doc.index_due_at = due
            await db.commit()
        return status or "ok"
    values: dict = {}
    if content_text is not None:
        values["content_text"] = content_text
    if not keep_status:
        values["index_status"] = status
        values["index_error"] = error_text
        values["index_due_at"] = due
    if not values:
        return status or "ok"
    result = await db.execute(
        update(KnowledgeDocument)
        .where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.index_status == "indexing",
            KnowledgeDocument.index_attempts == attempt,
        )
        .values(**values)
    )
    await db.commit()
    if result.rowcount != 1:
        logger.warning(
            "[IndexingPipeline] doc_id=%s attempt=%s 租约已不在本次认领上，丢弃 %s",
            document_id, attempt, status or "content",
        )
        return "stale"
    return status or "ok"


async def _fail_attempt(factory, doc_id: UUID, attempt: int, exc: BaseException) -> str:
    """带 attempt 的失败：可重试错误退避，否则（或次数用尽）记 failed。围栏对不上则丢弃。"""
    from app.services.knowledge_index_queue import (
        MAX_ATTEMPTS,
        _utcnow,
        backoff_seconds,
        is_retriable_index_error,
    )

    retriable = is_retriable_index_error(exc)
    message = str(exc)[:_ERROR_MAX]
    if retriable and attempt < MAX_ATTEMPTS:
        status = "pending"
        due = _utcnow() + timedelta(seconds=backoff_seconds(attempt))
    else:
        status = "failed"
        due = None
        if retriable:
            message = f"多次索引失败：{message}"[:_ERROR_MAX]
    async with factory() as db:
        doc = await db.get(KnowledgeDocument, doc_id)
        if doc is None:
            return "missing"
        return await _write_index_status(
            db, doc.id, doc, attempt, status=status, error=message, due=due
        )


def _effective_access(doc: KnowledgeDocument, folder: KnowledgeFolder | None):
    """生效级别：文档级非空取文档，否则继承文件夹（与 KnowledgeAccessPolicy 同一继承语义）。"""
    if doc.access_level is not None:
        return doc.access_level
    return folder.access_level if folder is not None else None


def _resolve_index_project_id(doc: KnowledgeDocument, folder: KnowledgeFolder | None = None) -> UUID:
    """确定文档应索引到哪个 project_id。

    - public → GLOBAL_KB_PROJECT_ID（哨兵分区）
    - project_group → 生效 project_ids 的第一个（文档级非空取文档，否则继承文件夹）
    - private → 调用方已跳过，不会走到这里

    旧实现把 project_ids 固定取文档自身的（继承文件夹时恒为空）⇒ 项目组文件夹里的文档全被
    索引进**全局**分区，任何项目都能召回。
    """
    effective = _effective_access(doc, folder)
    if effective == KnowledgeAccessLevel.project_group:
        pids = doc.project_ids if doc.access_level is not None else (folder.project_ids if folder else None)
        for raw in pids or []:
            try:
                return UUID(str(raw))
            except (ValueError, TypeError):
                continue
    return GLOBAL_KB_PROJECT_ID


async def mark_previous_version_stale(doc_id: UUID) -> None:
    """标记文档前一版本的索引 chunks 为 stale。"""
    async with async_session() as db:
        doc = await db.get(KnowledgeDocument, doc_id)
        if not doc or not doc.previous_version_id:
            return

        stmt = (
            update(KnowledgeIndex)
            .where(KnowledgeIndex.source_id == doc.previous_version_id)
            .where(KnowledgeIndex.is_deleted == False)  # noqa: E712
            .values(is_stale=True)
        )
        await db.execute(stmt)
        await db.commit()
        logger.info(
            f"[IndexingPipeline] marked chunks stale for previous version "
            f"{doc.previous_version_id} of doc {doc_id}"
        )


async def mark_chunks_deleted(doc_id: UUID) -> None:
    """软删除文档时，标记所有相关 chunks 为 deleted。"""
    async with async_session() as db:
        stmt = (
            update(KnowledgeIndex)
            .where(KnowledgeIndex.source_id == doc_id)
            .where(KnowledgeIndex.is_deleted == False)  # noqa: E712
            .values(is_deleted=True)
        )
        await db.execute(stmt)
        await db.commit()
        logger.info(f"[IndexingPipeline] marked chunks deleted for doc {doc_id}")
