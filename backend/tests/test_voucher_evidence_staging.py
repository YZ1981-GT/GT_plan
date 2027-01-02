"""先识别后匹配、压缩包限额、拆分确认、暂存清理（spec voucher-evidence-recognition-ai 任务 4）。"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.voucher_evidence_staging import (
    blobs_to_release,
    due_staging,
    inspect_zip,
    plan_pdf_pages,
)
from app.services.voucher_sampling_ledger_match import LedgerVoucher, match_recognized

V1 = LedgerVoucher("k1", "2025-06-30", "记", "12", "2025-06-30 记-12")
V2 = LedgerVoucher("k2", "2025-06-30", "记", "12", "2025-06-30 记-12（另一套账）")
AMOUNTS = {"k1": [Decimal("100.00")], "k2": [Decimal("8.00")]}


def test_scan_filename_gets_a_suggestion_and_does_not_auto_mount() -> None:
    found = match_recognized(
        "扫描全能王 2025-06-30 14.32.pdf", "记-12", "2025-06-30", [Decimal("100")],
        [V1], AMOUNTS,
    )
    assert found.status == "suggested"
    assert found.voucher_key is None
    assert found.candidates == [V1]
    assert "建议挂到" in found.reason


def test_several_candidates_are_not_auto_mounted() -> None:
    found = match_recognized("scan.pdf", "12", "2025-06-30", [], [V1, V2], {})
    assert found.status == "ambiguous"
    assert found.voucher_key is None
    assert len(found.candidates) == 2


def test_pdf_split_stays_unconfirmed() -> None:
    groups = plan_pdf_pages([
        {"page": 1, "voucher_no": "12", "voucher_date": "2025-06-01"},
        {"page": 2, "voucher_no": "12", "voucher_date": "2025-06-01"},
        {"page": 3, "voucher_no": "13", "voucher_date": "2025-06-02"},
    ])
    assert [group["pages"] for group in groups] == [[1, 2], [3]]
    assert all(group["confirmed"] is False for group in groups)


def test_zip_rejects_too_many_files() -> None:
    members = [(f"{i}.pdf", 10) for i in range(31)]
    assert inspect_zip(members)["ok"] is False


def test_cleanup_drops_expired_staging_but_keeps_referenced_blobs() -> None:
    now = datetime(2025, 6, 2, tzinfo=timezone.utc)
    old = now - timedelta(hours=25)
    fresh = now - timedelta(hours=1)
    rows = [
        {"id": "expired", "staged_at": old, "confirmed": False, "blob_id": "blob-a"},
        {"id": "fresh", "staged_at": fresh, "confirmed": False, "blob_id": "blob-b"},
        {"id": "kept", "staged_at": old, "confirmed": True, "blob_id": "blob-c"},
    ]
    due = due_staging(rows, now)
    assert [row["id"] for row in due] == ["expired"]
    # blob-a 仍被另一份正式附件引用时不释放
    assert blobs_to_release(["blob-a"], {"blob-a"}) == []
    assert blobs_to_release(["blob-a"], set()) == ["blob-a"]

import io
import zipfile
from types import SimpleNamespace
from uuid import uuid4

import fitz
import pytest

from app.services.voucher_evidence_staging import (
    ZipRejected,
    _stage_one,
    _suggest,
    confirm_staged,
    match_payload,
    pdf_page_texts,
    unpack_zip,
)
from app.services.voucher_sampling_ledger_match import FileMatch, Recognized


def test_suggestion_payload_does_not_carry_a_voucher_key() -> None:
    found = match_recognized(
        "扫描全能王 2025-06-30 14.32.pdf", "记-12", "2025-06-30", [Decimal("100")],
        [V1], AMOUNTS,
    )
    payload = match_payload(found)
    assert payload["status"] == "suggested"
    assert payload["voucher_key"] is None

    several = match_recognized("scan.pdf", "12", "2025-06-30", [], [V1, V2], {})
    payload = match_payload(several)
    assert payload["status"] == "ambiguous"
    assert payload["voucher_key"] is None
    assert len(payload["candidates"]) == 2


def test_zip_slip_rejects_the_whole_archive() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("../evil.pdf", b"not-a-real-pdf")
        archive.writestr("ok.pdf", b"ok")
    with pytest.raises(ZipRejected) as caught:
        unpack_zip(buf.getvalue())
    assert "路径" in caught.value.reason


def test_zip_over_the_file_count_is_rejected_before_use() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for index in range(31):
            archive.writestr(f"{index}.pdf", b"x")
    with pytest.raises(ZipRejected):
        unpack_zip(buf.getvalue())


def test_pdf_pages_plan_stays_unconfirmed() -> None:
    doc = fitz.open()
    try:
        for text in ("NO-12", "NO-13"):
            page = doc.new_page()
            page.insert_text((72, 72), text)
        content = doc.tobytes()
    finally:
        doc.close()
    pages = pdf_page_texts(content)
    assert [page["page"] for page in pages] == [1, 2]
    assert "NO-12" in pages[0]["text"]
    groups = plan_pdf_pages([
        {"page": 1, "voucher_no": "12", "voucher_date": "2025-06-01"},
        {"page": 2, "voucher_no": "13", "voucher_date": "2025-06-02"},
    ])
    assert all(group["confirmed"] is False for group in groups)
    found = _suggest("整月.pdf", Recognized(), [V1], AMOUNTS, groups)
    assert isinstance(found, FileMatch)
    assert found.voucher_key is None
    assert found.status == "ambiguous"


def _att(name: str = "扫描全能王 2025-06-30 14.32.pdf"):
    return SimpleNamespace(
        id=uuid4(), project_id=uuid4(), file_name=name, is_deleted=False,
        ocr_fields_cache=None, ocr_text=None, ocr_status="pending",
        storage_type="local", file_path="storage/x.pdf", paperless_document_id=None,
        current_version_id=None,
    )


async def test_stage_scan_suggests_and_does_not_mount(monkeypatch) -> None:
    att = _att()
    mounted = []

    async def store(*_a, **_k):
        return att

    async def links(*_a, **_k):
        return 0

    async def recognize(name, content, *, role):
        return "记-12", None, Recognized(
            voucher_no="记-12", voucher_date="2025-06-30", amounts=[Decimal("100.00")], method="rule",
        )

    async def attach(*_a, **_k):
        mounted.append(True)
        raise AssertionError("暂存不能挂凭证")

    monkeypatch.setattr("app.services.voucher_evidence_staging._store_staged", store)
    monkeypatch.setattr("app.services.voucher_evidence_staging.voucher_link_count", links)
    monkeypatch.setattr("app.services.voucher_evidence_staging._recognize_file", recognize)
    monkeypatch.setattr("app.services.voucher_sampling_ledger_evidence.attach_file", attach)
    monkeypatch.setattr("app.services.workpaper_evidence_intake.create_evidence", attach)
    item = await _stage_one(
        None, att.project_id, SimpleNamespace(role="auditor", id=uuid4()),
        att.file_name, b"scan", [V1], AMOUNTS, datetime.now(timezone.utc),
    )
    assert item["status"] == "suggested"
    assert item["voucher_key"] is None
    assert item["mounted"] is False
    assert item["attachment_id"] == str(att.id)
    assert att.ocr_fields_cache["staging"]["confirmed"] is False
    assert mounted == []


async def test_stage_several_candidates_are_not_mounted(monkeypatch) -> None:
    att = _att("scan.pdf")

    async def store(*_a, **_k):
        return att

    async def links(*_a, **_k):
        return 0

    async def recognize(name, content, *, role):
        return "", None, Recognized(voucher_no="12", voucher_date="2025-06-30", method="rule")

    monkeypatch.setattr("app.services.voucher_evidence_staging._store_staged", store)
    monkeypatch.setattr("app.services.voucher_evidence_staging.voucher_link_count", links)
    monkeypatch.setattr("app.services.voucher_evidence_staging._recognize_file", recognize)
    item = await _stage_one(
        None, att.project_id, SimpleNamespace(role="auditor", id=uuid4()),
        att.file_name, b"scan", [V1, V2], {}, datetime.now(timezone.utc),
    )
    assert item["status"] == "ambiguous"
    assert item["voucher_key"] is None
    assert len(item["candidates"]) == 2
    assert att.ocr_fields_cache["staging"]["confirmed"] is False


async def test_split_confirm_mounts_only_when_asked(monkeypatch) -> None:
    att = _att("整月.pdf")
    doc = fitz.open()
    try:
        doc.new_page()
        doc.new_page()
        content = doc.tobytes()
    finally:
        doc.close()
    plan = plan_pdf_pages([
        {"page": 1, "voucher_no": "12", "voucher_date": "2025-06-01"},
        {"page": 2, "voucher_no": "13", "voucher_date": "2025-06-02"},
    ])
    assert all(group["confirmed"] is False for group in plan)
    att.ocr_fields_cache = {"staging": {"at": datetime.now(timezone.utc).isoformat(), "confirmed": False, "plan": plan}}
    calls = []

    class DB:
        async def get(self, model, ident):
            return att

        async def flush(self):
            return None

    async def links(*_a, **_k):
        return 0

    async def read_bytes(*_a, **_k):
        return content

    async def attach(db, project_id, user, *, voucher_key, file_name, content):
        opened = fitz.open(stream=content, filetype="pdf")
        try:
            calls.append({"voucher_key": voucher_key, "file_name": file_name, "pages": opened.page_count})
        finally:
            opened.close()
        return {"status": "uploaded", "voucher_key": voucher_key}

    monkeypatch.setattr("app.services.voucher_evidence_staging.voucher_link_count", links)
    monkeypatch.setattr("app.services.voucher_evidence_staging._read_bytes", read_bytes)
    monkeypatch.setattr("app.services.voucher_sampling_ledger_evidence.attach_file", attach)

    with pytest.raises(Exception) as refused:
        await confirm_staged(DB(), att.project_id, SimpleNamespace(id=uuid4()), attachment_id=att.id, voucher_key=V1.key)
    assert calls == []
    assert "按页确认" in refused.value.detail
    assert all(group["confirmed"] is False for group in att.ocr_fields_cache["staging"]["plan"])

    result = await confirm_staged(
        DB(), att.project_id, SimpleNamespace(id=uuid4()), attachment_id=att.id,
        groups=[{"pages": [1], "voucher_key": V1.key}, {"pages": [2], "voucher_key": V2.key}],
    )
    assert [call["voucher_key"] for call in calls] == [V1.key, V2.key]
    assert [call["pages"] for call in calls] == [1, 1]
    assert result["confirmed"] is True
    assert all(group["confirmed"] is True for group in att.ocr_fields_cache["staging"]["plan"])

async def test_cleanup_does_not_release_a_blob_another_attachment_still_uses(monkeypatch) -> None:
    """过期暂存删掉自己的版本后，只释放已经没有附件再引用的资产块。"""
    import hashlib
    import uuid

    import sqlalchemy as sa

    from app.models.asset_blob_models import AssetBlob
    from app.models.evidence_governance_models import AttachmentVersion
    from app.services.voucher_evidence_staging import cleanup_expired_staging
    from tests.attachment_security_baseline._world import add_attachment, sqlite_attachment_world

    async with sqlite_attachment_world(monkeypatch) as world:
        def _prepare(sync_session):
            conn = sync_session.connection()
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            AssetBlob.__table__.create(conn, checkfirst=True)

        await world.db.run_sync(_prepare)
        actor = await world.user()
        now = datetime.now(timezone.utc)
        old = (now - timedelta(hours=25)).isoformat()

        async def blob(key: str) -> AssetBlob:
            return await world._add(AssetBlob(
                id=uuid.uuid4(), storage_type="local", storage_key=key,
                content_hash=hashlib.sha256(key.encode()).hexdigest(), byte_size=len(key),
                detected_media_type="application/pdf", actor_type="user", actor_user_id=actor.id,
            ))

        shared = await blob("storage/shared.pdf")
        orphan = await blob("storage/orphan.pdf")
        expired_shared = await add_attachment(
            world, world.target, file_name="shared.pdf", file_path=shared.storage_key, is_deleted=False,
        )
        expired_orphan = await add_attachment(
            world, world.target, file_name="orphan.pdf", file_path=orphan.storage_key, is_deleted=False,
        )
        keeper = await add_attachment(
            world, world.target, file_name="keeper.pdf", file_path=shared.storage_key, is_deleted=False,
        )
        for att, target_blob in ((expired_shared, shared), (expired_orphan, orphan), (keeper, shared)):
            await world._add(AttachmentVersion(
                id=uuid.uuid4(), attachment_id=att.id, project_id=world.target.id, audit_year=2025, version_no=1,
                content_hash=target_blob.content_hash, storage_type="local", storage_key=target_blob.storage_key,
                blob_id=target_blob.id, availability="available", actor_type="user", actor_user_id=actor.id,
            ))
        for att in (expired_shared, expired_orphan):
            att.ocr_fields_cache = {"staging": {"at": old, "confirmed": False}}
        await world.db.flush()

        # 这个 SQLite 世界不开外键。另一份附件仍引用 shared 时，按 PG 的 RESTRICT 拒绝删除这一块。
        real_execute = world.db.execute

        def _deletes_shared(statement) -> bool:
            if not isinstance(statement, sa.sql.dml.Delete) or statement.table.name != "asset_blobs":
                return False
            found = False

            def walk(obj) -> None:
                nonlocal found
                if obj is None or found:
                    return
                if getattr(obj, "value", None) == shared.id or getattr(obj, "effective_value", None) == shared.id:
                    found = True
                    return
                for child in obj.get_children(omit_attrs=()):
                    walk(child)

            for crit in statement._where_criteria:
                walk(crit)
            return found

        async def fk_restrict(statement, params=None, *args, **kwargs):
            if _deletes_shared(statement):
                from sqlalchemy.exc import IntegrityError
                raise IntegrityError(str(statement), params, Exception("still referenced"))
            return await real_execute(statement, params, *args, **kwargs)

        monkeypatch.setattr(world.db, "execute", fk_restrict)
        result = await cleanup_expired_staging(world.db, now=now, project_id=world.target.id)
        assert set(result["deleted"]) == {str(expired_shared.id), str(expired_orphan.id)}
        assert str(keeper.id) not in result["deleted"]

        async def exists(blob_id) -> bool:
            count = (await world.db.execute(
                sa.select(sa.func.count()).select_from(AssetBlob).where(AssetBlob.id == blob_id)
            )).scalar_one()
            return int(count) == 1

        assert await exists(shared.id) is True
        assert await exists(orphan.id) is False
        left = (await world.db.execute(
            sa.select(AttachmentVersion.blob_id).where(AttachmentVersion.attachment_id == keeper.id)
        )).scalars().all()
        assert shared.id in left
        dangling = (await world.db.execute(
            sa.select(sa.func.count()).select_from(AttachmentVersion).where(AttachmentVersion.blob_id == orphan.id)
        )).scalar_one()
        assert int(dangling) == 0


def test_multi_voucher_pdf_split_end_to_end() -> None:
    """R1.3: 3 页 PDF 按凭证号分两组，slice 后每组页数和文字内容完整（端到端）。"""
    doc = fitz.open()
    try:
        for text in ("NO-0001 2025-06-01", "NO-0001 2025-06-01", "NO-0002 2025-06-02"):
            page = doc.new_page()
            page.insert_text((72, 72), text)
        content = doc.tobytes()
    finally:
        doc.close()

    # 1) 按页抽文字
    pages = pdf_page_texts(content)
    assert len(pages) == 3
    assert "NO-0001" in pages[0]["text"]
    assert "NO-0001" in pages[1]["text"]
    assert "NO-0002" in pages[2]["text"]

    # 2) 按凭证号分组
    plan = plan_pdf_pages([
        {"page": 1, "voucher_no": "0001", "voucher_date": "2025-06-01"},
        {"page": 2, "voucher_no": "0001", "voucher_date": "2025-06-01"},
        {"page": 3, "voucher_no": "0002", "voucher_date": "2025-06-02"},
    ])
    assert len(plan) == 2
    assert plan[0]["pages"] == [1, 2]
    assert plan[0]["voucher_no"] == "0001"
    assert plan[1]["pages"] == [3]
    assert plan[1]["voucher_no"] == "0002"
    assert all(group["confirmed"] is False for group in plan)

    # 3) 切片并校验页数和文字
    from app.services.voucher_evidence_staging import slice_pdf

    part_a = slice_pdf(content, [1, 2])
    doc_a = fitz.open(stream=part_a, filetype="pdf")
    try:
        assert doc_a.page_count == 2
        assert "NO-0001" in doc_a[0].get_text("text")
        assert "NO-0001" in doc_a[1].get_text("text")
    finally:
        doc_a.close()

    part_b = slice_pdf(content, [3])
    doc_b = fitz.open(stream=part_b, filetype="pdf")
    try:
        assert doc_b.page_count == 1
        assert "NO-0002" in doc_b[0].get_text("text")
    finally:
        doc_b.close()


def test_pdf_page_texts_returns_empty_for_image_only_page() -> None:
    """R1.3 边界：第 2 页是纯图片页（无可提取文字），不崩且返回空文字。"""
    doc = fitz.open()
    try:
        # 第 1 页有文字
        page1 = doc.new_page()
        page1.insert_text((72, 72), "NO-0001 2025-06-01")
        # 第 2 页纯空白（模拟扫描图片页，没有 OCR 文字层）
        doc.new_page()
        content = doc.tobytes()
    finally:
        doc.close()

    pages = pdf_page_texts(content)
    assert len(pages) == 2
    assert "NO-0001" in pages[0]["text"]
    # 第 2 页文字为空或纯空白
    assert pages[1]["text"].strip() == ""
