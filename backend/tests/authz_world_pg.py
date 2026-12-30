"""权限世界的真 PG 版（从 ``tests/authz_world.py`` 拆出，行数门）；调用方照旧 ``from tests.authz_world import pg_engine, pg_world``。

宿主的 ``AuthzWorld`` / ``create_world_schema`` 在函数里取：宿主末尾转出本模块，顶层互相导入会成环。
"""
from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

if TYPE_CHECKING:
    from tests.authz_world import AuthzWorld


def pg_engine() -> AsyncEngine:
    """连真 PG 的引擎：连接串只取进程环境变量 ``DATABASE_URL``（不读 .env、不回显）；SSL 参数与 ``app.core.database`` 同口径。"""
    from app.core.config import settings

    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        raise RuntimeError("PG 版权限世界只取进程环境变量 DATABASE_URL，且须指向 PostgreSQL（仅供 pg_only 用例）")
    connect_args = {"ssl": False} if settings.DB_DISABLE_SSL else {}
    return create_async_engine(url, poolclass=NullPool, connect_args=connect_args)


@asynccontextmanager
async def pg_world(
    monkeypatch: pytest.MonkeyPatch, *, extra_tables: Iterable[Table] = (),
) -> AsyncIterator[AuthzWorld]:
    """真 PG 版权限世界：同一事务内建临时 schema，``search_path`` 只含它，结束整体回滚（``extra_tables`` 同 SQLite 版）。"""
    from tests.authz_world import AuthzWorld, create_world_schema

    engine = pg_engine()
    schema = f"authz_world_{uuid.uuid4().hex[:12]}"
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                await conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                # 只含临时 schema：不带 schema 的表名、类型名不可能解析到 public 的正式对象
                await conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
                await conn.run_sync(create_world_schema, tuple(extra_tables))
                async with AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint",
                ) as session:
                    world = await AuthzWorld.create(session, monkeypatch, schema=schema)
                    try:
                        yield world
                    finally:
                        await world.redis.aclose()
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()
