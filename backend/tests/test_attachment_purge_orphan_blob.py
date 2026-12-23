"""永久删除时清掉无人引用的资产块（spec attachment-evidence-policy-closure 实走发现）。

改造前附件永久删除、项目永久删除都只删治理版本、不删版本所指的 asset_blobs 行 ⇒ 每次都留孤儿资产块
（资产块没有项目列，项目清除按外键推导的删除范围里也没有它）。资产块仍被别处引用时（知识库 / AI 运行资源，
外键 RESTRICT）要保留，连同它的字节。SQLite 世界不开外键，「仍被引用」用桩模拟；PG 用例用真外键。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app.core.time_utils import utcnow
from app.models.asset_blob_models import AssetBlob
from app.models.evidence_governance_models import AttachmentVersion
from app.services import attachment_permanent_delete_service as purge
from app.services.project_purge_service import ProjectPurgeService
from tests.attachment_security_baseline._world import add_attachment, pg_attachment_world, sqlite_attachment_world


@pytest_asyncio.fixture
async def world(monkeypatch):
    async with sqlite_attachment_world(monkeypatch) as w:
        await w.db.run_sync(lambda s: AssetBlob.__table__.create(s.connection(), checkfirst=True))
        yield w


@pytest_asyncio.fixture
async def pg_world(monkeypatch):
    async with pg_attachment_world(monkeypatch) as w:
        def _create(session):
            conn = session.connection()
            fks = [fk for fk in AssetBlob.__table__.foreign_key_constraints if fk.referred_table.name == "users"]
            conn.execute(CreateTable(AssetBlob.__table__, include_foreign_key_constraints=fks))
            # 与生产库一致（attachment_versions_blob_id_fkey ON DELETE RESTRICT）：世界建版本表时资产块表还没建，
            # 这条外键被跳过；不补上，「资产块仍被另一条附件的版本引用」时删除不会被拒，测不到保留分支
            conn.exec_driver_sql(
                "ALTER TABLE attachment_versions ADD CONSTRAINT fk_attachment_versions_blob "
                "FOREIGN KEY (blob_id) REFERENCES asset_blobs(id) ON DELETE RESTRICT"
            )
            # 代表知识库文档 / AI 运行资源：以 RESTRICT 外键引用资产块
            conn.exec_driver_sql(
                "CREATE TABLE blob_holder (id uuid PRIMARY KEY, "
                "blob_id uuid NOT NULL REFERENCES asset_blobs(id) ON DELETE RESTRICT)"
            )

        await w.db.run_sync(_create)
        yield w


async def _blob(world, key: str, actor) -> AssetBlob:
    return await world._add(AssetBlob(
        id=uuid.uuid4(), storage_type="local", storage_key=key,
        content_hash=hashlib.sha256(key.encode("utf-8")).hexdigest(), byte_size=len(key),
        detected_media_type="application/pdf", actor_type="user", actor_user_id=actor.id,
    ))


async def _attachment_on_blob(world, key: str, blob: AssetBlob, actor, *, deleted: bool):
    att = await add_attachment(world, world.target, file_path=key, is_deleted=deleted, audit_year=2025)
    await world._add(AttachmentVersion(
        id=uuid.uuid4(), attachment_id=att.id, project_id=world.target.id, audit_year=2025, version_no=1,
        content_hash=blob.content_hash, storage_type="local", storage_key=key, blob_id=blob.id,
        availability="available", actor_type="user", actor_user_id=actor.id,
    ))
    return att


async def _blob_exists(world, blob_id) -> bool:
    count = (await world.db.execute(
        sa.select(sa.func.count()).select_from(AssetBlob).where(AssetBlob.id == blob_id)
    )).scalar_one()
    return count == 1


async def test_purge_deletes_unreferenced_blob(world):
    actor = await world.user()
    blob = await _blob(world, "storage/attachments/x/stocktake/a.txt", actor)
    att = await _attachment_on_blob(world, blob.storage_key, blob, actor, deleted=True)
    result = await purge.permanently_delete_attachment(world.db, att)
    assert await _blob_exists(world, blob.id) is False
    assert {ref.storage_key for ref in result.file_refs} == {"storage/attachments/x/stocktake/a.txt"}


async def test_blob_still_referenced_is_kept_with_its_bytes(world, monkeypatch):
    actor = await world.user()
    blob = await _blob(world, "storage/attachments/x/stocktake/b.txt", actor)
    att = await _attachment_on_blob(world, blob.storage_key, blob, actor, deleted=True)
    real_execute = world.db.execute

    async def fk_restrict(statement, params=None, *args, **kwargs):
        # SQLite 世界不开外键：按 PG 的 RESTRICT 行为模拟「资产块仍被知识库引用」
        if str(statement).startswith("DELETE FROM asset_blobs"):
            raise IntegrityError(str(statement), params, Exception("still referenced"))
        return await real_execute(statement, params, *args, **kwargs)

    monkeypatch.setattr(world.db, "execute", fk_restrict)
    result = await purge.permanently_delete_attachment(world.db, att)
    monkeypatch.setattr(world.db, "execute", real_execute)
    assert await _blob_exists(world, blob.id) is True
    assert result.file_refs == ()  # 字节随资产块保留，提交后的文件清理不碰它


@pytest.mark.pg_only
@pytest.mark.asyncio
async def test_pg_attachment_purge_keeps_blob_still_referenced(pg_world):
    actor = await pg_world.user()
    free = await _blob(pg_world, "project/free.pdf", actor)
    shared = await _blob(pg_world, "project/shared.pdf", actor)
    await pg_world.db.execute(
        sa.text("INSERT INTO blob_holder (id, blob_id) VALUES (:id, :blob)"),
        {"id": uuid.uuid4(), "blob": shared.id},
    )
    a_free = await _attachment_on_blob(pg_world, free.storage_key, free, actor, deleted=True)
    a_shared = await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=True)

    r_free = await purge.permanently_delete_attachment(pg_world.db, a_free)
    r_shared = await purge.permanently_delete_attachment(pg_world.db, a_shared)

    assert await _blob_exists(pg_world, free.id) is False
    assert await _blob_exists(pg_world, shared.id) is True
    assert {ref.storage_key for ref in r_free.file_refs} == {"project/free.pdf"}
    assert r_shared.file_refs == ()
    left = (await pg_world.db.execute(
        sa.text("SELECT count(*) FROM attachments WHERE id IN (:a, :b)"), {"a": a_free.id, "b": a_shared.id},
    )).scalar_one()
    assert left == 0  # 外键拒绝只回滚删资产块那一步，附件与版本照删


@pytest.mark.pg_only
@pytest.mark.asyncio
async def test_pg_project_purge_deletes_free_blobs_and_keeps_referenced(pg_world):
    pg_world.target.is_deleted = True
    pg_world.target.retention_until = utcnow() - timedelta(days=1)
    await pg_world.db.flush()
    actor = await pg_world.user()
    free = await _blob(pg_world, "project/free.pdf", actor)
    shared = await _blob(pg_world, "project/shared.pdf", actor)
    await pg_world.db.execute(
        sa.text("INSERT INTO blob_holder (id, blob_id) VALUES (:id, :blob)"),
        {"id": uuid.uuid4(), "blob": shared.id},
    )
    await _attachment_on_blob(pg_world, free.storage_key, free, actor, deleted=False)
    await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=False)

    result = await ProjectPurgeService(pg_world.db).purge(pg_world.target.id, actor_role="admin")

    assert result.table_counts["asset_blobs"] == 1
    assert result.table_counts["attachment_versions"] == 2
    assert await _blob_exists(pg_world, free.id) is False
    assert await _blob_exists(pg_world, shared.id) is True
    assert {ref.storage_key for ref in result.file_refs} == {"project/free.pdf"}


@pytest.mark.pg_only
@pytest.mark.asyncio
async def test_pg_batch_purge_two_attachments_sharing_one_blob(pg_world):
    """两条已软删附件的治理版本指向同一资产块（同一存储位置、同一内容去重成一块），批量永久删除：

    删第一条时资产块仍被第二条的版本引用（外键 RESTRICT）⇒ 保留、字节先不进清理清单，整批不中断；
    删第二条后资产块无人引用 ⇒ 删除，存储位置进清理清单（提交后清掉字节）。
    """
    actor = await pg_world.user()
    admin = (await pg_world.admin_non_member()).user
    shared = await _blob(pg_world, "project/shared-dup.pdf", actor)
    first = await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=True)
    second = await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=True)

    summary, file_refs = await purge.batch_purge_attachments(
        pg_world.db, admin, [first, second], [first.id, second.id],
    )

    assert (summary["success_count"], summary["fail_count"]) == (2, 0), summary
    assert await _blob_exists(pg_world, shared.id) is False
    assert {ref.storage_key for ref in file_refs} == {"project/shared-dup.pdf"}
    left = (await pg_world.db.execute(
        sa.text("SELECT count(*) FROM attachments WHERE id IN (:a, :b)"), {"a": first.id, "b": second.id},
    )).scalar_one()
    assert left == 0


@pytest.mark.pg_only
@pytest.mark.asyncio
async def test_pg_batch_purge_keeps_blob_shared_with_live_attachment(pg_world):
    """资产块同时被一条仍在用的附件的版本引用：只删已软删的那条，资产块与字节都保留，不会误删在用附件的文件。"""
    actor = await pg_world.user()
    admin = (await pg_world.admin_non_member()).user
    shared = await _blob(pg_world, "project/shared-live.pdf", actor)
    gone = await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=True)
    live = await _attachment_on_blob(pg_world, shared.storage_key, shared, actor, deleted=False)

    summary, file_refs = await purge.batch_purge_attachments(pg_world.db, admin, [gone], [gone.id])

    assert (summary["success_count"], summary["fail_count"]) == (1, 0), summary
    assert await _blob_exists(pg_world, shared.id) is True
    assert [ref.storage_key for ref in file_refs] == []  # 字节随资产块保留
    versions = (await pg_world.db.execute(
        sa.select(sa.func.count()).select_from(AttachmentVersion).where(AttachmentVersion.attachment_id == live.id)
    )).scalar_one()
    assert versions == 1
