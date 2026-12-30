"""交付件版本完整性 PG 守卫。

前两例在一次性 PG 库里自造数据（``CREATE DATABASE`` → 先建枚举再全量 ORM 建表 → 跑 →
``DROP DATABASE … WITH (FORCE)``），不读共享库的可变真实数据；第三例只读共享库的索引与重复计数。
"""
from __future__ import annotations

import hashlib
import os
import uuid
from contextlib import asynccontextmanager

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.phase13_models import WordExportTaskVersion
from app.routers.deliverable import _verified_version_path
from app.services.deliverable_service import DeliverableService
from tests._pg_url import require_pg_enabled

pytestmark = pytest.mark.pg_only


@asynccontextmanager
async def _pg_session():
    """每个 pytest 事件循环自建 NullPool 引擎，避免全局 asyncpg 连接跨 loop 复用。"""
    engine = create_async_engine(str(settings.DATABASE_URL), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as db:
            yield db
    finally:
        await engine.dispose()


@asynccontextmanager
async def _throwaway():
    """同一 PG 服务器上的一次性库（先例 consol_operation/test_consol_five_pg_e2e.py::_throwaway）。

    PG 上不能只建部分表：projects 有外键指向 accounting_standards 等表，必须全量建表。
    """
    import importlib
    import pkgutil

    import app.models as models_pkg
    from app.models.base import Base

    for info in pkgutil.walk_packages(models_pkg.__path__, "app.models."):
        try:
            importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 —— 个别模型模块导入失败不影响本用例所需表
            pass
    head = str(settings.DATABASE_URL).rsplit("/", 1)[0]
    tmp = f"gt_dvfi_{uuid.uuid4().hex[:10]}"
    admin = create_async_engine(head + "/postgres", poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as c:
            await c.exec_driver_sql(f'CREATE DATABASE "{tmp}"')
    except Exception as exc:  # noqa: BLE001
        await admin.dispose()
        if require_pg_enabled(os.getenv("GT_REQUIRE_PG")):
            raise
        pytest.skip(f"PG 不可用：{exc}")
    eng = create_async_engine(head + "/" + tmp, poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            try:
                await conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
            except Exception:  # noqa: BLE001
                pass
        async with eng.begin() as conn:
            enums = {
                col.type.name: col.type
                for table in Base.metadata.sorted_tables for col in table.columns
                if isinstance(col.type, sa.Enum) and col.type.name
            }
            for enum in enums.values():
                await conn.run_sync(lambda sc, e=enum: e.create(sc, checkfirst=True))
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.exec_driver_sql(f'DROP DATABASE IF EXISTS "{tmp}" WITH (FORCE)')
        await admin.dispose()


async def _seed_task(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """造 User → Project → WordExportTask 各一行（flush，不提交），返回 (user_id, project_id, task_id)。"""
    from app.models.base import ProjectStatus, ProjectType, UserRole
    from app.models.core import Project, User
    from app.models.phase13_models import WordExportTask

    uid, pid, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db.add(User(id=uid, username=f"dvfi_{uid.hex[:8]}", email=f"dvfi_{uid.hex[:8]}@test.com",
                hashed_password="x", role=UserRole.admin))
    await db.flush()
    db.add(Project(id=pid, name="【测试】版本完整性", client_name="【测试】客户",
                   project_type=ProjectType.annual, status=ProjectStatus.execution, created_by=uid))
    await db.flush()
    db.add(WordExportTask(id=tid, project_id=pid, doc_type="audit_report", status="draft", created_by=uid))
    await db.flush()
    return uid, pid, tid


@pytest.mark.asyncio
async def test_historical_shared_paths_fail_closed_instead_of_serving_wrong_bytes(tmp_path, monkeypatch):
    """历史固定文件名缺陷：3 个版本共用一个物理文件，只有最后写入的 v3 内容还在 ⇒ v1/v2 409、v3 可下载。"""
    monkeypatch.setattr("app.services.deliverable_service.STORAGE_ROOT", tmp_path)
    async with _throwaway() as factory:
        async with factory() as db:
            uid, pid, tid = await _seed_task(db)
            shared = tmp_path / "deliverables" / str(pid) / str(tid) / "audit_report.docx"
            shared.parent.mkdir(parents=True, exist_ok=True)
            for no in (1, 2, 3):
                content = f"v{no}-content".encode()
                shared.write_bytes(content)  # 每次生成覆盖上一版本的字节，库里仍记各版本自己的指纹
                db.add(WordExportTaskVersion(
                    id=uuid.uuid4(), word_export_task_id=tid, version_no=no, file_path=str(shared),
                    file_size=len(content), file_hash=hashlib.sha256(content).hexdigest(),
                    created_by=uid, created_via="generate",
                ))
            await db.commit()

        async with factory() as db:
            duplicated_paths = sa.select(WordExportTaskVersion.file_path).where(
                WordExportTaskVersion.file_path.is_not(None)
            ).group_by(
                WordExportTaskVersion.word_export_task_id, WordExportTaskVersion.file_path
            ).having(sa.func.count() > 1)
            versions = list((await db.execute(
                sa.select(WordExportTaskVersion)
                .where(WordExportTaskVersion.file_path.in_(duplicated_paths))
                .order_by(WordExportTaskVersion.word_export_task_id, WordExportTaskVersion.version_no)
            )).scalars())
            ok = conflict = 0
            for version in versions:
                try:
                    _verified_version_path(version)
                    ok += 1
                except HTTPException as exc:
                    assert exc.status_code == 409 and "后续生成覆盖" in str(exc.detail)
                    conflict += 1
            assert (len(versions), conflict, ok) == (3, 2, 1)
            assert _verified_version_path(versions[-1]) == shared  # 可下载的正是最后写入的 v3


@pytest.mark.asyncio
async def test_task_row_for_update_serializes_version_allocation():
    """A 持有 task 行锁时，B 的同一锁在 100ms 内超时；证明锁不是注释 / 普通 SELECT。"""
    async with _throwaway() as factory:
        async with factory() as db:
            _, _, task_id = await _seed_task(db)
            await db.commit()  # 两个会话都要能看到这一行

        async with factory() as db_a, factory() as db_b:
            try:
                locked = await DeliverableService(db_a)._lock_task(task_id)
                assert locked is not None
                await db_b.execute(sa.text("SET LOCAL lock_timeout = '100ms'"))
                with pytest.raises(DBAPIError, match="lock timeout|canceling statement"):
                    await DeliverableService(db_b)._lock_task(task_id)
            finally:
                await db_a.rollback()
                await db_b.rollback()


@pytest.mark.asyncio
async def test_live_unique_index_exists_and_no_duplicate_version_numbers():
    async with _pg_session() as db:
        try:
            index = (await db.execute(sa.text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname='public' "
                "AND indexname='uq_word_export_versions_task_no'"
            ))).scalar_one_or_none()
            assert index and "UNIQUE INDEX" in index
            duplicate = (await db.execute(sa.text(
                "SELECT count(*) FROM (SELECT 1 FROM word_export_task_versions "
                "GROUP BY word_export_task_id, version_no HAVING count(*) > 1) d"
            ))).scalar_one()
            assert duplicate == 0
        finally:
            await db.rollback()
