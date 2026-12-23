"""attachment_ocr_worker 单测（spec ocr-unified-source-closure 任务 2）。

SQLite 内存库跑真实 ORM（JSONB→JSON 编译映射；SKIP LOCKED 仅 PG 分支、SQLite 自然跳过）。
覆盖：治理链认领/成功/失败、附件队列认领/成功/失败/退避/租约过期重认领、
确认保护跳过、开关关闭不启动、Service Identity 首用自动建、注册完整性。
变异方向（去 fail_job / 去确认保护 / 去退避）由断言形态覆盖。
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.dialects.postgresql import JSONB


# SQLite 无 JSONB → 编译成 JSON
@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):  # pragma: no cover
    return "JSON"


from app.models.base import Base  # noqa: E402
from app.models.attachment_models import Attachment  # noqa: E402
from app.models.evidence_governance_models import (  # noqa: E402
    AttachmentVersion,
    OcrJob,
    OcrJobTransition,
    OcrResult,
    ServiceIdentity,
)
from app.workers import attachment_ocr_worker as worker  # noqa: E402


def _utcnow():
    return datetime.now(timezone.utc)


def _naive(now=None):
    return (now or _utcnow()).replace(tzinfo=None)


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        ServiceIdentity.__table__,
        Attachment.__table__,
        AttachmentVersion.__table__,
        OcrJob.__table__,
        OcrJobTransition.__table__,
        OcrResult.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
    yield sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _svc_id(db) -> uuid.UUID:
    return await worker.ensure_service_identity(db)


async def _insert_attachment(factory, tmp_path, content: str = "科目,金额\n应收账款,100\n", **overrides):
    p = tmp_path / "a.csv"
    p.write_text(content, encoding="utf-8")
    data = dict(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        file_name="a.csv",
        file_path=p.as_posix(),
        file_type="csv",
        file_size=p.stat().st_size,
        storage_type="local",
        ocr_status="pending",
    )
    data.update(overrides)
    async with factory() as db:
        db.add(Attachment(**data))
        await db.commit()
    return data["id"]


# ---------------------------------------------------------------------------
# Service Identity
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_service_identity_created_on_first_use(factory):
    async with factory() as db:
        sid = await worker.ensure_service_identity(db)
        await db.commit()
    async with factory() as db:
        again = await worker.ensure_service_identity(db)
        assert again == sid  # 幂等：第二次复用不新建
        count = (await db.execute(sa.select(sa.func.count()).select_from(ServiceIdentity))).scalar_one()
        assert count == 1


# ---------------------------------------------------------------------------
# 附件队列
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_attachment_claim_and_success(factory, tmp_path):
    att_id = await _insert_attachment(factory, tmp_path)
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None and claim.attachment_id == att_id and claim.attempt == 1
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "processing"

    status = await worker.process_attachment_claim(claim, session_factory=factory)
    assert status == "completed"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "completed"
        assert "应收账款" in (att.ocr_text or "")
        meta = (att.ocr_fields_cache or {}).get("_extract_meta", {})
        assert meta.get("method") == "script"
        assert meta.get("engine") == "text-reader"
        assert meta.get("attempts") == 1


@pytest.mark.asyncio
async def test_confirmation_protection_skips_overwrite(factory, tmp_path):
    """需求 2.4：已人工确认且全文未变 → 跳过不覆盖。"""
    from app.services.attachment_ocr_text import text_sha256

    existing_text = "用户人工核对过的文本"
    att_id = await _insert_attachment(
        factory,
        tmp_path,
        content="不同内容",
        ocr_status="pending",
        ocr_text=existing_text,
        ocr_confirmed_sha256=text_sha256(existing_text),
    )
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None
    status = await worker.process_attachment_claim(claim, session_factory=factory)
    assert status == "skipped"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_text == existing_text  # 未被覆盖


@pytest.mark.asyncio
async def test_failure_backoff_then_failed(factory, tmp_path):
    """失败退避：attempt<3 → pending + retry_at；attempt=3 失败 → failed 终态。"""
    att_id = await _insert_attachment(factory, tmp_path, file_path=(tmp_path / "ghost.csv").as_posix())
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None and claim.attempt == 1
    status = await worker.process_attachment_claim(claim, session_factory=factory)
    assert status == "failed"  # 本轮处理失败（状态回 pending 等重试）
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "pending"
        meta = (att.ocr_fields_cache or {}).get("_extract_meta", {})
        assert meta.get("retry_at")
        assert "不存在" in (meta.get("last_error") or "")

    # 模拟退避到期 + attempt=2 → 下次认领 attempt=3，再失败 → failed
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        cache = dict(att.ocr_fields_cache or {})
        cache["_extract_meta"] = {"attempts": 2, "retry_at": (_utcnow() - timedelta(minutes=1)).isoformat()}
        att.ocr_fields_cache = cache
        await db.commit()
    async with factory() as db:
        claim3 = await worker.claim_next_attachment(db)
    assert claim3 is not None and claim3.attempt == 3
    status3 = await worker.process_attachment_claim(claim3, session_factory=factory)
    assert status3 == "failed"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "failed"
        meta = (att.ocr_fields_cache or {}).get("_extract_meta", {})
        assert "last_error" in meta and "retry_at" not in meta


@pytest.mark.asyncio
async def test_stale_processing_lease_reclaim(factory, tmp_path):
    """processing 超 15 分钟租约过期 → 可被重新认领。"""
    att_id = await _insert_attachment(factory, tmp_path)
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.ocr_status = "processing"
        att.updated_at = _naive(_utcnow() - timedelta(minutes=20))
        await db.commit()
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None and claim.attachment_id == att_id
    assert claim.attempt == 1  # 无 _extract_meta 计数 → 从 1 起


@pytest.mark.asyncio
async def test_retry_at_in_future_not_claimable(factory, tmp_path):
    att_id = await _insert_attachment(factory, tmp_path)
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.ocr_status = "pending"
        att.ocr_fields_cache = {"_extract_meta": {"retry_at": (_utcnow() + timedelta(minutes=5)).isoformat()}}
        await db.commit()
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is None


@pytest.mark.asyncio
async def test_claim_writes_lease_token(factory, tmp_path):
    """认领时把随机令牌写进 _extract_meta.lease_token（复盘 C-1 的围栏基础）。"""
    att_id = await _insert_attachment(factory, tmp_path)
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None and claim.lease_token
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        meta = att.ocr_fields_cache["_extract_meta"]
        assert meta["lease_token"] == claim.lease_token
        assert meta["attempts"] == 1


@pytest.mark.asyncio
async def test_stale_reclaim_fences_earlier_claim_writeback(factory, tmp_path, monkeypatch):
    """复盘 C-1：A 认领后卡住 → B 按 stale 重认领 → A 的写回必须作废。

    没有 token 围栏时 A 会照写 ocr_text / attempts / 退避，把 B 的进度踩掉；
    有围栏时 A 的 process_attachment_claim 返回 skipped 且库内不变。
    """
    att_id = await _insert_attachment(factory, tmp_path)

    # A 认领
    async with factory() as db:
        claim_a = await worker.claim_next_attachment(db)
    assert claim_a is not None and claim_a.attachment_id == att_id

    # A 卡住：租约过期后被 B 按 stale_processing 重认领（此时 ocr_status 仍是 processing，
    # 只有 token 能区分两者——这正是原实现的盲区）
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.updated_at = _naive(_utcnow() - timedelta(minutes=20))
        await db.commit()
    async with factory() as db:
        claim_b = await worker.claim_next_attachment(db)
    assert claim_b is not None and claim_b.attachment_id == att_id
    assert claim_b.lease_token != claim_a.lease_token
    assert claim_b.attempt == 2  # A 已记 1 次，B 接着 +1

    # B 正常完成（把 attempts 记为 2）
    status_b = await worker.process_attachment_claim(claim_b, session_factory=factory)
    assert status_b == "completed"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "completed"
        attempts_after_b = att.ocr_fields_cache["_extract_meta"]["attempts"]
    assert attempts_after_b == 2

    # A 的迟到写回：必须被围栏拦住，不得改回 pending / 不得回退 attempts
    status_a = await worker.process_attachment_claim(claim_a, session_factory=factory)
    assert status_a == "skipped"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "completed"
        meta = att.ocr_fields_cache["_extract_meta"]
        assert meta["attempts"] == 2  # 未被 A 回退成 1
        assert "retry_at" not in meta


@pytest.mark.asyncio
async def test_stale_reclaim_fences_earlier_claim_failure(factory, tmp_path):
    """复盘 C-1：租约被接管后，旧 claim 的失败回写也不得覆盖（退避/终态都算覆盖）。"""
    att_id = await _insert_attachment(
        factory, tmp_path, file_path=(tmp_path / "ghost.csv").as_posix()
    )
    async with factory() as db:
        claim_a = await worker.claim_next_attachment(db)
    assert claim_a is not None

    # 租约过期 → B 接管
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.updated_at = _naive(_utcnow() - timedelta(minutes=20))
        await db.commit()
    async with factory() as db:
        claim_b = await worker.claim_next_attachment(db)
    assert claim_b is not None and claim_b.lease_token != claim_a.lease_token

    # B 失败 → 退避回 pending，记下 B 的 retry_at
    status_b = await worker.process_attachment_claim(claim_b, session_factory=factory)
    assert status_b == "failed"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "pending"
        b_retry_at = att.ocr_fields_cache["_extract_meta"].get("retry_at")
    assert b_retry_at

    # A 的迟到失败回写不得把状态/退避改掉
    status_a = await worker._fail_attachment(factory, claim_a, "A 的迟到失败")
    assert status_a == "skipped"
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        assert att.ocr_status == "pending"
        assert att.ocr_fields_cache["_extract_meta"].get("retry_at") == b_retry_at


@pytest.mark.asyncio
async def test_legacy_processing_row_without_token_still_writable(factory, tmp_path):
    """改造前已在 processing、没有 lease_token 的存量行不能被围栏判死（上线兼容）。"""
    att_id = await _insert_attachment(factory, tmp_path)
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.ocr_status = "processing"
        att.ocr_fields_cache = {"_extract_meta": {"attempts": 1}}
        att.updated_at = _naive(_utcnow() - timedelta(minutes=20))
        await db.commit()
    async with factory() as db:
        claim = await worker.claim_next_attachment(db)
    assert claim is not None
    # 人工抹掉 token 模拟「改造前遗留的在途写回」
    stale_claim = dataclasses.replace(claim, lease_token="")
    async with factory() as db:
        att = await db.get(Attachment, att_id)
        att.ocr_fields_cache = {"_extract_meta": {"attempts": claim.attempt}}  # 无 lease_token
        await db.commit()
    status = await worker.process_attachment_claim(stale_claim, session_factory=factory)
    assert status == "completed"


# ---------------------------------------------------------------------------
# 治理队列
# ---------------------------------------------------------------------------


async def _make_governance_job(factory, tmp_path, content: str = "科目,金额\n应收账款,100\n"):
    """造 attachment + attachment_version + queued ocr_job（测试直插行，service actor 免 users 表）。"""
    p = tmp_path / "gov.csv"
    p.write_text(content, encoding="utf-8")
    att_id = uuid.uuid4()
    ver_id = uuid.uuid4()
    project_id = uuid.uuid4()
    async with factory() as db:
        sid = await worker.ensure_service_identity(db)
        await db.commit()
    async with factory() as db:
        db.add(AttachmentVersion(
            id=ver_id, attachment_id=att_id, project_id=project_id, version_no=1,
            storage_type="local", storage_key=p.as_posix(),
            actor_type="service", actor_service_identity_id=sid,
        ))
        db.add(Attachment(
            id=att_id, project_id=project_id, file_name="gov.csv", file_path=p.as_posix(),
            file_type="csv", file_size=p.stat().st_size, storage_type="local",
            ocr_status="completed", actor_type="service", actor_service_identity_id=sid,
        ))
        await db.commit()
    async with factory() as db:
        # 任务哈希须等于原件字节哈希：worker 取件后核对，对不上按失败处理（spec attachment-evidence-policy-closure R7）
        job = OcrJob(
            id=uuid.uuid4(), project_id=project_id, audit_year=None,
            attachment_id=att_id, attachment_version_id=ver_id,
            content_hash=hashlib.sha256(p.read_bytes()).hexdigest(), idempotency_key="k-" + str(uuid.uuid4()),
            state="queued", progress=0, attempt_count=0, max_attempts=5,
            actor_type="service", actor_service_identity_id=sid,
        )
        db.add(job)
        await db.commit()
        return job.id, att_id, ver_id, project_id


@pytest.mark.asyncio
async def test_governance_job_success(factory, tmp_path):
    job_id, att_id, ver_id, project_id = await _make_governance_job(factory, tmp_path)
    async with factory() as db:
        claimed = await worker._claim_queued_job(db)
    assert claimed == job_id
    status = await worker.process_governance_job(job_id, session_factory=factory)
    assert status == "completed"
    async with factory() as db:
        job = (await db.execute(sa.select(OcrJob).where(OcrJob.id == job_id))).scalar_one()
        assert job.state == "awaiting_confirmation"
        result = (await db.execute(sa.select(OcrResult).where(OcrResult.ocr_job_id == job_id))).scalar_one()
        assert "应收账款" in (result.raw_text or "")
        assert result.engine == "text-reader"


@pytest.mark.asyncio
async def test_governance_job_failure_marks_failed(factory, tmp_path):
    """变异方向：去 fail_job 会让 job 卡 running —— 本用例断言 failed 即守住。

    worker 按任务所绑版本的存储位置取原件（复盘 B2），所以让版本指向的文件消失来制造取件失败；
    只改附件行 file_path 已不影响治理任务。
    """
    job_id, att_id, ver_id, project_id = await _make_governance_job(factory, tmp_path)
    (tmp_path / "gov.csv").unlink()
    status = await worker.process_governance_job(job_id, session_factory=factory)
    assert status == "failed"
    async with factory() as db:
        job = (await db.execute(sa.select(OcrJob).where(OcrJob.id == job_id))).scalar_one()
        assert job.state == "failed"
        assert job.error_message and "不存在" in job.error_message


@pytest.mark.asyncio
async def test_paperless_download_requests_original_file(monkeypatch):
    """复盘 B3：Paperless-ngx 有归档版时默认下载归档 PDF/A，须带 original=true 才拿到上传的原件。"""
    import httpx

    from app.core import config as config_mod

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"original-bytes")

    real_client = httpx.AsyncClient

    class _RecordingClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _RecordingClient)
    monkeypatch.setattr(config_mod.settings, "PAPERLESS_URL", "http://paperless.test", raising=False)
    monkeypatch.setattr(config_mod.settings, "PAPERLESS_TOKEN", "tok-1", raising=False)

    content = await worker.fetch_original_bytes(
        storage_type="paperless", file_path="paperless://documents/42", paperless_document_id=42,
    )

    assert content == b"original-bytes"
    assert len(seen) == 1
    assert seen[0].url.path == "/api/documents/42/download/"
    assert seen[0].url.params.get("original") == "true"
    assert seen[0].headers["Authorization"] == "Token tok-1"


@pytest.mark.asyncio
async def test_run_disabled_by_config(monkeypatch):
    """开关关闭：run() 直接返回不进入循环。"""
    from app.core import config as config_mod

    monkeypatch.setattr(config_mod.settings, "ATTACHMENT_OCR_WORKER_ENABLED", False, raising=False)
    stop = asyncio.Event()
    stop.set()
    await asyncio.wait_for(worker.run(stop), timeout=5)  # 不抛即通过（未进循环）


@pytest.mark.asyncio
async def test_wake_registered():
    from app.core.worker_wakeup import registered_workers

    assert "attachment_ocr_worker" in registered_workers()


@pytest.mark.asyncio
async def test_startup_binding_registered():
    from app.core.startup_registry import WORKER_TASK_NAMES, _WORKER_BINDINGS

    assert ("attachment_ocr_worker", "app.workers.attachment_ocr_worker") in _WORKER_BINDINGS
    assert "attachment_ocr_worker" in WORKER_TASK_NAMES
def test_governance_lease_covers_worst_case_pdf():
    """复盘 R-5：治理租约须覆盖单文档页数上限的最坏提取耗时。

    50 页 × 页级并发 2 = 25 批；租约不得低于常量下限，且不得短于批次数（每分钟 1 批的粗估）。
    这条钉住「按页数放大」的判据，防止有人把租约改回固定 10 分钟（对 50 页扫描件偏紧）。
    """
    from app.services.attachment_content_extractor import PDF_MAX_PAGES, PDF_OCR_CONCURRENCY

    lease = worker._governance_lease_duration()
    minutes = lease.total_seconds() / 60
    batches = -(-PDF_MAX_PAGES // PDF_OCR_CONCURRENCY)  # ceil
    assert minutes >= worker.GOVERNANCE_LEASE_MINUTES
    assert minutes >= batches, f"租约 {minutes} 分钟不足以覆盖 {batches} 批最坏提取"