"""「提取字段」与 worker 提取记录的衔接（2026-12-22 附件联动复盘修复）。

修复前：worker 处理完附件后 ``ocr_fields_cache = {"_extract_meta": …}``（非空），
``get_or_trigger_ocr_fields`` 判「已完成且缓存非空」就把它当字段直接返回 ⇒ 这类附件永远拿不到字段；
用全文提字段时整体替换 cache 又把 ``_extract_meta`` 冲掉；识别失败不记原因。
"""
from __future__ import annotations

import errno
import uuid
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.attachment_models import Attachment
from app.models.base import Base
from app.services import attachment_ocr_source as src_mod
from app.services.attachment_content_extractor import ExtractionResult
from app.services.ocr_fields_service import OcrFieldsService, _ocr_jobs, failure_reason

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
WORKER_META = {"method": "script", "engine": "pymupdf", "attempts": 1, "lease_token": "tok"}


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    async with test_engine.begin() as conn:
        tables = [Attachment.__table__]
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=tables))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


async def _attachment(db: AsyncSession, **fields) -> uuid.UUID:
    att_id = uuid.uuid4()
    data = dict(
        id=att_id, project_id=uuid.uuid4(), file_name="发票.pdf", file_path="/tmp/x.pdf",
        file_type="pdf", file_size=10, attachment_type="general", storage_type="local",
    )
    data.update(fields)
    db.add(Attachment(**data))
    await db.commit()
    return att_id


async def _reload(db: AsyncSession, att_id: uuid.UUID) -> Attachment:
    db.expire_all()
    return (await db.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()


def _mock_field_extraction():
    return (
        patch("app.services.ocr_service_v2.OCRService.classify_document",
              new_callable=AsyncMock, return_value="sales_invoice"),
        patch("app.services.ocr_service_v2.OCRService.extract_fields", new_callable=AsyncMock,
              return_value=[{"field_name": "amount", "field_value": "15000.00", "confidence_score": 0.9}]),
    )


@pytest.mark.asyncio
async def test_worker_meta_only_cache_still_extracts_fields(db_session):
    att_id = await _attachment(
        db_session, ocr_status="completed", ocr_text="增值税专用发票 金额 15000.00",
        ocr_fields_cache={"_extract_meta": dict(WORKER_META)},
    )
    classify, extract = _mock_field_extraction()
    with classify, extract:
        body, code = await OcrFieldsService(db_session).get_or_trigger_ocr_fields(att_id)
    await db_session.commit()

    assert code == 200
    assert body["fields"]["document_type"] == "sales_invoice"
    assert body["fields"]["fields_dict"] == {"amount": "15000.00"}
    cache = (await _reload(db_session, att_id)).ocr_fields_cache
    assert cache["document_type"] == "sales_invoice"
    assert cache["_extract_meta"] == WORKER_META


@pytest.mark.asyncio
async def test_cached_fields_returned_without_meta(db_session):
    cached = {"fields": [], "fields_dict": {"amount": "1"}, "document_type": "bank_receipt"}
    att_id = await _attachment(
        db_session, ocr_status="completed", ocr_text="回单",
        ocr_fields_cache={**cached, "_extract_meta": dict(WORKER_META)},
    )

    body, code = await OcrFieldsService(db_session).get_or_trigger_ocr_fields(att_id)

    assert code == 200
    assert body["fields"] == cached


@pytest.mark.asyncio
async def test_unsupported_type_not_sent_back_to_recognition(db_session):
    att_id = await _attachment(
        db_session, file_name="图纸.dwg", file_type="dwg", ocr_status="completed", ocr_text=None,
        ocr_fields_cache={"_extract_meta": {"method": "unsupported", "engine": ""}},
    )
    svc = OcrFieldsService(db_session)
    with patch.object(svc, "_run_ocr_async", new_callable=AsyncMock) as run:
        body, code = await svc.get_or_trigger_ocr_fields(att_id)

    assert (code, body["fields"]) == (200, {})
    run.assert_not_awaited()
    assert (await _reload(db_session, att_id)).ocr_status == "completed"


@pytest.mark.asyncio
async def test_retry_failure_records_reason_in_extract_meta(db_session):
    att_id = await _attachment(
        db_session, ocr_status="pending", ocr_fields_cache={"_extract_meta": {"attempts": 2, "retry_at": "x"}},
    )
    job_id = f"job-{uuid.uuid4().hex}"
    _ocr_jobs[job_id] = {"status": "processing", "attachment_id": str(att_id)}
    extract = AsyncMock(return_value=ExtractionResult(
        text="", method="failed", engine="", error="扫描件 OCR 未识别出任何文字内容",
    ))
    with patch.object(src_mod, "extract_original", extract), \
         patch("app.services.attachment_storage_resolver.plan_project_attachment") as plan, \
         patch("app.core.database.async_session", return_value=db_session):
        plan.return_value.kind = "local"
        plan.return_value.canonical_path = __file__
        await OcrFieldsService(db_session)._run_ocr_async(att_id, job_id)

    att = await _reload(db_session, att_id)
    assert att.ocr_status == "failed"
    meta = att.ocr_fields_cache["_extract_meta"]
    assert meta["last_error"] == "扫描件 OCR 未识别出任何文字内容"
    assert meta["attempts"] == 2 and "retry_at" not in meta
    assert _ocr_jobs[job_id]["error"] == "扫描件 OCR 未识别出任何文字内容"


def test_failure_reason_hides_paths_and_unknown_errors():
    os_error = FileNotFoundError(errno.ENOENT, "No such file", r"C:\Temp\gt_att_extract_x.pdf")
    assert failure_reason(os_error) == "附件原件读取失败（文件不存在或无法访问）"
    assert failure_reason(FileNotFoundError("附件原件不存在或不在项目存储范围内")) == "附件原件不存在或不在项目存储范围内"
    assert failure_reason(RuntimeError("Paperless 未配置，无法下载附件原件")) == "Paperless 未配置，无法下载附件原件"
    assert failure_reason(ValueError("internal detail")) == "识别出错（ValueError）"
