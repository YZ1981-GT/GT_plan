"""v2 增量基线在一次性 PostgreSQL 库中的事务与并发验收。"""
from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import Enum as SAEnum, bindparam, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.sqltypes import NullType

from app.core.config import settings
from app.models.core import Project
from app.services.bulk_tab.incremental_baseline import (
    BASELINE_KEY,
    BaselineUpdate,
    persist_incremental_baseline,
)

pytestmark = [
    pytest.mark.pg_only,
    pytest.mark.skipif(
        os.environ.get("GT_BULK_BASELINE_DISPOSABLE_DB") != "YES",
        reason="pg_only: 仅在一次性 bulk baseline 数据库运行",
    ),
]


def _column_type(column) -> str:
    if isinstance(column.type, NullType):
        return "UUID"
    if isinstance(column.type, SAEnum):
        return f"VARCHAR({column.type.length or 255})"
    return column.type.compile(dialect=postgresql.dialect())


def _projects_ddl() -> str:
    columns = []
    for column in Project.__table__.columns:
        suffix = " PRIMARY KEY" if column.name == "id" else ""
        columns.append(f'"{column.name}" {_column_type(column)}{suffix}')
    return "CREATE TABLE projects (" + ", ".join(columns) + ")"


@pytest.mark.asyncio
async def test_pg_commit_rollback_and_concurrent_stale_identity_merge():
    url = str(settings.DATABASE_URL)
    database_name = make_url(url).database or ""
    assert database_name.startswith("gt_bulk_baseline_"), (
        "该测试只允许在 gt_bulk_baseline_* 一次性数据库运行"
    )
    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"ssl": False},
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    project_id = uuid.uuid4()
    initial_state = {
        "other": {"keep": True},
        BASELINE_KEY: {
            "version": 2,
            "mode": "data",
            "exported_at": "old",
            "file_hashes": {"old": "hash-old"},
        },
    }

    try:
        async with engine.begin() as connection:
            await connection.exec_driver_sql(_projects_ddl())
            insert_project = text(
                "INSERT INTO projects (id, name, client_name, wizard_state) "
                "VALUES (:project_id, :name, :client_name, :wizard_state)"
            ).bindparams(
                bindparam("project_id", type_=postgresql.UUID(as_uuid=True)),
                bindparam("wizard_state", type_=postgresql.JSONB),
            )
            await connection.execute(
                insert_project,
                {
                    "project_id": project_id,
                    "name": "测试项目",
                    "client_name": "测试客户",
                    "wizard_state": initial_state,
                },
            )

        async with sessions() as session:
            await persist_incremental_baseline(
                session,
                project_id,
                BaselineUpdate("success", {"success": "hash-success"}),
            )
            await session.commit()
        async with sessions() as session:
            project = await session.get(Project, project_id)
            assert project.wizard_state[BASELINE_KEY]["file_hashes"]["success"] == "hash-success"

        async with sessions() as session:
            await persist_incremental_baseline(
                session,
                project_id,
                BaselineUpdate("rolled-back", {"rollback": "must-not-survive"}),
            )
            await session.rollback()
        async with sessions() as session:
            project = await session.get(Project, project_id)
            hashes = project.wizard_state[BASELINE_KEY]["file_hashes"]
            assert "rollback" not in hashes

        first_locked = asyncio.Event()
        release_first = asyncio.Event()

        async def _first_writer():
            async with sessions() as session:
                await session.get(Project, project_id)
                await persist_incremental_baseline(
                    session,
                    project_id,
                    BaselineUpdate("first", {"first": "hash-first"}),
                )
                first_locked.set()
                await release_first.wait()
                await session.commit()

        async def _stale_second_writer():
            await first_locked.wait()
            async with sessions() as session:
                stale = await session.get(Project, project_id)
                assert "first" not in stale.wizard_state[BASELINE_KEY]["file_hashes"]
                await persist_incremental_baseline(
                    session,
                    project_id,
                    BaselineUpdate("second", {"second": "hash-second"}),
                )
                await session.commit()

        first_task = asyncio.create_task(_first_writer())
        second_task = asyncio.create_task(_stale_second_writer())
        await first_locked.wait()
        await asyncio.sleep(0.05)
        release_first.set()
        await asyncio.gather(first_task, second_task)

        async with sessions() as session:
            project = await session.get(Project, project_id)
            assert project.wizard_state["other"] == {"keep": True}
            assert project.wizard_state[BASELINE_KEY]["file_hashes"] == {
                "old": "hash-old",
                "success": "hash-success",
                "first": "hash-first",
                "second": "hash-second",
            }
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS projects"))
        await engine.dispose()
