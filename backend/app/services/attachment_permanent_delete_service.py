"""附件永久删除服务层。

永久删除附件不能直接删除 ``attachments`` 根行：治理版本通过
``fk_av_parent_scope`` 反向引用附件，且当前版本还有循环 FK。这里把附件聚合
根、别名和版本的删除顺序集中在服务层，并用 SAVEPOINT 把外部治理引用失败
隔离成可诊断的业务阻断，避免回收站端点把 PostgreSQL 约束错误冒泡成 500。
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment_models import Attachment
from app.models.evidence_governance_models import AttachmentVersion
from app.services.attachment_storage_resolver import StoredAttachmentRef


@dataclass(frozen=True)
class PurgedAttachment:
    """数据库删除成功后交给提交后文件清理的引用。"""

    attachment_id: UUID
    file_refs: tuple[StoredAttachmentRef, ...]


class AttachmentPurgeBlocked(RuntimeError):
    """附件仍有治理层外部引用，不能物理删除。"""

    default_message = "附件仍被治理记录引用，无法永久删除；请先解除关联或清理相关作业"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


async def _table_exists(db: AsyncSession, table_name: str) -> bool:
    """在当前会话连接上检查可选治理表，兼容最小 SQLite 测试 schema。"""

    connection = await db.connection()
    return await connection.run_sync(
        lambda sync_connection: sa.inspect(sync_connection).has_table(table_name)
    )


async def delete_unreferenced_blobs(
    db: AsyncSession, blob_ids: Iterable[UUID | None],
) -> tuple[int, set[tuple[str, str]]]:
    """删掉已无人引用的资产块；返回（删除条数，仍被引用而保留的资产块位置 ``(storage_type, storage_key)``）。

    改造前删版本不删资产块 ⇒ 每次永久删除都留一条孤儿 asset_blobs 行（spec attachment-evidence-policy-closure
    实走发现）；同一文件夹再传同名、内容不同的文件时，资产块登记撞上旧行被拒，新附件在 M1 下静默缺治理版本。
    资产块还可能被知识库文档、知识晋升、AI 运行资源引用（外键 RESTRICT）：逐条在保存点里删，外键拒绝就保留，
    调用方据返回的位置保留字节。调用方：附件永久删除、项目永久删除；必须在删掉引用它的版本之后调用。
    """
    from app.models.asset_blob_models import AssetBlob

    ids = sorted({blob_id for blob_id in blob_ids if blob_id is not None}, key=str)
    if not ids or not await _table_exists(db, "asset_blobs"):
        return 0, set()
    deleted = 0
    kept: set[tuple[str, str]] = set()
    for blob_id in ids:
        try:
            async with db.begin_nested():
                # ORM 条件按列类型绑定 UUID（裸 SQL 传 str 在 SQLite 上恒不命中）
                result = await db.execute(sa.delete(AssetBlob).where(AssetBlob.id == blob_id))
            deleted += int(result.rowcount or 0)
        except IntegrityError:
            row = (await db.execute(
                sa.select(AssetBlob.storage_type, AssetBlob.storage_key).where(AssetBlob.id == blob_id)
            )).first()
            if row is not None:
                kept.add((row.storage_type, row.storage_key))
    return deleted, kept


def drop_kept_blob_files(
    file_refs: Iterable[StoredAttachmentRef], kept: set[tuple[str, str]],
) -> list[StoredAttachmentRef]:
    """保留的资产块的字节不能删：从提交后的文件清理清单里去掉同一位置的引用。"""
    return [ref for ref in file_refs if (ref.storage_type, ref.storage_key) not in kept]


async def version_blob_ids(db: AsyncSession, project_id: UUID) -> list[UUID]:
    """项目治理版本所指的资产块。项目永久删除要在删版本之前取：资产块没有项目列，不在外键推导的删除范围里。"""
    if not await _table_exists(db, "asset_blobs"):
        return []
    return list((await db.execute(
        sa.select(AttachmentVersion.blob_id).where(
            AttachmentVersion.project_id == project_id, AttachmentVersion.blob_id.is_not(None),
        )
    )).scalars().all())


async def release_purged_blobs(db: AsyncSession, blob_ids: Iterable[UUID | None], result: Any) -> Any:
    """项目永久删除之后清掉无人引用的资产块：删除条数记进 ``table_counts``，保留的资产块的字节从 ``file_refs`` 去掉。

    ``result`` 是 ``project_purge_service.ProjectPurgeResult``（不在这里导入，免得两个模块互相导入）。
    """
    deleted, kept = await delete_unreferenced_blobs(db, blob_ids)
    counts = dict(result.table_counts)
    if deleted:
        counts["asset_blobs"] = deleted
    return replace(
        result,
        table_counts=dict(sorted(counts.items())),
        file_refs=tuple(drop_kept_blob_files(result.file_refs, kept)),
    )


async def _delete_legacy_aliases(db: AsyncSession, attachment_id: UUID) -> None:
    """删除随聚合根失效的旧 ID 别名，不删除任何外部业务证据。"""

    if not await _table_exists(db, "legacy_attachment_alias"):
        return
    await db.execute(
        sa.text(
            "DELETE FROM legacy_attachment_alias "
            "WHERE attachment_id = :attachment_id OR old_attachment_id = :attachment_id"
        ),
        {"attachment_id": str(attachment_id)},
    )


async def permanently_delete_attachment(
    db: AsyncSession, attachment: Attachment,
) -> PurgedAttachment:
    """按附件聚合顺序永久删除一条已通过业务守卫的附件。

    调用方必须先执行 ``attachment_destructive_guard.assert_destructible``。
    本函数不提交事务；调用方在所有业务行成功后统一提交。知识晋升、AI run
    资源、OCR 结果、EvidenceRef 等外部治理记录仍保留时，版本删除会触发
    ``IntegrityError``，由这里转成可重试的业务阻断，并回滚本次 SAVEPOINT。
    """

    file_ref = StoredAttachmentRef(
        attachment.project_id,
        attachment.storage_type,
        attachment.file_path,
    )
    file_refs: list[StoredAttachmentRef] = [file_ref]
    attachment_id = attachment.id
    try:
        async with db.begin_nested():
            # 与恢复路径共用根行锁，并重新读取软删状态。路由查询和真正删除
            # 之间若发生恢复，必须在这里 fail closed，不能物理删除已恢复附件。
            locked = (
                await db.execute(
                    sa.select(Attachment)
                    .where(Attachment.id == attachment_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if locked is None:
                raise AttachmentPurgeBlocked("附件已不存在，请刷新回收站")
            if not locked.is_deleted:
                raise AttachmentPurgeBlocked("附件已恢复，请刷新回收站")
            attachment = locked

            # 先取版本文件引用，再断开循环 FK。版本字节可能与根行使用不同
            # storage_key，提交后清理必须覆盖两者。
            versions = list(
                (
                    await db.execute(
                        sa.select(AttachmentVersion)
                        .where(AttachmentVersion.attachment_id == attachment_id)
                        .order_by(AttachmentVersion.version_no.desc())
                    )
                )
                .scalars()
                .all()
            )
            file_refs.extend(
                StoredAttachmentRef(
                    attachment.project_id,
                    version.storage_type,
                    version.storage_key,
                )
                for version in versions
            )

            # 先断开循环 FK，再删版本。版本按倒序删除，避免
            # previous_version_id 指向较旧版本时撞自引用约束。
            attachment.current_version_id = None
            await db.flush()

            await _delete_legacy_aliases(db, attachment_id)

            blob_ids = [version.blob_id for version in versions]
            for version in versions:
                await db.delete(version)
            if versions:
                await db.flush()

            await db.delete(attachment)
            await db.flush()
            _, kept = await delete_unreferenced_blobs(db, blob_ids)
            # 资产块仍被别处引用 ⇒ 字节也要留着（提交后的文件清理只看附件行与版本行）
            file_refs = drop_kept_blob_files(file_refs, kept)
    except IntegrityError as exc:
        raise AttachmentPurgeBlocked() from exc

    return PurgedAttachment(attachment_id=attachment_id, file_refs=tuple(file_refs))


async def batch_purge_attachments(
    db: AsyncSession, user, rows, ids: list[UUID],
) -> tuple[dict[str, object], list[StoredAttachmentRef]]:
    """批量附件删除的服务层编排；不提交，返回待清理文件引用。"""

    from app.services.attachment_destructive_guard import (
        SKIP_REASONS,
        partition_purgeable,
        skipped_summary,
    )

    purgeable, skipped = await partition_purgeable(db, user, rows)
    succeeded: list[str] = []
    failed: list[dict[str, str]] = []
    file_refs: list[StoredAttachmentRef] = []
    for reason, skipped_rows in skipped.items():
        failed.extend(
            {"id": str(row.id), "error": SKIP_REASONS[reason]}
            for row in skipped_rows
        )
    for row in purgeable:
        try:
            purged = await permanently_delete_attachment(db, row)
        except AttachmentPurgeBlocked as exc:
            skipped.setdefault("referenced", []).append(row)
            failed.append({"id": str(row.id), "error": str(exc)})
        else:
            succeeded.append(str(row.id))
            file_refs.extend(purged.file_refs)
    found_row_ids = {row.id for row in rows}
    failed.extend(
        {"id": str(row_id), "error": "记录不存在"}
        for row_id in ids
        if row_id not in found_row_ids
    )
    return {
        "succeeded": succeeded,
        "failed": failed,
        "success_count": len(succeeded),
        "fail_count": len(failed),
        "total": len(ids),
        "skipped": skipped_summary(skipped),
    }, file_refs


async def purge_deleted_attachments(
    db: AsyncSession, user,
) -> tuple[int, dict[str, int], list[StoredAttachmentRef]]:
    """清空附件的服务层编排；不提交，调用方负责 commit 和文件清理。"""

    from app.services.attachment_destructive_guard import partition_purgeable, skipped_summary

    rows = (
        await db.execute(
            sa.select(Attachment).where(Attachment.is_deleted.is_(True))
        )
    ).scalars().all()
    purgeable, skipped = await partition_purgeable(db, user, rows)
    file_refs: list[StoredAttachmentRef] = []
    deleted_count = 0
    for row in purgeable:
        try:
            purged = await permanently_delete_attachment(db, row)
        except AttachmentPurgeBlocked:
            skipped.setdefault("referenced", []).append(row)
        else:
            deleted_count += 1
            file_refs.extend(purged.file_refs)
    return deleted_count, skipped_summary(skipped), file_refs
