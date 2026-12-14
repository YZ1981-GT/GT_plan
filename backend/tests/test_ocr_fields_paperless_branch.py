"""ocr_fields_service 收口单测（spec ocr-unified-source-closure 任务 6）。

覆盖 _run_ocr_async 的 Paperless remote 分支：
- 下载原件字节走提取管线，_extract_meta.method/engine 可断言；
- 提取失败（ok=False）→ job failed + 附件 ocr_status=failed，不写空文本假成功；
- 下载抛 RuntimeError（Paperless 不可达）→ 同上如实失败。
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.attachment_models import Attachment
from app.models.base import Base
from app.services.attachment_content_extractor import ExtractionResult
from app.services import attachment_ocr_source as src_mod

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
FAKE_PROJECT_ID = uuid.uuid4()


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    async with test_engine.begin() as conn:
        tables = [Attachment.__table__]
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=tables))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


async def _paperless_attachment(db: AsyncSession) -> uuid.UUID:
    att_id = uuid.uuid4()
    db.add(Attachment(
        id=att_id,
        project_id=FAKE_PROJECT_ID,
        file_name="回函.pdf",
        file_path="paperless://documents/42",
        file_type="pdf",
        file_size=1024,
        attachment_type="confirmation",
        storage_type="paperless",
        paperless_document_id=42,
        ocr_status="pending",
    ))
    await db.commit()
    return att_id



def _register_job(job_id: str, att_id) -> None:
    """_run_ocr_async 的 except 分支要求 job 已在 _ocr_jobs 登记（正常经
    get_or_trigger_ocr_fields 入口登记）；测试直调时先补登记。"""
    from app.services import ocr_fields_service as mod

    mod._ocr_jobs[job_id] = {
        "status": "processing",
        "attachment_id": str(att_id),
        "started_at": None,
        "completed_at": None,
        "result": None,
        "error": None,
    }

@pytest.mark.asyncio
async def test_remote_branch_goes_through_extractor_with_meta(db_session: AsyncSession):
    """remote 分支：下载字节 → 提取管线 → ocr_text 落库 + _extract_meta.method 可断言。"""
    from app.services.ocr_fields_service import OcrFieldsService

    att_id = await _paperless_attachment(db_session)
    fetch = AsyncMock(return_value=b"%PDF-1.4 downloaded")
    extract = AsyncMock(return_value=ExtractionResult(
        text="致：测试客户\n余额 100.00 元", method="ocr", engine="pymupdf+unified-ocr",
    ))
    svc = OcrFieldsService(db_session)
    with patch.object(src_mod, "fetch_original_bytes", fetch), \
         patch.object(src_mod, "extract_original", extract), \
         patch("app.core.database.async_session", return_value=db_session):
        _register_job("job-1", att_id)
        await svc._run_ocr_async(att_id, "job-1")

    fetch.assert_awaited_once()
    assert fetch.await_args.kwargs["paperless_document_id"] == 42
    extract.assert_awaited_once()
    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_status == "completed"
    assert "测试客户" in att.ocr_text
    meta = (att.ocr_fields_cache or {}).get("_extract_meta", {})
    assert meta.get("method") == "ocr"
    assert meta.get("engine") == "pymupdf+unified-ocr"
    assert meta.get("extracted_at")


@pytest.mark.asyncio
async def test_remote_branch_extraction_failure_is_honest(db_session: AsyncSession):
    """提取失败（ok=False）→ 附件 failed，不写空文本假成功。"""
    from app.services.ocr_fields_service import OcrFieldsService

    att_id = await _paperless_attachment(db_session)
    fetch = AsyncMock(return_value=b"%PDF-1.4")
    extract = AsyncMock(return_value=ExtractionResult(
        text="", method="failed", engine="", error="扫描件 OCR 未识别出任何文字内容",
    ))
    svc = OcrFieldsService(db_session)
    with patch.object(src_mod, "fetch_original_bytes", fetch), \
         patch.object(src_mod, "extract_original", extract), \
         patch("app.core.database.async_session", return_value=db_session):
        _register_job("job-2", att_id)
        await svc._run_ocr_async(att_id, "job-2")

    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_status == "failed"
    assert not (att.ocr_text or "").strip()


@pytest.mark.asyncio
async def test_remote_branch_download_failure_is_honest(db_session: AsyncSession):
    """下载抛 RuntimeError（Paperless 不可达）→ 附件 failed，错误进 job 状态。"""
    from app.services.ocr_fields_service import OcrFieldsService

    att_id = await _paperless_attachment(db_session)
    fetch = AsyncMock(side_effect=RuntimeError("Paperless 未配置，无法下载附件原件"))
    svc = OcrFieldsService(db_session)
    with patch.object(src_mod, "fetch_original_bytes", fetch), \
         patch("app.core.database.async_session", return_value=db_session):
        _register_job("job-3", att_id)
        await svc._run_ocr_async(att_id, "job-3")

    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_status == "failed"
# ---------------------------------------------------------------------------
# 本地分支收口（复盘 C-4 / A-3 / R-2）
# ---------------------------------------------------------------------------


def _local_attachment(
    db: AsyncSession, *, file_name: str = "凭证.docx", **overrides
) -> uuid.UUID:
    """造一个 local 存储的附件（file_path 指向现造的真实文件）。"""
    att_id = uuid.uuid4()
    data = dict(
        id=att_id,
        project_id=FAKE_PROJECT_ID,
        file_name=file_name,
        file_path="relative/to/root.docx",
        file_type=file_name.rsplit(".", 1)[-1],
        file_size=1024,
        storage_type="local",
        ocr_status="pending",
    )
    data.update(overrides)
    db.add(Attachment(**data))
    return att_id


async def _write_local_file(tmp_path, name: str, text: str):
    from app.core.config import settings

    root = tmp_path
    old_root = settings.ATTACHMENT_LOCAL_STORAGE_ROOT
    settings.ATTACHMENT_LOCAL_STORAGE_ROOT = str(root)
    target = root / name
    target.write_text(text, encoding="utf-8")
    return target, old_root


@pytest.mark.asyncio
async def test_local_branch_uses_real_method_not_hardcoded_ocr(
    db_session: AsyncSession, tmp_path
):
    """复盘 R-2/A-3：本地 docx 走「提取字段」后 meta 应如实记 script/python-docx，
    而不是硬编码的 {"method": "ocr", "engine": "unified-ocr"}。"""
    from app.services import ocr_fields_service as mod
    from app.services.ocr_fields_service import OcrFieldsService

    att_id = _local_attachment(db_session, file_name="凭证.docx")
    target, old_root = await _write_local_file(tmp_path, "凭证.docx", "占位（被 extract_original 替身接管）")
    extract = AsyncMock(return_value=ExtractionResult(
        text="发票号码 12345\n金额 100.00", method="script", engine="python-docx",
    ))
    svc = OcrFieldsService(db_session)
    try:
        with patch.object(src_mod, "extract_original", extract), \
             patch("app.services.attachment_storage_resolver.plan_project_attachment", return_value=_LocalPlan(target)), \
             patch("app.services.asset_blob_service.AssetBlobService.read_current_attachment_blob",
                   new=AsyncMock(return_value=None)), \
             patch("app.core.database.async_session", return_value=db_session):
            _register_job("job-local-1", att_id)
            await svc._run_ocr_async(att_id, "job-local-1")
    finally:
        from app.core.config import settings
        settings.ATTACHMENT_LOCAL_STORAGE_ROOT = old_root

    extract.assert_awaited_once()
    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_status == "completed"
    meta = (att.ocr_fields_cache or {}).get("_extract_meta", {})
    assert meta.get("method") == "script"  # 不再是 "ocr"
    assert meta.get("engine") == "python-docx"


@pytest.mark.asyncio
async def test_local_branch_preserves_manually_confirmed_text(db_session: AsyncSession, tmp_path):
    """复盘 C-4：已人工确认的附件，「提取字段」重提取出**不同**文本时也不得覆盖正文。

    这是真正的丢数据场景：保护判据若是「新旧文本相同才跳过」，则覆盖发生在
    文本不同的时候——恰好是用户核对过的内容被静默替换。
    """
    from app.services import ocr_fields_service as mod
    from app.services.attachment_ocr_text import text_sha256
    from app.services.ocr_fields_service import OcrFieldsService

    confirmed_text = "人工核对过的识别正文，一字未改。"
    att_id = _local_attachment(db_session, file_name="回函.docx")
    target, old_root = await _write_local_file(tmp_path, "回函.docx", "占位")
    from datetime import datetime, timezone

    async with db_session.begin_nested():
        att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
        att.ocr_text = confirmed_text
        att.ocr_status = "completed"
        att.ocr_confirmed_sha256 = text_sha256(confirmed_text)
        att.ocr_confirmed_at = datetime.now(timezone.utc)
    await db_session.commit()

    # 重提取产出与已确认文本**不同**的内容（若无保护，这一份会把正文冲掉）
    extract = AsyncMock(return_value=ExtractionResult(
        text="重提取出的另一版本文本（与人工确认稿不一致）", method="script", engine="python-docx",
    ))
    svc = OcrFieldsService(db_session)
    try:
        with patch.object(src_mod, "extract_original", extract), \
             patch("app.services.attachment_storage_resolver.plan_project_attachment", return_value=_LocalPlan(target)), \
             patch("app.services.asset_blob_service.AssetBlobService.read_current_attachment_blob",
                   new=AsyncMock(return_value=None)), \
             patch("app.core.database.async_session", return_value=db_session):
            _register_job("job-local-2", att_id)
            await svc._run_ocr_async(att_id, "job-local-2")
    finally:
        from app.core.config import settings
        settings.ATTACHMENT_LOCAL_STORAGE_ROOT = old_root

    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_status == "completed"
    assert att.ocr_text == confirmed_text  # 正文仍是人工确认稿，未被重提取结果覆盖
    assert att.ocr_confirmed_sha256 == text_sha256(confirmed_text)  # 确认仍有效
    # 字段按确认稿重算（不引入未经核对的新正文）
    assert "另一版本" not in str((att.ocr_fields_cache or {}).get("fields", ""))
    assert (att.ocr_fields_cache or {}).get("_extract_meta", {}).get("method") == "script"


@pytest.mark.asyncio
async def test_local_branch_overwrites_text_when_not_confirmed(db_session: AsyncSession, tmp_path):
    """对照：未确认的附件正常写入新提取的正文（确认保护不得误伤常规路径）。"""
    from app.services import ocr_fields_service as mod
    from app.services.ocr_fields_service import OcrFieldsService

    att_id = _local_attachment(db_session, file_name="合同.docx")
    target, old_root = await _write_local_file(tmp_path, "合同.docx", "占位")
    extract = AsyncMock(return_value=ExtractionResult(
        text="新提取出的合同正文", method="script", engine="python-docx",
    ))
    svc = OcrFieldsService(db_session)
    try:
        with patch.object(src_mod, "extract_original", extract), \
             patch("app.services.attachment_storage_resolver.plan_project_attachment", return_value=_LocalPlan(target)), \
             patch("app.services.asset_blob_service.AssetBlobService.read_current_attachment_blob",
                   new=AsyncMock(return_value=None)), \
             patch("app.core.database.async_session", return_value=db_session):
            _register_job("job-local-3", att_id)
            await svc._run_ocr_async(att_id, "job-local-3")
    finally:
        from app.core.config import settings
        settings.ATTACHMENT_LOCAL_STORAGE_ROOT = old_root

    att = (await db_session.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()
    assert att.ocr_text == "新提取出的合同正文"


class _LocalPlan:
    """最小 plan 替身：只被 _run_ocr_async 用到 kind / canonical_path。"""

    kind = "local"

    def __init__(self, canonical_path):
        self.canonical_path = canonical_path
