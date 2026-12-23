"""附件双队列后台 worker（spec ocr-unified-source-closure 任务 2，需求 2/3/4.3）。

两个队列、一份原件、一个提取管线（``attachment_content_extractor.extract``）：

- **治理队列** ``ocr_jobs``（state=queued）：经 ``OCRGovernanceOrchestrator`` 冻结状态机
  认领（acquire_lease queued→running）→ 取原件（sha256 须等于任务哈希）→ extract() → 写 ``OcrResult``
  （经 OCRConfirmationService.create_result，result_hash 由其统一计算）→
  complete_recognition（running→awaiting_confirmation）；失败 fail_job（中文原因）。
- **附件队列** ``attachments``（ocr_status=pending / processing 超 15 分钟租约过期）：
  CAS 认领（pending→processing，fence 行数=1 才处理）→ 取原件 → extract() →
  围栏写回 ``ocr_text`` + ``ocr_fields_cache._extract_meta`` + completed；
  失败 failed + 退避重试（60/300/900s，≤3 次，次数记在 _extract_meta.attempts）。
- **人工确认保护**（需求 2.4）：写回前比对 ``ocr_confirmed_sha256`` 与当前全文
  sha256（``attachment_ocr_text.is_confirmed``），已确认且未变 → 跳过不覆盖。
- ``ATTACHMENT_OCR_WORKER_ENABLED=False`` 时不启动（附件照样排队，开启后补识别）。

一次处理一份（提取/OCR 重）；多进程靠 CAS/lease 认领各取各的。上传后
``wake_worker("attachment_ocr_worker")`` 立即开始；其他进程 30 秒轮询。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.workers.worker_helpers import write_heartbeat

logger = logging.getLogger("audit_platform.attachment_ocr_worker")

POLL_SECONDS = 30.0
LEASE_MINUTES = 15
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (60, 300, 900)
IDENTITY_KEY = "attachment_ocr_worker"

#: 治理队列租约（复盘 R-5）：单页 OCR 上限 PDF_MAX_PAGES=50 页 × 页级并发 2 ⇒ 最坏 25 批，
#: 每批按 60s 计（内网 paddleocr 冷启动 + 大图），再留一倍余量给取原件与落库。
#: 认领时页数未知，故按最坏情况一次给足——租约只影响「他人能否接管」，给长不给短。
GOVERNANCE_LEASE_MINUTES = 50

_wake_event: asyncio.Event | None = None


def wake() -> None:
    """有新附件排队：本进程立即开始（未启动 / 其他进程时无操作，靠轮询）。"""
    if _wake_event is not None:
        _wake_event.set()


def _default_session_factory():
    from app.core.database import async_session

    return async_session()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _governance_lease_duration() -> timedelta:
    """治理队列租约时长：按单文档页数上限的最坏提取耗时给足（复盘 R-5）。

    默认 10 分钟对 50 页扫描件（页级并发 2）偏紧——租约显示过期虽然不会导致双认领
    （``_claim_queued_job`` 只认 queued），但会让运维在 job 上看到假过期。
    """
    from app.services.attachment_content_extractor import PDF_MAX_PAGES, PDF_OCR_CONCURRENCY

    pages = PDF_MAX_PAGES
    batches = max(1, -(-pages // PDF_OCR_CONCURRENCY))  # ceil
    return timedelta(minutes=max(GOVERNANCE_LEASE_MINUTES, batches))


def _lease_matches(att, token: str) -> bool:
    """库内 _extract_meta.lease_token 是否仍是本次认领写入的令牌（复盘 C-1 围栏判据）。

    缺失 token 视为匹配：兼容改造前已处于 processing 的存量行（无 token 可比），
    避免上线瞬间把在途附件的写回全部判死。
    """
    cache = att.ocr_fields_cache if isinstance(att.ocr_fields_cache, dict) else {}
    meta = cache.get("_extract_meta")
    if not isinstance(meta, dict):
        return not token  # 无 meta 的存量行只在有令牌要求时判失配
    return meta.get("lease_token", token) == token


# ---------------------------------------------------------------------------
# Service Identity（首用自动建）
# ---------------------------------------------------------------------------


async def ensure_service_identity(db: AsyncSession) -> uuid.UUID:
    """按 identity_key 取 Service Identity；不存在则创建（首用自动建）。"""
    from app.models.evidence_governance_models import ServiceIdentity

    sid = (
        await db.execute(
            sa.select(ServiceIdentity.id).where(ServiceIdentity.identity_key == IDENTITY_KEY)
        )
    ).scalar_one_or_none()
    if sid is not None:
        return sid
    sid = uuid.uuid4()
    db.add(
        ServiceIdentity(
            id=sid,
            identity_key=IDENTITY_KEY,
            display_name="附件内容提取 worker",
            kind="system",
            description="附件上传后台内容提取与 OCR（ocr-unified-source-closure）",
        )
    )
    await db.flush()
    return sid


async def _service_actor(db: AsyncSession):
    from app.services.evidence_governance.frozen_contracts import ActorContext

    return ActorContext.for_service(await ensure_service_identity(db))


# ---------------------------------------------------------------------------
# 原件获取（本地 / Paperless 下载，收敛到一处——任务 6 可复用）
# ---------------------------------------------------------------------------


async def fetch_original_bytes(
    *, storage_type: str, file_path: str, paperless_document_id: int | None
) -> bytes:
    """取附件原件字节：本地直读；paperless:// 经 Paperless API 下载。取不到抛 RuntimeError（中文）。"""
    if storage_type == "paperless" or str(file_path or "").startswith("paperless://"):
        if paperless_document_id is None:
            raise RuntimeError("附件存放在 Paperless 但缺少文档编号，无法取原件")
        from app.core.config import settings

        if not settings.PAPERLESS_URL or not settings.PAPERLESS_TOKEN:
            raise RuntimeError("Paperless 未配置，无法下载附件原件")
        import httpx

        url = f"{settings.PAPERLESS_URL}/api/documents/{paperless_document_id}/download/"
        async with httpx.AsyncClient(
            timeout=settings.PAPERLESS_TIMEOUT, mounts={}, trust_env=False
        ) as client:
            # original=true：Paperless-ngx 有归档版时默认返回归档 PDF/A，字节与上传的原件不同，
            # 治理任务按原件哈希核对必然对不上（复盘 B3；只认字符串 "true"）
            resp = await client.get(
                url,
                params={"original": "true"},
                headers={"Authorization": f"Token {settings.PAPERLESS_TOKEN}"},
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Paperless 下载原件失败（HTTP {resp.status_code}）")
        return resp.content
    path = Path(file_path or "")
    if not path.exists() and not path.is_absolute():
        # 与 AttachmentService._write_local_file 同口径：相对路径落在本地存储根下
        from app.core.config import settings

        candidate = Path(settings.ATTACHMENT_LOCAL_STORAGE_ROOT) / path
        if candidate.exists():
            path = candidate
    if not path.exists():
        raise RuntimeError("附件原件文件不存在（可能已被清理），无法提取")
    return path.read_bytes()


def _write_temp(content: bytes, file_name: str) -> Path:
    suffix = Path(file_name).suffix or ".bin"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, prefix="gt_att_extract_")
    tmp.write(content)
    tmp.close()
    return Path(tmp.name)


async def extract_attachment(file_name: str, content: bytes):
    """经统一提取管线提取（OCR 走缺省统一路由接缝）。"""
    from app.services.attachment_content_extractor import extract

    tmp = _write_temp(content, file_name)
    try:
        return await extract(str(tmp), file_name)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 治理队列：ocr_jobs
# ---------------------------------------------------------------------------


class _ContentMismatch(RuntimeError):
    """读到的原件字节哈希与任务绑定的版本哈希不一致（失败原因原样落库，不加「提取失败」前缀）。"""


async def _job_version_source(db: AsyncSession, job) -> tuple[Any, str | None, str, int | None]:
    """任务所绑版本的原件位置：(附件行, 存储类型, 存储位置, Paperless 文档编号)；取不到抛 RuntimeError（中文）。

    按版本取字节、不按附件当前文件（复盘 B2）：资产投影（``attachment_asset_projection``）把旧版本链的
    新版本折叠到根附件上 —— ``AttachmentVersion(attachment_id=根, storage_key=新行的 file_path)``，
    根附件 ``file_path`` 仍是第 1 版，按附件读必然哈希不符、任务永远失败。

    存储位置与 ``archive_inventory.referenced_local_paths`` / ``project_purge_service._collect_file_refs``
    同口径：治理上传 finalize 后以 ``config_snapshot['finalized_storage']`` 为准（版本行 storage_key 是
    暂存定位符），否则用版本行自身的 storage_type / storage_key。不复用
    ``secure_attachment_gateway._effective_storage``：它没有 finalized_storage 时回退到附件当前文件，
    折叠版本正好读成第 1 版（网关读这类版本先走 blob；blob 读不了才走这条回退，再由版本哈希核对拒读）。
    """
    from types import SimpleNamespace

    from app.models.attachment_models import Attachment
    from app.models.evidence_governance_models import AttachmentVersion
    from app.services.archive_inventory import _paperless_doc_id

    att = await db.get(Attachment, job.attachment_id)
    # 归属与网关 _load_read_target 同口径：存量任务可能早于提交校验，附件须属于任务所在项目
    if att is None or att.is_deleted or att.project_id != job.project_id:
        raise RuntimeError("附件不存在或已删除")
    version = await db.get(AttachmentVersion, job.attachment_version_id)
    if version is None or version.attachment_id != att.id:
        raise RuntimeError("任务绑定的附件版本不存在，请重新提交识别")
    snap = version.config_snapshot if isinstance(version.config_snapshot, dict) else {}
    fin = snap.get("finalized_storage") if isinstance(snap.get("finalized_storage"), dict) else {}
    storage_type = fin.get("storage_type") or version.storage_type
    key = fin.get("storage_key") or fin.get("file_path") or version.storage_key
    if not key:
        raise RuntimeError("附件版本没有记录存储位置，无法取原件")
    # Paperless 文档编号按 archive_inventory._paperless_doc_id 的约定（附件登记的编号优先，否则从
    # paperless://documents/{id} 解析）；附件登记的编号只在版本就是附件当前文件时才算数——折叠版本是另一份文档
    own_doc = att.paperless_document_id if key == att.file_path else None
    return att, storage_type, key, _paperless_doc_id(SimpleNamespace(paperless_document_id=own_doc, file_path=key))


async def _claim_queued_job(db: AsyncSession) -> uuid.UUID | None:
    """认领一份 queued 治理任务（FOR UPDATE SKIP LOCKED，PG 专属；SQLite 直接取）。"""
    from app.models.evidence_governance_models import OcrJob

    stmt = (
        sa.select(OcrJob.id)
        .where(OcrJob.state == "queued")
        .order_by(OcrJob.created_at.asc())
        .limit(1)
    )
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    row = (await db.execute(stmt)).first()
    return row.id if row else None


async def process_governance_job(
    job_id: uuid.UUID,
    *,
    session_factory=None,
) -> str:
    """处理一份治理 OCR 任务；返回终态（completed/failed/skipped）。失败一律 fail_job 中文原因。"""
    from app.models.evidence_governance_models import OcrJob
    from app.services.evidence_governance.frozen_contracts import EvidenceGovernanceError
    from app.services.evidence_governance.ocr_confirmation_service import OCRConfirmationService
    from app.services.evidence_governance.ocr_governance import OCRGovernanceOrchestrator

    factory = session_factory or _default_session_factory
    async with factory() as db:
        actor = await _service_actor(db)
        orch = OCRGovernanceOrchestrator(db)
        try:
            job = await orch.acquire_lease(
                job_id=job_id,
                lease_owner=IDENTITY_KEY,
                actor=actor,
                lease_duration=_governance_lease_duration(),
            )
            att, storage_type, storage_key, doc_id = await _job_version_source(db, job)
            content = await fetch_original_bytes(
                storage_type=storage_type, file_path=storage_key, paperless_document_id=doc_id,
            )
            # 任务绑定提交时的版本哈希；读到的字节对不上（附件已换内容）就不识别（spec attachment-evidence-policy-closure R7）
            expected = (job.content_hash or "").strip().lower()
            if expected and hashlib.sha256(content).hexdigest() != expected:
                raise _ContentMismatch("附件内容与提交识别时的版本不一致，请重新提交")
            result = await extract_attachment(att.file_name or att.original_file_name or "attachment", content)
            if not result.ok:
                raise RuntimeError(result.error or "提取失败")
            conf = OCRConfirmationService(db)
            await conf.create_result(
                ocr_job_id=job.id,
                project_id=job.project_id,
                audit_year=job.audit_year,
                attachment_version_id=job.attachment_version_id,
                source_content_hash=job.content_hash,
                raw_text=result.text,
                engine=result.engine or None,
                actor=actor,
            )
            await orch.complete_recognition(job_id=job.id, actor=actor)
            await db.commit()
            return "completed"
        except EvidenceGovernanceError:
            await db.rollback()
            raise
        except Exception as exc:  # noqa: BLE001 — 治理失败必须落 failed，不留 running 僵尸
            reason = str(exc) or f"提取出错（{type(exc).__name__}）"
            message = reason if isinstance(exc, _ContentMismatch) else f"附件内容提取失败：{reason}"
            try:
                await orch.fail_job(job_id=job_id, actor=actor, error_message=message)
                await db.commit()
            except Exception:  # noqa: BLE001 — 状态机拒收（如已 non-queued）时只记日志
                await db.rollback()
                logger.warning("[att_ocr] 治理任务 %s 置 failed 失败：%s", job_id, exc)
            return "failed"


# ---------------------------------------------------------------------------
# 附件队列：attachments
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AttachmentClaim:
    attachment_id: uuid.UUID
    attempt: int
    file_name: str
    storage_type: str
    file_path: str
    paperless_document_id: int | None
    #: 本次认领写入 _extract_meta.lease_token 的随机令牌；写回前比对，
    #: 防止 stale 重认领（租约过期被他人接管）后双写竞争踩掉 attempts/退避（复盘 C-1）
    lease_token: str


def _claimable(now: datetime):
    from app.models.attachment_models import Attachment

    # retry_at 是 ISO-8601 串，同区时区下字典序即时间序（含 +00:00 后缀比较仍单调）；
    # JSON 列无索引，附件量级（百级）全扫可接受。
    retry_at = Attachment.ocr_fields_cache.op("->")("_extract_meta").op("->>")("retry_at")
    retry_due = sa.and_(
        Attachment.ocr_status == "pending",
        retry_at.is_not(None),
        retry_at <= now.isoformat(),
    )
    plain_pending = sa.and_(
        Attachment.ocr_status == "pending",
        sa.or_(
            Attachment.ocr_fields_cache.is_(None),
            retry_at.is_(None),
        ),
    )
    stale_processing = sa.and_(
        Attachment.ocr_status == "processing",
        Attachment.updated_at <= now - timedelta(minutes=LEASE_MINUTES),
    )
    return sa.and_(
        Attachment.is_deleted.is_(False),
        sa.or_(plain_pending, retry_due, stale_processing),
    )


async def claim_next_attachment(db: AsyncSession) -> AttachmentClaim | None:
    """CAS 认领一份待处理附件（pending→processing，fence 行数=1 才返回）。"""
    from app.models.attachment_models import Attachment

    for _ in range(20):
        now = _utcnow()
        stmt = (
            sa.select(
                Attachment.id,
                Attachment.ocr_status,
                Attachment.ocr_fields_cache,
                Attachment.file_name,
                Attachment.storage_type,
                Attachment.file_path,
                Attachment.paperless_document_id,
            )
            .where(_claimable(now))
            .order_by(Attachment.created_at.asc())
            .limit(1)
        )
        if db.get_bind().dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)
        row = (await db.execute(stmt)).first()
        if row is None:
            await db.rollback()
            return None
        cache = dict(row.ocr_fields_cache) if isinstance(row.ocr_fields_cache, dict) else {}
        attempts = int(cache.get("_extract_meta", {}).get("attempts", 0)) if isinstance(cache.get("_extract_meta"), dict) else 0
        lease_token = uuid.uuid4().hex
        fence = sa.and_(
            Attachment.id == row.id,
            Attachment.ocr_status == row.ocr_status,
        )
        new_cache = {
            **cache,
            "_extract_meta": {
                **cache.get("_extract_meta", {}),
                "attempts": attempts + 1,
                "lease_token": lease_token,
            },
        }
        result = await db.execute(
            sa.update(Attachment)
            .where(fence)
            .values(ocr_status="processing", ocr_fields_cache=new_cache, updated_at=now)
        )
        await db.commit()
        if result.rowcount == 1:
            return AttachmentClaim(
                attachment_id=row.id,
                attempt=attempts + 1,
                file_name=row.file_name,
                storage_type=row.storage_type,
                file_path=row.file_path,
                paperless_document_id=row.paperless_document_id,
                lease_token=lease_token,
            )
    return None


async def process_attachment_claim(
    claim: AttachmentClaim,
    *,
    session_factory=None,
) -> str:
    """提取一份已认领附件并围栏写回；返回终态（completed/failed/skipped/unsupported）。"""
    from app.models.attachment_models import Attachment
    from app.services.attachment_ocr_text import is_confirmed

    factory = session_factory or _default_session_factory
    try:
        content = await fetch_original_bytes(
            storage_type=claim.storage_type,
            file_path=claim.file_path,
            paperless_document_id=claim.paperless_document_id,
        )
        result = await extract_attachment(claim.file_name, content)
    except Exception as exc:  # noqa: BLE001 — 取件/提取异常走退避重试
        return await _fail_attachment(factory, claim, str(exc) or f"提取出错（{type(exc).__name__}）")

    async with factory() as db:
        att = await db.get(Attachment, claim.attachment_id)
        if att is None or att.is_deleted:
            return "skipped"
        # 租约围栏（复盘 C-1）：认领时写入的 lease_token 必须仍是库里的当前值——
        # 若期间发生 stale 重认领（租约过期被其他进程接管），本进程的写回作废。
        if not _lease_matches(att, claim.lease_token):
            logger.warning(
                "附件租约已被接管，放弃写回 attachment_id=%s token=%s",
                claim.attachment_id, claim.lease_token[:8],
            )
            return "skipped"
        # 人工确认保护（需求 2.4）：已确认且全文未变 → 不覆盖
        if result.method in ("script", "ocr", "hybrid") and is_confirmed(att):
            return "skipped"
        now = _utcnow()
        cache = dict(att.ocr_fields_cache) if isinstance(att.ocr_fields_cache, dict) else {}
        meta = dict(cache.get("_extract_meta")) if isinstance(cache.get("_extract_meta"), dict) else {}
        meta.update(
            {
                "method": result.method,
                "engine": result.engine,
                "extracted_at": now.isoformat(),
                "attempts": claim.attempt,
            }
        )
        if result.method == "unsupported":
            # 不可提取类型直接 completed（有 meta 无正文），避免僵尸 pending（需求 1.6）
            att.ocr_status = "completed"
            att.ocr_fields_cache = {**cache, "_extract_meta": meta}
            att.updated_at = now
            await db.commit()
            return "unsupported"
        if not result.ok:
            return await _fail_attachment(
                factory, claim, result.error or "提取失败", retryable=result.retryable
            )
        # 注意：lease_token 故意留在终态 meta 里——清掉会让「无 token」退化成
        # 「按调用方令牌放行」，旧 claim 反而能覆盖已完成的行（_lease_matches 的兼容默认值）。
        att.ocr_status = "completed"
        att.ocr_text = result.text
        att.ocr_fields_cache = {**cache, "_extract_meta": meta}
        att.updated_at = now
        await db.commit()
        return "completed"


async def _fail_attachment(
    factory, claim: AttachmentClaim, reason: str, *, retryable: bool = True
) -> str:
    """失败：次数用尽（或不可重试）→ failed；否则退避回 pending（下次可认领时间记 _extract_meta.retry_at）。

    ``retryable=False``（复盘 C-7）用于「文件本身没有可提取内容」——空白图 / 纯 logo /
    无文字层且无图的 PDF，重试只会白烧 OCR 额度，直接终态 failed。
    """
    from app.models.attachment_models import Attachment

    async with factory() as db:
        att = await db.get(Attachment, claim.attachment_id)
        if att is None or att.is_deleted:
            return "skipped"
        # 租约围栏（复盘 C-1）：租约已被接管则不改状态/退避，避免覆盖接管方的进度
        if not _lease_matches(att, claim.lease_token):
            logger.warning(
                "附件租约已被接管，放弃失败回写 attachment_id=%s token=%s",
                claim.attachment_id, claim.lease_token[:8],
            )
            return "skipped"
        now = _utcnow()
        cache = dict(att.ocr_fields_cache) if isinstance(att.ocr_fields_cache, dict) else {}
        meta = dict(cache.get("_extract_meta")) if isinstance(cache.get("_extract_meta"), dict) else {}
        if claim.attempt >= MAX_ATTEMPTS or not retryable:
            att.ocr_status = "failed"
            meta.pop("retry_at", None)  # 终态不留过期退避时间，避免误读
            meta.update({"last_error": reason[:500], "extracted_at": now.isoformat()})
            att.ocr_fields_cache = {**cache, "_extract_meta": meta}
        else:
            att.ocr_status = "pending"
            delay = BACKOFF_SECONDS[min(claim.attempt, len(BACKOFF_SECONDS)) - 1]
            meta.update({"last_error": reason[:500], "retry_at": (now + timedelta(seconds=delay)).isoformat()})
            att.ocr_fields_cache = {**cache, "_extract_meta": meta}
        att.updated_at = now
        await db.commit()
        return "failed"


# ---------------------------------------------------------------------------
# 主循环
# ---------------------------------------------------------------------------


async def drain(*, session_factory=None, limit: int | None = None) -> int:
    """处理到两队列都空为止，返回处理份数（治理优先）。"""
    factory = session_factory or _default_session_factory
    handled = 0
    while limit is None or handled < limit:
        # 治理队列先清（一次一份）
        async with factory() as db:
            job_id = await _claim_queued_job(db)
        if job_id is not None:
            await process_governance_job(job_id, session_factory=factory)
            handled += 1
            continue
        # 附件队列
        async with factory() as db:
            claim = await claim_next_attachment(db)
        if claim is None:
            return handled
        await process_attachment_claim(claim, session_factory=factory)
        handled += 1


async def run(stop_event: asyncio.Event) -> None:
    from app.core.config import settings

    if not getattr(settings, "ATTACHMENT_OCR_WORKER_ENABLED", True):
        logger.info("[att_ocr] ATTACHMENT_OCR_WORKER_ENABLED=False，后台提取不启动")
        return
    global _wake_event
    _wake_event = asyncio.Event()
    while not stop_event.is_set():
        await write_heartbeat("attachment_ocr_worker")
        _wake_event.clear()
        try:
            handled = await drain()
            if handled:
                logger.info("[att_ocr] 本轮处理 %d 份", handled)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — 单轮失败不让 worker 退出
            logger.warning("[att_ocr] 本轮处理出错：%s", exc)
        stop_wait = asyncio.ensure_future(stop_event.wait())
        wake_wait = asyncio.ensure_future(_wake_event.wait())
        try:
            await asyncio.wait(
                {stop_wait, wake_wait}, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for waiter in (stop_wait, wake_wait):
                waiter.cancel()


#: 注册到统一唤醒表：业务域只调 `wake_worker("attachment_ocr_worker")`，不 import 本模块。
from app.core.worker_wakeup import register_waker as _register_waker  # noqa: E402

_register_waker("attachment_ocr_worker", wake)