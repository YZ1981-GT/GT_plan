"""治理 OCR 提交校验归属与哈希、worker 核对原件字节哈希（spec attachment-evidence-policy-closure R7）。

真 SQLite + 真 ORM（与 ``test_attachment_ocr_worker.py`` 同口径）：

- ``OCRGovernanceOrchestrator.submit_ocr_job`` 建任务前按顺序校验：附件属于本项目 / 未删除 / 年度一致
  （否则脱敏 SCOPE_NOT_FOUND_OR_FORBIDDEN）→ 版本存在（否则 METADATA_INCOMPLETE）→ 版本属于所报附件
  （否则 404）→ 所报哈希不区分大小写等于版本哈希（版本无哈希 METADATA_INCOMPLETE，不等 VERSION_CONFLICT）；
  任一不满足都不建任务。任务与幂等键按版本登记的哈希建（复盘 B4 / B5）。
- ``process_governance_job`` 按任务所绑版本的存储位置取原件（复盘 B2，不读附件当前文件），核对
  ``sha256(content) == job.content_hash``，对不上落 failed、原因原样写入，不产出识别结果。
"""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import tests.conftest  # noqa: F401  注册全部模型 + SQLite JSONB 兼容
from app.models.attachment_models import Attachment
from app.models.base import Base
from app.models.evidence_governance_models import (
    AttachmentVersion,
    OcrJob,
    OcrJobTransition,
    OcrResult,
    ServiceIdentity,
)
from app.services.evidence_governance.frozen_contracts import (
    ActorContext,
    EvidenceErrorCode,
    EvidenceGovernanceError,
)
from app.services.evidence_governance.ocr_governance import (
    OCRGovernanceOrchestrator,
    compute_idempotency_key,
)
from app.workers import attachment_ocr_worker as worker

YEAR = 2025
CONTENT = "科目,金额\n应收账款,100\n".encode("utf-8")
CONTENT_HASH = hashlib.sha256(CONTENT).hexdigest()


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        ServiceIdentity.__table__, Attachment.__table__, AttachmentVersion.__table__,
        OcrJob.__table__, OcrJobTransition.__table__, OcrResult.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _seed(factory, tmp_path, *, project_id=None, audit_year=YEAR, deleted=False,
                version_hash=CONTENT_HASH):
    """一份附件 + 一个版本，返回 (sid, project_id, attachment_id, version_id, path)。"""
    path = tmp_path / f"{uuid.uuid4().hex[:8]}.csv"
    path.write_bytes(CONTENT)
    project_id = project_id or uuid.uuid4()
    att_id, ver_id = uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        sid = await worker.ensure_service_identity(db)
        db.add(Attachment(
            id=att_id, project_id=project_id, audit_year=audit_year, file_name=path.name,
            file_path=path.as_posix(), file_type="csv", file_size=len(CONTENT), storage_type="local",
            ocr_status="completed", is_deleted=deleted, actor_type="service", actor_service_identity_id=sid,
        ))
        db.add(AttachmentVersion(
            id=ver_id, attachment_id=att_id, project_id=project_id, audit_year=audit_year, version_no=1,
            storage_type="local", storage_key=path.as_posix(), content_hash=version_hash,
            actor_type="service", actor_service_identity_id=sid,
        ))
        await db.commit()
    return sid, project_id, att_id, ver_id, path


async def _submit(factory, sid, *, project_id, attachment_id, version_id, content_hash=CONTENT_HASH,
                  audit_year=YEAR):
    async with factory() as db:
        job, created = await OCRGovernanceOrchestrator(db).submit_ocr_job(
            project_id=project_id, audit_year=audit_year, attachment_id=attachment_id,
            attachment_version_id=version_id, content_hash=content_hash,
            actor=ActorContext.for_service(sid),
        )
        await db.commit()
        return job.id, created


async def _job_count(factory) -> int:
    async with factory() as db:
        return (await db.execute(sa.select(sa.func.count()).select_from(OcrJob))).scalar_one()


async def _rejected(factory, sid, **kwargs) -> EvidenceGovernanceError:
    with pytest.raises(EvidenceGovernanceError) as info:
        await _submit(factory, sid, **kwargs)
    assert await _job_count(factory) == 0, "被拒的提交不得建任务"
    return info.value


# ── 提交校验 ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_same_project_version_and_hash_creates_job(factory, tmp_path):
    """对照组：版本属于附件、附件属于本项目、哈希一致 ⇒ 建任务（校验不是一律拒绝）。"""
    sid, pid, att, ver, _ = await _seed(factory, tmp_path)
    job_id, created = await _submit(factory, sid, project_id=pid, attachment_id=att, version_id=ver)
    assert created is True
    async with factory() as db:
        job = await db.get(OcrJob, job_id)
        assert (job.project_id, job.attachment_id, job.content_hash) == (pid, att, CONTENT_HASH)


@pytest.mark.asyncio
async def test_attachment_of_another_project_is_rejected(factory, tmp_path):
    """附件属于 B 项目、在 A 项目下提交 ⇒ 脱敏 404，消息不带 B 项目任何信息。"""
    sid, other_pid, att, ver, _ = await _seed(factory, tmp_path)
    my_pid = uuid.uuid4()
    err = await _rejected(factory, sid, project_id=my_pid, attachment_id=att, version_id=ver)
    assert err.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN
    assert err.http_status == 404
    assert str(other_pid) not in str(err) and str(att) not in str(err)


@pytest.mark.asyncio
async def test_version_of_another_attachment_is_rejected(factory, tmp_path):
    """版本属于本项目另一份附件 ⇒ 拒绝（不能拿别的附件的版本替本附件提交）。"""
    sid, pid, att_a, _ver_a, _ = await _seed(factory, tmp_path)
    _sid, _pid, _att_b, ver_b, _ = await _seed(factory, tmp_path, project_id=pid)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att_a, version_id=ver_b)
    assert err.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN


@pytest.mark.asyncio
async def test_deleted_attachment_is_rejected(factory, tmp_path):
    sid, pid, att, ver, _ = await _seed(factory, tmp_path, deleted=True)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att, version_id=ver)
    assert err.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN


@pytest.mark.asyncio
async def test_attachment_year_must_match_submit_year(factory, tmp_path):
    """附件有审计年度时须等于本次年度；附件未填年度时不按年度拒绝。"""
    sid, pid, att, ver, _ = await _seed(factory, tmp_path, audit_year=2024)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att, version_id=ver)
    assert err.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN

    sid, pid, att, ver, _ = await _seed(factory, tmp_path, audit_year=None)
    _job_id, created = await _submit(factory, sid, project_id=pid, attachment_id=att, version_id=ver)
    assert created is True


@pytest.mark.asyncio
async def test_hash_not_matching_version_is_rejected(factory, tmp_path):
    sid, pid, att, ver, _ = await _seed(factory, tmp_path)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att, version_id=ver,
                          content_hash="f" * 64)
    assert err.error_code == EvidenceErrorCode.VERSION_CONFLICT
    assert str(err) == "提交的内容哈希与附件版本不一致"


@pytest.mark.asyncio
async def test_missing_version_keeps_metadata_incomplete_hint(factory, tmp_path):
    """版本不存在沿用原有 422 中文可行动提示。"""
    sid, pid, att, _ver, _ = await _seed(factory, tmp_path)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att, version_id=uuid.uuid4())
    assert err.error_code == EvidenceErrorCode.METADATA_INCOMPLETE
    assert "不可变版本快照" in str(err)


@pytest.mark.asyncio
async def test_cross_project_submit_does_not_reuse_existing_job(factory, tmp_path):
    """B 项目已有该版本的任务；A 项目拿同一版本提交 ⇒ 拒绝，不返回 B 的任务、也不新建。"""
    sid, pid_b, att, ver, _ = await _seed(factory, tmp_path)
    await _submit(factory, sid, project_id=pid_b, attachment_id=att, version_id=ver)
    with pytest.raises(EvidenceGovernanceError) as info:
        await _submit(factory, sid, project_id=uuid.uuid4(), attachment_id=att, version_id=ver)
    assert info.value.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN
    assert await _job_count(factory) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["other_project", "deleted", "year_mismatch", "no_attachment"])
async def test_attachment_scope_is_checked_before_version_existence(factory, tmp_path, case):
    """复盘 B5：附件不属于本项目时，版本 id 不存在也给 404 而不是 422（不能借 422/404 探测别的项目的版本）。"""
    sid, pid, att, _ver, _ = await _seed(
        factory, tmp_path, deleted=case == "deleted", audit_year=2024 if case == "year_mismatch" else YEAR,
    )
    project_id = uuid.uuid4() if case == "other_project" else pid
    attachment_id = uuid.uuid4() if case == "no_attachment" else att
    err = await _rejected(factory, sid, project_id=project_id, attachment_id=attachment_id,
                          version_id=uuid.uuid4())
    assert err.error_code == EvidenceErrorCode.SCOPE_NOT_FOUND_OR_FORBIDDEN
    assert err.http_status == 404
    assert "不可变版本快照" not in str(err)


@pytest.mark.asyncio
async def test_hash_compared_case_and_space_insensitively_job_keeps_version_hash(factory, tmp_path):
    """复盘 B4：Get-FileHash 输出大写也能提交；任务与幂等键按版本登记的哈希建，大小写不同的两次提交复用同一任务。"""
    sid, pid, att, ver, _ = await _seed(factory, tmp_path)
    job_id, created = await _submit(factory, sid, project_id=pid, attachment_id=att, version_id=ver,
                                    content_hash=CONTENT_HASH.upper())
    assert created is True
    async with factory() as db:
        job = await db.get(OcrJob, job_id)
        assert job.content_hash == CONTENT_HASH
        assert job.idempotency_key == compute_idempotency_key(ver, CONTENT_HASH, None)

    again_id, created_again = await _submit(factory, sid, project_id=pid, attachment_id=att, version_id=ver,
                                            content_hash=f"  {CONTENT_HASH}\n")
    assert (again_id, created_again) == (job_id, False)
    assert await _job_count(factory) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("version_hash", [None, "", "   "], ids=["none", "empty", "blank"])
async def test_version_without_hash_is_metadata_incomplete(factory, tmp_path, version_hash):
    """复盘 B4：版本没有登记哈希时无从核对 ⇒ 422 可行动提示，不报「不一致」。"""
    sid, pid, att, ver, _ = await _seed(factory, tmp_path, version_hash=version_hash)
    err = await _rejected(factory, sid, project_id=pid, attachment_id=att, version_id=ver)
    assert err.error_code == EvidenceErrorCode.METADATA_INCOMPLETE
    assert err.http_status == 422
    assert str(err) == "该附件版本没有内容哈希，无法核对，请重新上传后再提交"


# ── worker 核对原件字节哈希 ─────────────────────────────────────────────────────


async def _insert_job(factory, sid, *, project_id, attachment_id, version_id, job_hash: str) -> uuid.UUID:
    """直插一条 queued 治理任务（绕过提交校验：模拟存量任务、或提交后附件内容被换）。"""
    async with factory() as db:
        job = OcrJob(
            id=uuid.uuid4(), project_id=project_id, audit_year=YEAR, attachment_id=attachment_id,
            attachment_version_id=version_id, content_hash=job_hash, idempotency_key="k-" + uuid.uuid4().hex,
            state="queued", progress=0, attempt_count=0, max_attempts=5,
            actor_type="service", actor_service_identity_id=sid,
        )
        db.add(job)
        await db.commit()
        return job.id


async def _queued_job(factory, tmp_path, *, job_hash: str):
    sid, pid, att, ver, path = await _seed(factory, tmp_path)
    job_id = await _insert_job(factory, sid, project_id=pid, attachment_id=att, version_id=ver, job_hash=job_hash)
    return job_id, path


async def _add_version(factory, sid, *, project_id, attachment_id, version_no: int, storage_key: str,
                       content_hash: str | None, storage_type: str = "local", config_snapshot=None) -> uuid.UUID:
    """给已有附件追加一个版本行（资产投影的折叠版本形态：attachment_id 指向根附件）。"""
    ver_id = uuid.uuid4()
    async with factory() as db:
        db.add(AttachmentVersion(
            id=ver_id, attachment_id=attachment_id, project_id=project_id, audit_year=YEAR,
            version_no=version_no, storage_type=storage_type, storage_key=storage_key,
            content_hash=content_hash, config_snapshot=config_snapshot,
            actor_type="service", actor_service_identity_id=sid,
        ))
        await db.commit()
    return ver_id


async def _assert_failed_without_result(factory, job_id, message: str) -> None:
    async with factory() as db:
        job = await db.get(OcrJob, job_id)
        assert (job.state, job.error_message) == ("failed", message)
        results = (await db.execute(sa.select(sa.func.count()).select_from(OcrResult))).scalar_one()
        assert results == 0, "失败的任务不得产出识别结果"


@pytest.mark.asyncio
async def test_worker_fails_job_when_bytes_do_not_match_job_hash(factory, tmp_path):
    job_id, path = await _queued_job(factory, tmp_path, job_hash=CONTENT_HASH)
    path.write_bytes("科目,金额\n应收账款,999\n".encode("utf-8"))  # 提交后原件被换
    status = await worker.process_governance_job(job_id, session_factory=factory)
    assert status == "failed"
    async with factory() as db:
        job = await db.get(OcrJob, job_id)
        assert job.state == "failed"
        assert job.error_message == "附件内容与提交识别时的版本不一致，请重新提交"
        results = (await db.execute(sa.select(sa.func.count()).select_from(OcrResult))).scalar_one()
        assert results == 0, "哈希不一致不得产出识别结果"


@pytest.mark.asyncio
async def test_worker_completes_when_bytes_match_job_hash(factory, tmp_path):
    """对照组：字节哈希一致 ⇒ 正常识别（核对不是一律失败）。"""
    job_id, _path = await _queued_job(factory, tmp_path, job_hash=CONTENT_HASH)
    status = await worker.process_governance_job(job_id, session_factory=factory)
    assert status == "completed"
    async with factory() as db:
        job = await db.get(OcrJob, job_id)
        assert job.state == "awaiting_confirmation"
        result = (await db.execute(sa.select(OcrResult).where(OcrResult.ocr_job_id == job_id))).scalar_one()
        assert "应收账款" in (result.raw_text or "")


@pytest.mark.asyncio
async def test_worker_hash_check_ignores_case(factory, tmp_path):
    """存量任务可能存了大写哈希：worker 核对时同样去空白、不区分大小写。"""
    job_id, _path = await _queued_job(factory, tmp_path, job_hash=f" {CONTENT_HASH.upper()} ")
    assert await worker.process_governance_job(job_id, session_factory=factory) == "completed"


# ── worker 按任务所绑版本取原件（复盘 B2）────────────────────────────────────────

V2_CONTENT = "科目,金额\n应收账款,200\n".encode("utf-8")
V2_HASH = hashlib.sha256(V2_CONTENT).hexdigest()


@pytest.mark.asyncio
async def test_worker_reads_bound_version_not_attachment_current_file(factory, tmp_path):
    """资产投影把新版本折叠到根附件上，根附件 file_path 仍是第 1 版：任务绑第 2 版 ⇒ 识别第 2 版的字节。"""
    sid, pid, root, _v1, _path = await _seed(factory, tmp_path)
    v2_path = tmp_path / "v2.csv"
    v2_path.write_bytes(V2_CONTENT)
    v2 = await _add_version(factory, sid, project_id=pid, attachment_id=root, version_no=2,
                            storage_key=v2_path.as_posix(), content_hash=V2_HASH)
    job_id, created = await _submit(factory, sid, project_id=pid, attachment_id=root, version_id=v2,
                                    content_hash=V2_HASH)
    assert created is True

    assert await worker.process_governance_job(job_id, session_factory=factory) == "completed"
    async with factory() as db:
        result = (await db.execute(sa.select(OcrResult).where(OcrResult.ocr_job_id == job_id))).scalar_one()
        assert result.attachment_version_id == v2
        assert "200" in result.raw_text and "100" not in result.raw_text


@pytest.mark.asyncio
async def test_worker_prefers_finalized_storage_over_staged_key(factory, tmp_path):
    """治理上传 finalize 后版本行 storage_key 是暂存定位符：原件位置以 config_snapshot.finalized_storage 为准。"""
    sid, pid, root, _v1, _path = await _seed(factory, tmp_path)
    final_path = tmp_path / "finalized.csv"
    final_path.write_bytes(V2_CONTENT)
    finalized = {"storage_type": "local", "storage_key": final_path.as_posix(), "file_path": final_path.as_posix()}
    v2 = await _add_version(factory, sid, project_id=pid, attachment_id=root, version_no=2,
                            storage_type="quarantine", storage_key="staged/" + uuid.uuid4().hex,
                            content_hash=V2_HASH, config_snapshot={"finalized_storage": finalized})
    job_id = await _insert_job(factory, sid, project_id=pid, attachment_id=root, version_id=v2, job_hash=V2_HASH)

    assert await worker.process_governance_job(job_id, session_factory=factory) == "completed"
    async with factory() as db:
        result = (await db.execute(sa.select(OcrResult).where(OcrResult.ocr_job_id == job_id))).scalar_one()
        assert "200" in result.raw_text


@pytest.mark.asyncio
async def test_worker_fails_job_whose_version_belongs_to_another_attachment(factory, tmp_path):
    """两份附件内容相同：若不核对版本归属，读哪一份哈希都对得上 ⇒ 失败只可能来自归属核对。"""
    sid, pid, att_a, _ver_a, _ = await _seed(factory, tmp_path)
    _sid, _pid, _att_b, ver_b, _ = await _seed(factory, tmp_path, project_id=pid)
    job_id = await _insert_job(factory, sid, project_id=pid, attachment_id=att_a, version_id=ver_b,
                               job_hash=CONTENT_HASH)

    assert await worker.process_governance_job(job_id, session_factory=factory) == "failed"
    await _assert_failed_without_result(
        factory, job_id, "附件内容提取失败：任务绑定的附件版本不存在，请重新提交识别",
    )


@pytest.mark.asyncio
async def test_worker_fails_job_whose_attachment_belongs_to_another_project(factory, tmp_path):
    """存量任务挂在 A 项目、附件却属于 B 项目（共享库实见）：不识别。"""
    sid, _pid, att, ver, _ = await _seed(factory, tmp_path)
    job_id = await _insert_job(factory, sid, project_id=uuid.uuid4(), attachment_id=att, version_id=ver,
                               job_hash=CONTENT_HASH)

    assert await worker.process_governance_job(job_id, session_factory=factory) == "failed"
    await _assert_failed_without_result(factory, job_id, "附件内容提取失败：附件不存在或已删除")


@pytest.mark.asyncio
async def test_version_source_paperless_doc_id_follows_version(factory):
    """Paperless 文档编号：版本就是附件当前文件 ⇒ 用附件登记的编号；折叠版本是另一份文档 ⇒ 从版本位置解析。"""
    pid, root = uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        sid = await worker.ensure_service_identity(db)
        # 当前文件的位置解析不出编号，只能靠附件登记的编号
        db.add(Attachment(
            id=root, project_id=pid, audit_year=YEAR, file_name="合同.pdf", file_path="paperless://legacy-key",
            file_type="pdf", file_size=1, storage_type="paperless", paperless_document_id=5,
            ocr_status="completed", actor_type="service", actor_service_identity_id=sid,
        ))
        await db.commit()
    v1 = await _add_version(factory, sid, project_id=pid, attachment_id=root, version_no=1,
                            storage_type="paperless", storage_key="paperless://legacy-key", content_hash=CONTENT_HASH)
    v2 = await _add_version(factory, sid, project_id=pid, attachment_id=root, version_no=2,
                            storage_type="paperless", storage_key="paperless://documents/77", content_hash=V2_HASH)

    async with factory() as db:
        for version_id, expected in ((v1, ("paperless://legacy-key", 5)), (v2, ("paperless://documents/77", 77))):
            job = SimpleNamespace(project_id=pid, attachment_id=root, attachment_version_id=version_id)
            att, storage_type, key, doc_id = await worker._job_version_source(db, job)
            assert (att.id, storage_type, (key, doc_id)) == (root, "paperless", expected)
