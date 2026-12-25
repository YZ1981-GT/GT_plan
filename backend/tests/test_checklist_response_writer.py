"""共享 Checklist 响应 writer 与 D1 兼容包装的 SQLite 契约测试。"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.services.checklist_response_writer import (
    ChecklistResponseProjectMismatch,
    ChecklistResponseWorkpaperNotFound,
    ChecklistResponseWriter,
)

_METADATA = sa.MetaData()
_PROJECTS = sa.Table(
    "projects",
    _METADATA,
    sa.Column("id", sa.String(36), primary_key=True),
)
_WORKPAPERS = sa.Table(
    "working_paper",
    _METADATA,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("project_id", sa.String(36), nullable=False),
    sa.Column("is_deleted", sa.Boolean, nullable=False, server_default=sa.false()),
)
_RESPONSES = sa.Table(
    "checklist_responses",
    _METADATA,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("project_id", sa.String(36), nullable=False),
    sa.Column("wp_id", sa.String(36), nullable=False),
    sa.Column("item_id", sa.String(64), nullable=False),
    sa.Column("conclusion", sa.Text),
    sa.Column("remark", sa.Text),
    sa.Column("wp_ref", sa.String(100)),
    sa.Column("updated_by", sa.String(36)),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("content_version", sa.Integer, nullable=False, server_default="1"),
    sa.UniqueConstraint("wp_id", "item_id"),
)


@dataclass(frozen=True)
class WriterWorld:
    engine: AsyncEngine
    factory: async_sessionmaker[AsyncSession]
    project_id: str
    other_project_id: str
    wp_id: str
    deleted_wp_id: str

    async def response(self, item_id: str) -> dict[str, Any] | None:
        async with self.factory() as db:
            row = (
                await db.execute(
                    sa.select(_RESPONSES).where(
                        _RESPONSES.c.wp_id == self.wp_id,
                        _RESPONSES.c.item_id == item_id,
                    )
                )
            ).mappings().one_or_none()
        return None if row is None else dict(row)


@pytest_asyncio.fixture
async def writer_world() -> AsyncIterator[WriterWorld]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    project_id, other_project_id = str(uuid.uuid4()), str(uuid.uuid4())
    wp_id, deleted_wp_id = str(uuid.uuid4()), str(uuid.uuid4())
    async with engine.begin() as conn:
        await conn.run_sync(_METADATA.create_all)
        await conn.execute(
            _PROJECTS.insert(),
            [{"id": project_id}, {"id": other_project_id}],
        )
        await conn.execute(
            _WORKPAPERS.insert(),
            [
                {"id": wp_id, "project_id": project_id, "is_deleted": False},
                {"id": deleted_wp_id, "project_id": project_id, "is_deleted": True},
            ],
        )
    try:
        yield WriterWorld(
            engine=engine,
            factory=factory,
            project_id=project_id,
            other_project_id=other_project_id,
            wp_id=wp_id,
            deleted_wp_id=deleted_wp_id,
        )
    finally:
        await engine.dispose()


def _ownership_selects(statements: list[str]) -> list[str]:
    return [
        sql
        for sql in statements
        if "select project_id from working_paper" in " ".join(sql.lower().split())
    ]


async def test_scope_upsert_preserves_omitted_fields_and_queries_ownership_once(
    writer_world: WriterWorld,
) -> None:
    statements: list[str] = []

    def capture_sql(
        _conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        *_rest: Any,
    ) -> None:
        statements.append(statement)

    actor = str(uuid.uuid4())
    sa.event.listen(writer_world.engine.sync_engine, "before_cursor_execute", capture_sql)
    try:
        async with writer_world.factory() as db:
            scope = await ChecklistResponseWriter.for_workpaper(
                db,
                writer_world.wp_id,
                expected_project_id=writer_world.project_id,
                updated_by=actor,
            )
            await scope.upsert(
                "item-1",
                remark="初始备注",
                conclusion="Y",
                wp_ref="D1-1",
            )
            await db.commit()
            first = dict(
                (
                    await db.execute(
                        sa.select(_RESPONSES).where(_RESPONSES.c.item_id == "item-1")
                    )
                ).mappings().one()
            )
            await db.execute(
                _RESPONSES.update()
                .where(_RESPONSES.c.item_id == "item-1")
                .values(project_id=writer_world.other_project_id)
            )
            await db.commit()
            await asyncio.sleep(0.002)
            await scope.upsert("item-1", remark=None, updated_by=None)
            await scope.upsert("x" * 64, remark="边界长度")
            await db.commit()
            second = dict(
                (
                    await db.execute(
                        sa.select(_RESPONSES).where(_RESPONSES.c.item_id == "item-1")
                    )
                ).mappings().one()
            )
            limit_row = (
                await db.execute(
                    sa.select(_RESPONSES).where(_RESPONSES.c.item_id == "x" * 64)
                )
            ).mappings().one()
    finally:
        sa.event.remove(writer_world.engine.sync_engine, "before_cursor_execute", capture_sql)

    assert first["project_id"] == writer_world.project_id
    assert first["content_version"] == 1
    assert (first["remark"], first["conclusion"], first["wp_ref"], first["updated_by"]) == (
        "初始备注",
        "Y",
        "D1-1",
        actor,
    )
    assert second["project_id"] == writer_world.project_id
    assert second["remark"] is None
    assert (second["conclusion"], second["wp_ref"], second["updated_by"]) == (
        "Y",
        "D1-1",
        None,
    )
    assert second["content_version"] == 2
    assert second["created_at"] == first["created_at"]
    assert second["updated_at"] > first["updated_at"]
    assert limit_row["content_version"] == 1
    assert len(_ownership_selects(statements)) == 1


async def test_scope_rejects_inactive_mismatch_and_invalid_payloads(
    writer_world: WriterWorld,
) -> None:
    missing_wp = str(uuid.uuid4())
    async with writer_world.factory() as db:
        with pytest.raises(ChecklistResponseWorkpaperNotFound):
            await ChecklistResponseWriter.for_workpaper(db, missing_wp)
        with pytest.raises(ChecklistResponseWorkpaperNotFound):
            await ChecklistResponseWriter.for_workpaper(db, writer_world.deleted_wp_id)
        with pytest.raises(ChecklistResponseProjectMismatch) as mismatch:
            await ChecklistResponseWriter.for_workpaper(
                db,
                writer_world.wp_id,
                expected_project_id=writer_world.other_project_id,
            )
        assert mismatch.value.expected_project_id == writer_world.other_project_id
        assert mismatch.value.actual_project_id == writer_world.project_id

        scope = await ChecklistResponseWriter.for_workpaper(db, writer_world.wp_id)
        with pytest.raises(ValueError, match="长度不能超过 64"):
            await scope.upsert("x" * 65, remark="too long")
        with pytest.raises(ValueError, match="不能为空"):
            await scope.upsert("   ", remark="blank")
        with pytest.raises(ValueError, match="至少要写"):
            await scope.upsert("no-fields")
        with pytest.raises(TypeError):
            await scope.upsert("unknown-field", value="不允许")  # type: ignore[call-arg]
        await db.rollback()


async def test_d1_wrapper_keeps_404_and_never_commits(
    writer_world: WriterWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies._d1_import_export._d1_cells import (
        upsert_d1_response,
        wp_project_id,
    )

    async with writer_world.factory() as db:
        commit_spy = AsyncMock(side_effect=AssertionError("D1 helper 不得 commit"))
        monkeypatch.setattr(db, "commit", commit_spy)

        assert await wp_project_id(db, writer_world.wp_id) == writer_world.project_id
        await upsert_d1_response(
            db,
            writer_world.wp_id,
            "D1-wrapper",
            remark="待回滚",
            conclusion="Y",
        )
        await upsert_d1_response(
            db,
            writer_world.wp_id,
            "D1-wrapper",
            remark=None,
            project_id=writer_world.project_id,
        )
        row = (
            await db.execute(
                sa.select(_RESPONSES).where(_RESPONSES.c.item_id == "D1-wrapper")
            )
        ).mappings().one()
        assert (row["remark"], row["conclusion"], row["content_version"]) == (None, "Y", 2)
        commit_spy.assert_not_awaited()
        await db.rollback()

    assert await writer_world.response("D1-wrapper") is None
    async with writer_world.factory() as db:
        for bad_wp in (writer_world.deleted_wp_id, str(uuid.uuid4())):
            with pytest.raises(HTTPException) as not_found:
                await wp_project_id(db, bad_wp)
            assert not_found.value.status_code == 404
            assert not_found.value.detail == "底稿不存在"

        with pytest.raises(ChecklistResponseProjectMismatch):
            await upsert_d1_response(
                db,
                writer_world.wp_id,
                "D1-mismatch",
                remark="不得写入",
                project_id=writer_world.other_project_id,
            )
        with pytest.raises(ValueError, match="至少要写 remark 或 conclusion"):
            await upsert_d1_response(db, writer_world.wp_id, "D1-empty")
        await db.rollback()

    assert await writer_world.response("D1-mismatch") is None
