"""Production-shaped PostgreSQL world for checklist response writer tests.

The world refuses every database except a unique ``gt_checklist_writer_<hex>``
database.  Each use adds a random schema and drops it in ``finally``.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import re
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, AsyncEngine, async_sessionmaker

from tests.pg_temp_schema import temporary_schema

_TEMP_DATABASE = re.compile(r"gt_checklist_writer_[0-9a-f]{8,32}\Z")

_DDL = (
    "CREATE TABLE users (id UUID PRIMARY KEY)",
    """
    CREATE TABLE projects (
        id UUID PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        client_name VARCHAR(255) NOT NULL,
        audit_year INTEGER,
        is_deleted BOOLEAN NOT NULL DEFAULT false
    )
    """,
    """
    CREATE TABLE working_paper (
        id UUID PRIMARY KEY,
        project_id UUID NOT NULL REFERENCES projects(id),
        is_deleted BOOLEAN NOT NULL DEFAULT false
    )
    """,
    """
    CREATE TABLE checklist_responses (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        project_id UUID NOT NULL REFERENCES projects(id),
        wp_id UUID NOT NULL REFERENCES working_paper(id),
        item_id VARCHAR(64) NOT NULL,
        conclusion TEXT,
        remark TEXT,
        wp_ref VARCHAR(100),
        updated_by UUID REFERENCES users(id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        content_version INTEGER NOT NULL DEFAULT 1,
        UNIQUE (wp_id, item_id)
    )
    """,
    "CREATE INDEX idx_checklist_resp_project ON checklist_responses(project_id)",
    "CREATE INDEX idx_checklist_resp_wp ON checklist_responses(wp_id)",
)


@dataclass(frozen=True)
class ChecklistResponsePgWorld:
    """Seeded IDs plus real async sessions scoped to one temporary schema."""

    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    session: AsyncSession
    schema: str
    actor_id: UUID
    project_a: UUID
    project_b: UUID
    wp_a: UUID
    wp_a2: UUID
    wp_b: UUID
    deleted_wp: UUID
    missing_wp: UUID

    async def response(
        self,
        wp_id: UUID | str,
        item_id: str,
        *,
        session: AsyncSession | None = None,
    ) -> dict[str, Any] | None:
        query = sa.text(
            "SELECT id, project_id, wp_id, item_id, conclusion, remark, wp_ref, "
            "updated_by, created_at, updated_at, content_version "
            "FROM checklist_responses WHERE wp_id = :wp_id AND item_id = :item_id"
        )
        params = {"wp_id": str(wp_id), "item_id": item_id}
        if session is not None:
            row = (await session.execute(query, params)).mappings().one_or_none()
            return dict(row) if row is not None else None
        async with self.session_factory() as observer:
            row = (await observer.execute(query, params)).mappings().one_or_none()
            return dict(row) if row is not None else None

    async def count(self, *, session: AsyncSession | None = None) -> int:
        query = sa.text("SELECT count(*) FROM checklist_responses")
        if session is not None:
            return int((await session.scalar(query)) or 0)
        async with self.session_factory() as observer:
            return int((await observer.scalar(query)) or 0)

    async def item_rows(self, item_id: str) -> list[dict[str, Any]]:
        async with self.session_factory() as observer:
            rows = (
                await observer.execute(
                    sa.text(
                        "SELECT project_id, wp_id, item_id, remark, conclusion, "
                        "content_version FROM checklist_responses "
                        "WHERE item_id = :item_id ORDER BY project_id, wp_id"
                    ),
                    {"item_id": item_id},
                )
            ).mappings().all()
            return [dict(row) for row in rows]


def _require_isolated_database() -> None:
    from app.core.config import settings

    database = make_url(str(settings.DATABASE_URL)).database or ""
    if not _TEMP_DATABASE.fullmatch(database):
        pytest.fail(
            "checklist response PG tests refuse this database; expected "
            "gt_checklist_writer_<random>, got " + repr(database),
            pytrace=False,
        )


async def _create_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for statement in _DDL:
            await connection.exec_driver_sql(statement)


async def _seed(engine: AsyncEngine) -> dict[str, UUID]:
    ids = {
        "actor_id": uuid4(),
        "project_a": uuid4(),
        "project_b": uuid4(),
        "wp_a": uuid4(),
        "wp_a2": uuid4(),
        "wp_b": uuid4(),
        "deleted_wp": uuid4(),
        "missing_wp": uuid4(),
    }
    async with engine.begin() as connection:
        await connection.execute(
            sa.text("INSERT INTO users (id) VALUES (:id)"),
            {"id": ids["actor_id"]},
        )
        await connection.execute(
            sa.text(
                "INSERT INTO projects (id, name, client_name, audit_year) VALUES "
                "(:a, '项目A', '客户A', 2025), (:b, '项目B', '客户B', 2025)"
            ),
            {"a": ids["project_a"], "b": ids["project_b"]},
        )
        await connection.execute(
            sa.text(
                "INSERT INTO working_paper (id, project_id, is_deleted) VALUES "
                "(:wa, :pa, false), (:wa2, :pa, false), (:wb, :pb, false), "
                "(:deleted, :pa, true)"
            ),
            {
                "wa": ids["wp_a"],
                "wa2": ids["wp_a2"],
                "wb": ids["wp_b"],
                "deleted": ids["deleted_wp"],
                "pa": ids["project_a"],
                "pb": ids["project_b"],
            },
        )
    return ids


@asynccontextmanager
async def checklist_response_pg_world() -> AsyncIterator[ChecklistResponsePgWorld]:
    """Yield a production-shaped world inside an explicitly throwaway database."""
    _require_isolated_database()
    async with temporary_schema("checklist_writer") as (engine, schema):
        await _create_schema(engine)
        ids = await _seed(engine)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            yield ChecklistResponsePgWorld(
                engine=engine,
                session_factory=factory,
                session=session,
                schema=schema,
                **ids,
            )
