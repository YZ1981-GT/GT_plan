"""底稿页 OCR 回写附件的保护规则（2026-12-22 附件联动复盘修复）。

修复前 ``writeback_ocr_to_linked_attachment`` 整体替换 ``ocr_fields_cache``、不判人工确认：
强制重识别会覆盖已确认的全文（确认因 sha256 对不上静默失效），识别失败会清空已有文本，
worker 的 ``_extract_meta``（租约令牌 / 尝试次数）被冲掉。E1 四个识别路由的失败分支同型（直接
``update_ocr_status(failed, ocr_text="")``），一并改走受保护的回写。

复盘 B6：原样保留租约令牌又会让正在提取的 worker 判租约仍匹配、盖掉底稿页刚写入的识别结果 ⇒
写入识别文字时换新令牌；只记失败原因时不动令牌，在途 worker 仍可交付提取结果。
"""

from __future__ import annotations

import io
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.datastructures import UploadFile

from app.models.attachment_models import Attachment, AttachmentWorkingPaper
from app.models.base import Base
from app.models.core import Project, ProjectStatus, ProjectType, User, UserRole
from app.models.wp_optimization_models import EvidenceLink
from app.models.workpaper_models import WorkingPaper, WpFileStatus, WpIndex, WpSourceType, WpStatus
from app.services.attachment_ocr_text import confirm_ocr_text, is_confirmed, text_sha256
from app.services.attachment_ocr_writeback import (
    WORKPAPER_OCR_EMPTY,
    load_reusable_ocr,
    writeback_ocr_to_linked_attachment,
)
from app.services.workpaper_evidence_intake import create_evidence, load_workpaper
from app.workers import attachment_ocr_worker as worker
from tests.attachment_evidence_intake._helpers import use_local_storage

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

_TABLES = [
    User.__table__,
    Project.__table__,
    WpIndex.__table__,
    WorkingPaper.__table__,
    Attachment.__table__,
    AttachmentWorkingPaper.__table__,
    EvidenceLink.__table__,
]


@pytest.fixture(autouse=True)
def storage_root(tmp_path, monkeypatch):
    return use_local_storage(tmp_path, monkeypatch)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def seeded(db_session: AsyncSession):
    user = User(
        id=uuid.uuid4(), username="wb_admin", email="wb@test.local",
        hashed_password="x", role=UserRole.admin, is_active=True,
    )
    project = Project(
        id=uuid.uuid4(), name="回写保护", client_name="测试客户", project_type=ProjectType.annual,
        status=ProjectStatus.execution, created_by=user.id, audit_year=2025,
    )
    idx = WpIndex(project_id=project.id, wp_code="E1-31", wp_name="银行流水双向核对", status=WpStatus.in_progress)
    db_session.add_all([user, project, idx])
    await db_session.flush()
    wp = WorkingPaper(
        project_id=project.id, wp_index_id=idx.id, file_path=f"{project.id}/E1-31.xlsx",
        source_type=WpSourceType.template, status=WpFileStatus.draft, file_version=1, created_by=user.id,
    )
    db_session.add(wp)
    await db_session.commit()
    return {"user": user, "project": project, "wp": wp}


async def _linked_attachment(db: AsyncSession, seeded: dict, **fields) -> Attachment:
    """建一份关联本底稿的证据附件（与生产入口同一实现），再按需改识别字段。"""
    wp = await load_workpaper(db, seeded["wp"].id)
    created = await create_evidence(
        db, wp=wp, file_name="bank.pdf", content=b"%PDF-1.4 fake",
        evidence_type="bank_statement", user=seeded["user"],
    )
    att = await db.get(Attachment, uuid.UUID(created["attachment"]["id"]))
    for key, value in fields.items():
        setattr(att, key, value)
    await db.commit()
    return att


async def _confirm(db: AsyncSession, att: Attachment) -> None:
    confirm_ocr_text(att, base_sha256=text_sha256(att.ocr_text), ocr_text=None, actor_id=None)
    await db.commit()


async def _reload(db: AsyncSession, att_id: uuid.UUID) -> Attachment:
    db.expire_all()
    return (await db.execute(sa.select(Attachment).where(Attachment.id == att_id))).scalar_one()


async def _claim(db: AsyncSession, att_id: uuid.UUID):
    """后台 worker 认领该附件（与生产同一实现：写入租约令牌、状态改 processing）。"""
    claim = await worker.claim_next_attachment(db)
    assert claim is not None and claim.attachment_id == att_id
    return claim


def _stub_worker_extract(monkeypatch, text: str) -> None:
    """worker 的取件与提取换成确定结果：本文件只测写回围栏，不测提取管线。"""
    monkeypatch.setattr(worker, "fetch_original_bytes", AsyncMock(return_value=b"%PDF-1.4 fake"))
    monkeypatch.setattr(worker, "extract_attachment", AsyncMock(return_value=SimpleNamespace(
        ok=True, text=text, method="script", engine="pymupdf", error=None, retryable=True,
    )))


def _factory_of(db: AsyncSession):
    """与 db_session 同一引擎的会话工厂（worker 写回自开会话）。"""
    return async_sessionmaker(db.bind, class_=AsyncSession, expire_on_commit=False)


class TestWritebackProtection:
    @pytest.mark.asyncio
    async def test_confirmed_text_not_overwritten(self, db_session, seeded):
        att = await _linked_attachment(db_session, seeded, ocr_text="人工核对过的全文", ocr_status="completed")
        await _confirm(db_session, att)

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id,
            ocr_text="重新识别出的另一版文字", extracted_fields={"bank": "工行"}, confidence=0.9,
        )
        await db_session.commit()

        assert written is False
        after = await _reload(db_session, att.id)
        assert after.ocr_text == "人工核对过的全文"
        assert is_confirmed(after) is True

    @pytest.mark.asyncio
    async def test_empty_result_keeps_existing_text(self, db_session, seeded):
        att = await _linked_attachment(db_session, seeded, ocr_text="已有识别文本", ocr_status="completed")

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id, ocr_text="", extracted_fields={},
        )
        await db_session.commit()

        assert written is False
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("已有识别文本", "completed")

    @pytest.mark.asyncio
    async def test_empty_result_without_text_marks_failed_with_reason(self, db_session, seeded):
        att = await _linked_attachment(db_session, seeded, ocr_text=None, ocr_status="processing")

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id, ocr_text="", extracted_fields={},
        )
        await db_session.commit()

        assert written is True
        after = await _reload(db_session, att.id)
        assert after.ocr_status == "failed"
        assert after.ocr_fields_cache["_extract_meta"]["last_error"] == WORKPAPER_OCR_EMPTY

    @pytest.mark.asyncio
    async def test_success_invalidates_lease_token_keeps_other_meta(self, db_session, seeded):
        """写入识别文字 ⇒ 租约令牌换新（在途 worker 比对失配、放弃写回，复盘 B6），其余 worker meta 保留。"""
        att = await _linked_attachment(
            db_session, seeded, ocr_text=None, ocr_status="failed",
            ocr_fields_cache={"_extract_meta": {
                "method": "script", "engine": "pymupdf", "lease_token": "tok-1", "attempts": 2,
                "last_error": "上一次失败", "retry_at": "2026-12-22T00:00:00+00:00",
            }},
        )

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id,
            ocr_text="中国银行 账号 123", extracted_fields={"bank": "中国银行"}, confidence=0.8,
        )
        await db_session.commit()

        assert written is True
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("中国银行 账号 123", "completed")
        cache = after.ocr_fields_cache
        assert cache["bank"] == "中国银行" and cache["extracted_fields"] == {"bank": "中国银行"}
        meta = cache["_extract_meta"]
        # 令牌必须还在且换了值：删掉令牌会被 _lease_matches 按兼容口径当作匹配
        assert meta.get("lease_token") and meta["lease_token"] != "tok-1"
        assert worker._lease_matches(after, "tok-1") is False
        assert meta["attempts"] == 2
        assert (meta["method"], meta["source"]) == ("ocr", "workpaper_ocr")
        assert "engine" not in meta and "last_error" not in meta and "retry_at" not in meta

    @pytest.mark.asyncio
    async def test_inflight_worker_writeback_abandoned_after_text_writeback(
        self, db_session, seeded, monkeypatch,
    ):
        """worker 已认领、正在提取时底稿页识别写回了文字 ⇒ worker 的写回被放弃，底稿页结果不被覆盖。"""
        att = await _linked_attachment(db_session, seeded, ocr_text=None, ocr_status="pending")
        claim = await _claim(db_session, att.id)
        _stub_worker_extract(monkeypatch, "worker 提取出的另一版文字")

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id,
            ocr_text="中国银行 账号 123", extracted_fields={"bank": "中国银行"}, confidence=0.8,
        )
        await db_session.commit()
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert written is True and status == "skipped"
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("中国银行 账号 123", "completed")
        assert after.ocr_fields_cache["extracted_fields"] == {"bank": "中国银行"}

    @pytest.mark.asyncio
    async def test_inflight_worker_still_delivers_after_empty_result(self, db_session, seeded, monkeypatch):
        """对照组：底稿页没识别出文字只记失败原因、不动令牌 ⇒ 在途 worker 仍能交付它的提取结果。"""
        att = await _linked_attachment(db_session, seeded, ocr_text=None, ocr_status="pending")
        claim = await _claim(db_session, att.id)
        _stub_worker_extract(monkeypatch, "worker 提取出的文字")

        written = await writeback_ocr_to_linked_attachment(
            db_session, attachment_id=att.id, wp_id=seeded["wp"].id, ocr_text="", extracted_fields={},
        )
        await db_session.commit()
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert written is True and status == "completed"
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("worker 提取出的文字", "completed")

    @pytest.mark.asyncio
    async def test_reuse_excludes_underscore_meta(self, db_session, seeded):
        att = await _linked_attachment(
            db_session, seeded, ocr_text="worker 提取的全文", ocr_status="completed",
            ocr_fields_cache={"_extract_meta": {"method": "script", "engine": "pymupdf"}},
        )

        reused = await load_reusable_ocr(db_session, att.id)

        assert reused is not None
        assert reused["ocr_text"] == "worker 提取的全文"
        assert reused["extracted_fields"] == {}

    @pytest.mark.asyncio
    async def test_confirmation_comparison_keeps_extract_meta(self, db_session, seeded):
        from app.services.confirmation_evidence_service import _write_ocr_cache

        att = await _linked_attachment(
            db_session, seeded, ocr_text="回函全文", ocr_status="completed",
            ocr_fields_cache={"_extract_meta": {"method": "ocr", "attempts": 1}},
        )

        await _write_ocr_cache(db_session, att.id, {"match_verdict": "matched", "governed": False})
        await db_session.commit()

        cache = (await _reload(db_session, att.id)).ocr_fields_cache
        assert cache["match_verdict"] == "matched"
        assert cache["_extract_meta"] == {"method": "ocr", "attempts": 1}


class TestE1RouteFailureBranches:
    """E1 识别路由的失败分支走受保护回写（原先直接把附件改成失败并清空文本）。"""

    @pytest.mark.asyncio
    async def test_force_reocr_failure_keeps_confirmed_text(self, db_session, seeded):
        from app.routers.wp_render_strategies._e1_statement_ocr import e1_statement_ocr

        att = await _linked_attachment(db_session, seeded, ocr_text="人工核对过的流水", ocr_status="completed")
        await _confirm(db_session, att)

        with patch(
            "app.routers.wp_render_strategies._e1_statement_ocr.UnifiedOCRService.recognize",
            AsyncMock(side_effect=RuntimeError("识别服务不可用")),
        ):
            resp = await e1_statement_ocr(
                wp_id=str(seeded["wp"].id), file=UploadFile(filename="bank.pdf", file=io.BytesIO(b"x")),
                attachment_id=str(att.id), force_reocr=True, db=db_session, _user=seeded["user"],
            )

        assert resp.ocr_text == ""
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("人工核对过的流水", "completed")
        assert is_confirmed(after) is True

    @pytest.mark.asyncio
    async def test_llm_failure_keeps_text_as_completed(self, db_session, seeded):
        from app.routers.wp_render_strategies._e1_statement_ocr import e1_statement_ocr

        with patch(
            "app.routers.wp_render_strategies._e1_statement_ocr.UnifiedOCRService.recognize",
            AsyncMock(return_value={"text": "中国银行 账号 123 收入 100"}),
        ), patch(
            "app.routers.wp_render_strategies._e1_statement_ocr.chat_completion",
            AsyncMock(side_effect=RuntimeError("模型不可用")),
        ):
            resp = await e1_statement_ocr(
                wp_id=str(seeded["wp"].id), file=UploadFile(filename="bank.pdf", file=io.BytesIO(b"%PDF-1.4 fake")),
                attachment_id=None, force_reocr=False, db=db_session, _user=seeded["user"],
            )

        after = await _reload(db_session, uuid.UUID(resp.attachment_id))
        assert after.ocr_text == "中国银行 账号 123 收入 100"
        assert after.ocr_status == "completed"


# ── 与 B6 同型的另外两处写入方：写入识别文字时换新令牌，只写字段 / 只记失败时令牌不动 ─────────────

_SEED_META = {"method": "script", "engine": "pymupdf", "attempts": 1, "last_error": "上一次失败"}


async def _claimed_with_meta(db: AsyncSession, seeded: dict, **fields):
    """带既有缓存与 worker meta 的待识别附件，被后台 worker 认领；返回（附件, 认领, 认领后的 meta）。"""
    att = await _linked_attachment(db, seeded, ocr_text=None, ocr_status="pending", **fields)
    claim = await _claim(db, att.id)
    # 写入方在自己的请求会话里读到的是认领后的行：重读一次再交给它
    meta = dict((await _reload(db, att.id)).ocr_fields_cache["_extract_meta"])
    assert meta["lease_token"] == claim.lease_token
    await db.commit()
    return att, claim, meta


def _without_token(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k != "lease_token"}


class TestReplyOcrLeaseToken:
    """回函识别前置 ``confirmation_reply_ocr.ensure_reply_text``。"""

    @pytest.mark.asyncio
    async def test_reply_text_rotates_token_and_inflight_worker_abandons(self, db_session, seeded, monkeypatch):
        from app.services import confirmation_reply_ocr as reply_ocr

        att, claim, claimed_meta = await _claimed_with_meta(
            db_session, seeded, ocr_fields_cache={"match_verdict": "低置信度", "_extract_meta": dict(_SEED_META)},
        )
        _stub_worker_extract(monkeypatch, "worker 提取出的另一版文字")
        monkeypatch.setattr(reply_ocr, "_recognize_original", AsyncMock(return_value="回函：确认余额 100 元"))

        text = await reply_ocr.ensure_reply_text(db_session, att.id)
        await db_session.commit()
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert text == "回函：确认余额 100 元" and status == "skipped"
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("回函：确认余额 100 元", "completed")
        cache = after.ocr_fields_cache
        assert cache["match_verdict"] == "低置信度"  # 缓存里的字段保留
        meta = cache["_extract_meta"]
        assert meta.get("lease_token") and meta["lease_token"] != claim.lease_token
        assert _without_token(meta) == _without_token(claimed_meta)  # 其余 meta 原样保留

    @pytest.mark.asyncio
    async def test_reply_failure_keeps_token_and_inflight_worker_delivers(self, db_session, seeded, monkeypatch):
        """对照：识别失败只记「识别失败」、令牌不动 ⇒ 在途 worker 仍能交付它的提取结果。"""
        from app.services import confirmation_reply_ocr as reply_ocr

        att, claim, _ = await _claimed_with_meta(db_session, seeded)
        _stub_worker_extract(monkeypatch, "worker 提取出的文字")
        monkeypatch.setattr(reply_ocr, "_recognize_original", AsyncMock(
            side_effect=reply_ocr.ReplyOcrFailed("原件里没有识别到文字（请确认是否为清晰的扫描件或照片）"),
        ))

        with pytest.raises(reply_ocr.ReplyOcrFailed):
            await reply_ocr.ensure_reply_text(db_session, att.id)
        await db_session.commit()
        assert (await _reload(db_session, att.id)).ocr_fields_cache["_extract_meta"]["lease_token"] == claim.lease_token
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert status == "completed"
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("worker 提取出的文字", "completed")


class TestOcrFieldsLeaseToken:
    """「提取字段」``ocr_fields_service``：后台识别写全文（_run_ocr_async）换令牌；只用已有全文提字段不动令牌。"""

    FIELDS = {"fields": [], "fields_dict": {"amount": "100"}, "document_type": "bank_receipt"}

    @pytest.mark.asyncio
    async def test_async_ocr_text_rotates_token_and_inflight_worker_abandons(self, db_session, seeded, monkeypatch):
        from app.services import attachment_ocr_source as src_mod
        from app.services.attachment_content_extractor import ExtractionResult
        from app.services.ocr_fields_service import OcrFieldsService, _ocr_jobs

        att, claim, _ = await _claimed_with_meta(
            db_session, seeded, ocr_fields_cache={"_extract_meta": dict(_SEED_META)},
        )
        _stub_worker_extract(monkeypatch, "worker 提取出的另一版文字")
        svc = OcrFieldsService(db_session)
        monkeypatch.setattr(svc, "_extract_fields_from_text", AsyncMock(return_value=dict(self.FIELDS)))
        job_id = f"job-{uuid.uuid4().hex}"
        _ocr_jobs[job_id] = {"status": "processing", "attachment_id": str(att.id)}
        run_db = _factory_of(db_session)()
        extracted = ExtractionResult(text="提取字段识别出的全文 金额 100", method="ocr", engine="unified-ocr")
        with patch.object(src_mod, "extract_original", AsyncMock(return_value=extracted)), \
             patch("app.services.attachment_storage_resolver.plan_project_attachment",
                   return_value=SimpleNamespace(kind="local", canonical_path=__file__)), \
             patch("app.services.asset_blob_service.AssetBlobService.read_current_attachment_blob",
                   new=AsyncMock(return_value=None)), \
             patch("app.core.database.async_session", return_value=run_db):
            await svc._run_ocr_async(att.id, job_id)
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert _ocr_jobs[job_id]["status"] == "completed" and status == "skipped"
        after = await _reload(db_session, att.id)
        assert (after.ocr_text, after.ocr_status) == ("提取字段识别出的全文 金额 100", "completed")
        cache = after.ocr_fields_cache
        assert cache["document_type"] == "bank_receipt" and cache["fields_dict"] == {"amount": "100"}
        meta = cache["_extract_meta"]
        assert meta.get("lease_token") and meta["lease_token"] != claim.lease_token
        # 其余 meta 按现有逻辑：本次提取的方式 / 引擎 / 时间（这里原本就整块重建，旧的 attempts 等不保留）
        assert set(meta) == {"method", "engine", "extracted_at", "lease_token"}
        assert (meta["method"], meta["engine"]) == ("ocr", "unified-ocr")

    @pytest.mark.asyncio
    async def test_fields_from_existing_text_keep_token_and_inflight_worker_delivers(
        self, db_session, seeded, monkeypatch,
    ):
        """对照：已完成、有全文没字段时只写字段 ⇒ 令牌原样保留，在途 worker 照常交付（不放行也不额外阻断）。"""
        from app.services.ocr_fields_service import OcrFieldsService

        att, claim, claimed_meta = await _claimed_with_meta(db_session, seeded)
        _stub_worker_extract(monkeypatch, "worker 提取出的文字")
        current = await _reload(db_session, att.id)  # 在途期间别处写了全文、标了完成，但没写字段
        current.ocr_status, current.ocr_text = "completed", "已有全文 金额 100"
        await db_session.commit()
        svc = OcrFieldsService(db_session)
        monkeypatch.setattr(svc, "_extract_fields_from_text", AsyncMock(return_value=dict(self.FIELDS)))

        body, code = await svc.get_or_trigger_ocr_fields(att.id)
        await db_session.commit()
        assert code == 200 and body["fields"] == self.FIELDS
        assert (await _reload(db_session, att.id)).ocr_fields_cache["_extract_meta"] == claimed_meta
        status = await worker.process_attachment_claim(claim, session_factory=_factory_of(db_session))

        assert status == "completed"
        after = await _reload(db_session, att.id)
        assert after.ocr_text == "worker 提取出的文字"
        assert after.ocr_fields_cache["_extract_meta"]["lease_token"] == claim.lease_token
