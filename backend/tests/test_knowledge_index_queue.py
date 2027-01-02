"""知识文档索引队列（spec knowledge-retrieval-quality R6）。

SQLite 文件库。认领不在服务里提交，测试作为调用方提交。
不连接共享库 audit_platform。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

from app.models.base import Base  # noqa: E402
from app.models.knowledge_models import KnowledgeAccessLevel as L  # noqa: E402
from app.models.knowledge_models import KnowledgeDocument, KnowledgeFolder  # noqa: E402
from app.services import knowledge_index_queue as Q  # noqa: E402
from app.services.ai_service import AIServiceUnavailableError  # noqa: E402
from app.services.indexing_pipeline import run_indexing_pipeline  # noqa: E402
from app.services.llm_runtime import LLMRuntimeError  # noqa: E402

OWNER = uuid.UUID("00000000-0000-0000-0000-00000000e101")
_TABLES = [KnowledgeFolder.__table__, KnowledgeDocument.__table__]
_NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def world(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'idx.db'}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    folder_id = uuid.uuid4()
    async with factory() as s:
        s.add(KnowledgeFolder(id=folder_id, name="资料", access_level=L.public, created_by=OWNER))
        await s.commit()
    yield SimpleNamespace(engine=engine, factory=factory, folder_id=folder_id, tmp=tmp_path)
    await engine.dispose()


async def _add(world, **fields) -> uuid.UUID:
    doc_id = uuid.uuid4()
    values = {
        "id": doc_id, "folder_id": world.folder_id, "name": "准则.md",
        "content_text": "企业应当以持续经营为基础。", "created_by": OWNER,
        "index_status": "pending", "index_attempts": 0,
    }
    values.update(fields)
    async with world.factory() as s:
        s.add(KnowledgeDocument(**values))
        await s.commit()
    return doc_id


async def _get(world, doc_id) -> KnowledgeDocument:
    async with world.factory() as s:
        return (await s.execute(sa.select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id))).scalar_one()


async def _set(world, doc_id, **values) -> None:
    async with world.factory() as s:
        await s.execute(sa.update(KnowledgeDocument).where(KnowledgeDocument.id == doc_id).values(**values))
        await s.commit()


async def _claim(world):
    async with world.factory() as s:
        claim = await Q.claim_next(s)
        await s.commit()
        return claim


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo else value


# ---------------------------------------------------------------------------
# 认领
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pending_due_is_claimed_and_future_due_is_not(world) -> None:
    ready = await _add(world, name="到期.md")
    waiting = await _add(world, name="未到期.md", index_due_at=Q._utcnow() + timedelta(hours=1))
    claim = await _claim(world)
    assert claim is not None and claim.doc_id == ready and claim.attempt == 1
    leased = await _get(world, ready)
    assert leased.index_status == "indexing" and leased.index_attempts == 1
    assert _naive(leased.index_due_at) > _naive(Q._utcnow())
    still = await _get(world, waiting)
    assert still.index_status == "pending" and still.index_attempts == 0
    assert await _claim(world) is None


@pytest.mark.asyncio
async def test_expired_indexing_lease_is_reclaimed_live_lease_is_not(world) -> None:
    expired = await _add(
        world, name="过期.md", index_status="indexing", index_attempts=1,
        index_due_at=Q._utcnow() - timedelta(minutes=1),
    )
    live = await _add(
        world, name="租约内.md", index_status="indexing", index_attempts=2,
        index_due_at=Q._utcnow() + timedelta(minutes=5),
    )
    claim = await _claim(world)
    assert claim is not None and claim.doc_id == expired and claim.attempt == 2
    assert (await _get(world, live)).index_attempts == 2
    assert await _claim(world) is None


@pytest.mark.asyncio
async def test_ocr_busy_document_is_not_claimed(world) -> None:
    await _add(world, ocr_status="pending")
    await _add(world, name="识别中.md", ocr_status="running")
    assert await _claim(world) is None


# ---------------------------------------------------------------------------
# 围栏 / 退避 / 私有
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_late_success_and_failure_are_discarded_when_attempt_mismatches(world, monkeypatch) -> None:
    doc_id = await _add(world, index_status="indexing", index_attempts=2, index_error="旧错误")
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(incremental_update=AsyncMock()),
    )
    assert await run_indexing_pipeline(doc_id, attempt=1, session_factory=world.factory) == "stale"
    stayed = await _get(world, doc_id)
    assert stayed.index_status == "indexing" and stayed.index_attempts == 2 and stayed.index_error == "旧错误"

    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(
            incremental_update=AsyncMock(side_effect=AIServiceUnavailableError("模型提供商限流")),
        ),
    )
    assert await run_indexing_pipeline(doc_id, attempt=1, session_factory=world.factory) == "stale"
    stayed = await _get(world, doc_id)
    assert stayed.index_status == "indexing" and stayed.index_attempts == 2


@pytest.mark.asyncio
async def test_rate_limit_backs_off_then_fails_on_fifth_attempt(world, monkeypatch) -> None:
    doc_id = await _add(world)
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(
            incremental_update=AsyncMock(side_effect=AIServiceUnavailableError("模型提供商限流")),
        ),
    )
    claim = await _claim(world)
    assert claim.attempt == 1
    assert await Q.process(claim, session_factory=world.factory) == "pending"
    doc = await _get(world, doc_id)
    assert doc.index_status == "pending" and doc.index_attempts == 1
    wait = _naive(doc.index_due_at) - _naive(Q._utcnow())
    assert timedelta(seconds=25) < wait <= timedelta(seconds=30)
    assert await _claim(world) is None

    await _set(world, doc_id, index_attempts=4, index_status="pending", index_due_at=Q._utcnow() - timedelta(seconds=1))
    claim = await _claim(world)
    assert claim.attempt == 5
    assert await Q.process(claim, session_factory=world.factory) == "failed"
    doc = await _get(world, doc_id)
    assert doc.index_status == "failed" and doc.index_due_at is None and doc.index_attempts == 5
    assert "多次索引失败" in (doc.index_error or "")


@pytest.mark.asyncio
async def test_provider_rate_limited_code_is_retriable_other_errors_are_not(world, monkeypatch) -> None:
    limited = await _add(world, name="限流.md")
    broken = await _add(world, name="其它.md", index_due_at=Q._utcnow() + timedelta(hours=2))
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(
            incremental_update=AsyncMock(side_effect=LLMRuntimeError("provider_rate_limited", "限流")),
        ),
    )
    claim = await _claim(world)
    assert claim.doc_id == limited
    assert await Q.process(claim, session_factory=world.factory) == "pending"

    await _set(world, broken, index_due_at=None)
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(incremental_update=AsyncMock(side_effect=RuntimeError("磁盘满"))),
    )
    claim = await _claim(world)
    assert claim.doc_id == broken and claim.attempt == 1
    assert await Q.process(claim, session_factory=world.factory) == "failed"
    doc = await _get(world, broken)
    assert doc.index_status == "failed" and doc.index_attempts == 1


@pytest.mark.asyncio
async def test_private_document_is_skipped_and_not_retried(world, monkeypatch) -> None:
    doc_id = await _add(world, access_level=L.private)
    called = AsyncMock()
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(incremental_update=called),
    )
    claim = await _claim(world)
    assert await Q.process(claim, session_factory=world.factory) == "skipped"
    doc = await _get(world, doc_id)
    assert doc.index_status == "skipped" and "private" in (doc.index_error or "")
    called.assert_not_awaited()
    assert await _claim(world) is None


@pytest.mark.asyncio
async def test_direct_call_without_attempt_sets_indexed_on_the_object(monkeypatch) -> None:
    doc = MagicMock(
        id=uuid.uuid4(), is_deleted=False, content_text="正文" * 20, storage_path=None,
        version=1, access_level=L.public, folder_id=None, project_ids=None,
        index_status="pending", index_error="旧", index_due_at=object(),
    )
    session = AsyncMock()
    session.get = AsyncMock(return_value=doc)
    session.commit = AsyncMock()
    factory = MagicMock()
    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    factory.return_value = ctx
    monkeypatch.setattr(
        "app.services.indexing_pipeline.KnowledgeIndexService",
        lambda _db: SimpleNamespace(incremental_update=AsyncMock()),
    )
    assert await run_indexing_pipeline(doc.id, session_factory=factory) == "indexed"
    assert doc.index_status == "indexed" and doc.index_error is None


# ---------------------------------------------------------------------------
# 接线：上传 / 文本创建不投 BackgroundTasks
# ---------------------------------------------------------------------------


class _Upload:
    def __init__(self, filename: str, data: bytes) -> None:
        self.filename = filename
        self._data = data
        self._sent = False

    async def read(self, size: int = -1) -> bytes:
        if self._sent:
            return b""
        self._sent = True
        return self._data


@pytest.mark.asyncio
async def test_upload_marks_pending_and_does_not_use_background_tasks(world, monkeypatch) -> None:
    from app.services import knowledge_upload_service as U
    from app.services.knowledge_folder_service import KnowledgeDocumentService

    monkeypatch.setattr(U, "_knowledge_storage_base", lambda _fid: world.tmp)
    woken: list[str] = []
    monkeypatch.setattr(Q, "wake_index_worker", lambda: woken.append("index"))
    marked: list[uuid.UUID] = []
    real_mark = Q.mark_index_pending

    def _spy(doc, **kwargs):
        marked.append(doc.id)
        real_mark(doc, **kwargs)

    monkeypatch.setattr(Q, "mark_index_pending", _spy)
    background = MagicMock()

    async def _insert(db, svc: KnowledgeDocumentService, **fields):
        async with db.begin_nested():
            return await svc.create_document(**fields)

    async with world.factory() as db:
        receipt = await U.store_uploaded_files(
            db, world.folder_id, [_Upload("说明.txt", "正文".encode())], SimpleNamespace(id=OWNER), background,
            insert_document=_insert, extract_text=AsyncMock(return_value=None), trigger_index_update=AsyncMock(),
        )
    background.add_task.assert_not_called()
    assert woken == ["index"]
    doc_id = uuid.UUID(receipt["files"][0]["id"])
    assert marked == [doc_id]
    assert (await _get(world, doc_id)).index_status == "pending"


@pytest.mark.asyncio
async def test_text_create_marks_pending_and_keeps_project_trigger(world, monkeypatch) -> None:
    from app.routers import knowledge_folders as folders

    woken: list[str] = []
    monkeypatch.setattr(Q, "wake_index_worker", lambda: woken.append("index"))
    trigger = AsyncMock()
    monkeypatch.setattr(folders, "_trigger_index_update", trigger)
    monkeypatch.setattr(folders, "_authorize_folder_create", AsyncMock())
    user = SimpleNamespace(id=OWNER)
    data = folders.DocumentCreateRequest(name="笔记.txt", content_text="一段正文", project_ids=[str(uuid.uuid4())])
    async with world.factory() as db:
        body = await folders.create_document(world.folder_id, data, db, user)
    doc = await _get(world, uuid.UUID(body["id"]))
    assert doc.index_status == "pending" and doc.index_attempts == 0
    trigger.assert_awaited_once()
    assert woken == ["index"]


@pytest.mark.asyncio
async def test_legacy_global_upload_queues_instead_of_background_tasks(world, monkeypatch) -> None:
    from app.core.config import settings
    from app.routers.knowledge_base import upload_global_document

    monkeypatch.setattr(settings, "STORAGE_ROOT", str(world.tmp))
    woken: list[str] = []
    monkeypatch.setattr(Q, "wake_index_worker", lambda: woken.append("index"))
    user = SimpleNamespace(id=OWNER, username="admin")
    async with world.factory() as db:
        body = await upload_global_document(
            "accounting_standards", _Upload("准则.txt", "企业会计准则正文".encode()), db, user,
        )
    assert woken == ["index"]
    doc = await _get(world, uuid.UUID(body["id"]))
    assert doc.index_status == "pending" and doc.index_attempts == 0


@pytest.mark.asyncio
async def test_ocr_refresh_queues_index_and_keeps_project_trigger(monkeypatch) -> None:
    from app.services import knowledge_ocr_service as ocr

    doc = SimpleNamespace(id=uuid.uuid4(), is_deleted=False)
    row = SimpleNamespace(first=lambda: ("正文", ["pid"], 2, None))
    session = AsyncMock()
    session.execute = AsyncMock(return_value=row)
    session.get = AsyncMock(return_value=doc)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    factory = MagicMock()
    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    factory.return_value = ctx
    trigger = AsyncMock()
    woken: list[str] = []
    monkeypatch.setattr("app.services.knowledge_upload_service.trigger_index_update", trigger)
    monkeypatch.setattr(Q, "wake_index_worker", lambda: woken.append("index"))
    pipeline = AsyncMock()
    monkeypatch.setattr("app.services.indexing_pipeline.run_indexing_pipeline", pipeline)

    await ocr._refresh_index(factory, doc.id)

    trigger.assert_awaited_once()
    assert doc.index_status == "pending" and doc.index_error is None
    assert woken == ["index"]
    pipeline.assert_not_called()


# ---------------------------------------------------------------------------
# 运维脚本：缺省不写库
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_requeue_dry_run_does_not_write(world) -> None:
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "ops" / "rebuild_knowledge_index.py"
    spec = importlib.util.spec_from_file_location("rebuild_knowledge_index_under_test", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    keep = await _add(world, index_status="indexed", index_attempts=3, index_due_at=Q._utcnow())
    private_id = await _add(world, name="私有.md", access_level=L.private, index_status="indexed", index_attempts=2)
    blank = await _add(world, name="空白.md", content_text="   ", index_status="failed", index_attempts=1)
    other_folder = uuid.uuid4()
    async with world.factory() as s:
        s.add(KnowledgeFolder(id=other_folder, name="别的", access_level=L.public, created_by=OWNER))
        await s.commit()
    elsewhere = await _add(world, name="别处.md", folder_id=other_folder, index_status="indexed")

    async with world.factory() as db:
        assert await mod.execute_requeue(db, apply=False) == 2
    stayed = await _get(world, keep)
    assert stayed.index_status == "indexed" and stayed.index_attempts == 3 and stayed.index_due_at is not None
    assert (await _get(world, private_id)).index_status == "indexed"
    assert (await _get(world, blank)).index_status == "failed"

    async with world.factory() as db:
        assert await mod.execute_requeue(db, folder_id=world.folder_id, apply=True) == 1
    reset = await _get(world, keep)
    assert reset.index_status == "pending" and reset.index_attempts == 0 and reset.index_due_at is None
    assert (await _get(world, elsewhere)).index_status == "indexed"


# ---------------------------------------------------------------------------
# 纯函数性质（对照一份独立规则，防止 claim_allowed 被改偏）
# ---------------------------------------------------------------------------


def _reference(*, deleted, ocr, status, due, now) -> bool:
    if deleted or ocr in ("pending", "running"):
        return False
    if status == "pending":
        return due is None or due <= now
    if status == "indexing":
        return due is not None and due <= now
    return False


@settings(max_examples=5, deadline=None)
@given(
    deleted=st.booleans(),
    ocr=st.sampled_from([None, "pending", "running", "done", "empty", "failed"]),
    status=st.sampled_from(["pending", "indexing", "indexed", "failed", "skipped", "extraction_failed"]),
    offset=st.integers(min_value=-3600, max_value=3600),
    due_is_none=st.booleans(),
)
def test_claim_allowed_matches_independent_rule(deleted, ocr, status, offset, due_is_none) -> None:
    due = None if due_is_none else _NOW + timedelta(seconds=offset)
    assert Q.claim_allowed(
        deleted=deleted, ocr_status=ocr, index_status=status, due_at=due, now=_NOW,
    ) is _reference(deleted=deleted, ocr=ocr, status=status, due=due, now=_NOW)


@settings(max_examples=5, deadline=None)
@given(st.integers(min_value=1, max_value=4))
def test_backoff_uses_the_documented_table(attempt: int) -> None:
    assert Q.backoff_seconds(attempt) == (30, 120, 300, 900)[attempt - 1]
