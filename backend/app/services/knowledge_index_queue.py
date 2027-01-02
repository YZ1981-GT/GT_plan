"""知识文档索引队列（spec knowledge-retrieval-quality R6）。

仿 ``knowledge_ocr_service`` 的认领 / 租约 / 次数围栏，但**不在本模块 commit**：
谁调用谁提交。worker 在 ``claim_next`` 返回后提交，终态由索引流水线自己的会话提交。

可认领 = 未删除 ∧ 不在 OCR 排队 / 识别中 ∧（``pending`` 且已到期 ∨ ``indexing`` 且租约过期）。
shortcut: 非 PostgreSQL 没有 ``FOR UPDATE SKIP LOCKED``，只靠条件更新围栏。
两个连接可能同时选中同一行，后写的 ``rowcount=0`` 并重试；SQLite 测试走这条路径。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_models import KnowledgeDocument

logger = logging.getLogger(__name__)

#: 认领次数上限（含进程崩溃后的租约过期重认领）
MAX_ATTEMPTS = 5
#: indexing 租约：超过即视为 worker 已退出
LEASE = timedelta(minutes=10)
#: 第 1..4 次限流 / 不可用之后的等待（秒）；第 5 次记 failed
BACKOFF_SECONDS = (30, 120, 300, 900)

_OCR_BUSY = ("pending", "running")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def backoff_seconds(attempt: int) -> int:
    """第 ``attempt`` 次失败后的等待秒数（attempt 从 1 起）。"""
    index = min(max(int(attempt), 1), len(BACKOFF_SECONDS)) - 1
    return BACKOFF_SECONDS[index]


def claim_allowed(
    *,
    deleted: bool,
    ocr_status: str | None,
    index_status: str | None,
    due_at: datetime | None,
    now: datetime,
) -> bool:
    """与 ``_claimable`` 同一组条件的纯函数，供测试对照 SQL 认领结果。

    不含「indexing 且次数已用尽」：那种行会被标 failed，不作为一次成功认领返回。
    """
    if deleted or ocr_status in _OCR_BUSY:
        return False
    if index_status == "pending":
        return due_at is None or due_at <= now
    if index_status == "indexing":
        return due_at is not None and due_at <= now
    return False


def is_retriable_index_error(exc: BaseException) -> bool:
    """限流或嵌入服务不可用才退避。其它异常记失败，不重试。"""
    from app.services.ai_service import AIServiceUnavailableError

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, AIServiceUnavailableError):
            return True
        if getattr(current, "code", None) == "provider_rate_limited":
            return True
        current = current.__cause__ if current.__cause__ is not None else current.__context__
    return False


def mark_index_pending(doc: KnowledgeDocument, *, due_at: datetime | None = None) -> None:
    """标为待索引。``due_at is None`` 表示立即可认领。不改 ``index_attempts``，不提交。"""
    doc.index_status = "pending"
    doc.index_due_at = due_at
    doc.index_error = None


def wake_index_worker() -> None:
    """唤醒本进程的索引 worker。未注册时不抛（常驻轮询兜底）。"""
    from app.core.worker_wakeup import wake_worker

    wake_worker("knowledge_index_worker")


@dataclass(frozen=True)
class IndexClaim:
    doc_id: UUID
    attempt: int
    name: str


def _claimable(now: datetime):
    pending_due = and_(
        KnowledgeDocument.index_status == "pending",
        or_(KnowledgeDocument.index_due_at.is_(None), KnowledgeDocument.index_due_at <= now),
    )
    lease_expired = and_(
        KnowledgeDocument.index_status == "indexing",
        KnowledgeDocument.index_due_at <= now,
    )
    not_in_ocr = or_(
        KnowledgeDocument.ocr_status.is_(None),
        KnowledgeDocument.ocr_status.notin_(_OCR_BUSY),
    )
    return and_(
        KnowledgeDocument.is_deleted.is_(False),
        not_in_ocr,
        or_(pending_due, lease_expired),
    )


async def claim_next(db: AsyncSession) -> IndexClaim | None:
    """认领一篇到期文档：标 indexing、次数 +1、写租约。

    不 commit。调用方提交后其他进程才看得见租约。
    没有可认领的文档时，若本事务没写过「次数用尽」的失败标记，就回滚只读查询。
    """
    dirty = False
    for _ in range(20):
        now = _utcnow()
        stmt = (
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.index_status,
                KnowledgeDocument.index_attempts,
                KnowledgeDocument.name,
            )
            .where(_claimable(now))
            .order_by(
                KnowledgeDocument.index_due_at.asc().nulls_first(),
                KnowledgeDocument.created_at.asc(),
            )
            .limit(1)
        )
        # shortcut: 见模块 docstring。PostgreSQL 才加 SKIP LOCKED。
        if db.get_bind().dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)
        row = (await db.execute(stmt)).first()
        if row is None:
            if not dirty:
                await db.rollback()
            return None
        fence = and_(
            KnowledgeDocument.id == row.id,
            KnowledgeDocument.index_status == row.index_status,
            KnowledgeDocument.index_attempts == row.index_attempts,
        )
        if row.index_status == "indexing" and (row.index_attempts or 0) >= MAX_ATTEMPTS:
            result = await db.execute(
                update(KnowledgeDocument).where(fence).values(
                    index_status="failed",
                    index_due_at=None,
                    index_error="索引多次中断（进程重启或超时），已停止自动重试",
                )
            )
            if result.rowcount == 1:
                dirty = True
            continue
        attempt = int(row.index_attempts or 0) + 1
        result = await db.execute(
            update(KnowledgeDocument).where(fence).values(
                index_status="indexing",
                index_attempts=attempt,
                index_due_at=now + LEASE,
            )
        )
        if result.rowcount == 1:
            return IndexClaim(row.id, attempt, row.name)
    return None


async def process(claim: IndexClaim, *, session_factory=None) -> str | None:
    """跑已认领文档的索引流水线。终态写回带 attempt 围栏。"""
    from app.services.indexing_pipeline import run_indexing_pipeline

    return await run_indexing_pipeline(
        claim.doc_id, attempt=claim.attempt, session_factory=session_factory
    )
