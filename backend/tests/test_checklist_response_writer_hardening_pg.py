"""writer 加固与 M10 单一存储的真 PostgreSQL 用例（spec ``writer-bulk-m10-review-followups`` R4 / R5）。

只在 ``gt_checklist_writer_<hex>`` 临时库的随机 schema 里跑（见 ``checklist_response_pg_world``）。
"""

from __future__ import annotations

import asyncio
import json

import pytest
import sqlalchemy as sa

from app.core.request_actor import actor_scope, set_current_actor_id
from app.services import m10_other_equity_instruments_service as m10
from app.services.checklist_response_writer import (
    ChecklistResponseWorkpaperNotFound,
    ChecklistResponseWriter,
)
from app.services.m10_detail_rows import restore_rows
from tests.checklist_response_pg_world import checklist_response_pg_world

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]

#: 被锁挡住的一方在这段时间内不得完成（秒）。
_BLOCKED = 0.6
_SOFT_DELETE = sa.text("UPDATE working_paper SET is_deleted = true WHERE id = :id")


async def test_same_key_concurrent_upserts_leave_one_row() -> None:
    async with checklist_response_pg_world() as world:

        async def write(value: str) -> None:
            async with world.session_factory() as db:
                writer = await ChecklistResponseWriter.for_workpaper(db, world.wp_a)
                await writer.upsert("same-key", remark=value)
                await db.commit()

        await asyncio.gather(*(write(f"并发{i}") for i in range(8)))
        rows = await world.item_rows("same-key")

    assert len(rows) == 1
    assert rows[0]["content_version"] == 8
    assert rows[0]["remark"].startswith("并发")


async def test_soft_delete_waits_until_resolved_writer_commits() -> None:
    async with checklist_response_pg_world() as world:
        async with world.session_factory() as writer_db, world.session_factory() as deleter_db:
            writer = await ChecklistResponseWriter.for_workpaper(writer_db, world.wp_a)

            async def soft_delete() -> None:
                await deleter_db.execute(_SOFT_DELETE, {"id": world.wp_a})
                await deleter_db.commit()

            deleting = asyncio.create_task(soft_delete())
            done, _pending = await asyncio.wait({deleting}, timeout=_BLOCKED)
            assert not done, "解析出 active 底稿后应持有共享锁，软删要等写入事务提交"
            await writer.upsert("lock-item", remark="锁内写入")
            await writer_db.commit()
            await asyncio.wait_for(deleting, timeout=10)

        async with world.session_factory() as db:
            with pytest.raises(ChecklistResponseWorkpaperNotFound):
                await ChecklistResponseWriter.for_workpaper(db, world.wp_a)
        row = await world.response(world.wp_a, "lock-item")

    assert row is not None and row["remark"] == "锁内写入"


async def test_resolve_waiting_on_uncommitted_soft_delete_sees_deleted() -> None:
    async with checklist_response_pg_world() as world:
        async with world.session_factory() as deleter_db, world.session_factory() as writer_db:
            await deleter_db.execute(_SOFT_DELETE, {"id": world.wp_a})
            resolving = asyncio.create_task(ChecklistResponseWriter.for_workpaper(writer_db, world.wp_a))
            done, _pending = await asyncio.wait({resolving}, timeout=_BLOCKED)
            assert not done, "未提交的软删持有行锁，解析应等它结束"
            await deleter_db.commit()
            with pytest.raises(ChecklistResponseWorkpaperNotFound):
                await asyncio.wait_for(resolving, timeout=10)
            await writer_db.rollback()
        assert await world.count() == 0


async def test_writer_records_context_actor_unless_overridden() -> None:
    async with checklist_response_pg_world() as world:
        set_current_actor_id(None)
        db = world.session
        with actor_scope(world.actor_id):
            request_writer = await ChecklistResponseWriter.for_workpaper(db, world.wp_a)
            cleared = await ChecklistResponseWriter.for_workpaper(db, world.wp_a, updated_by=None)
        system_writer = await ChecklistResponseWriter.for_workpaper(db, world.wp_a)
        await request_writer.upsert("by-request", remark="请求内写入")
        await system_writer.upsert("by-system", remark="后台写入")
        await cleared.upsert("explicit-none", remark="显式不记操作人")
        await db.commit()

        rows = {item: await world.response(world.wp_a, item) for item in ("by-request", "by-system", "explicit-none")}

    assert rows["by-request"]["updated_by"] == world.actor_id
    assert rows["by-system"]["updated_by"] is None
    assert rows["explicit-none"]["updated_by"] is None


async def _detail_items(db, wp_id) -> list[dict]:
    rows = await db.execute(
        sa.text(
            "SELECT item_id, remark, conclusion FROM checklist_responses "
            "WHERE wp_id = :w AND item_id LIKE 'M10-2-row-%' ORDER BY item_id"
        ),
        {"w": wp_id},
    )
    return [dict(row) for row in rows.mappings().all()]


async def test_m10_import_export_round_trip_keeps_single_form() -> None:
    async with checklist_response_pg_world() as world:
        db = world.session
        wp = str(world.wp_a)
        legacy = {"instrument_name": "旧导入永续债", "instrument_type": "永续债", "period_begin": 90,
                  "issued_this_period": 10, "period_end": 100, "classification": "权益工具"}
        await db.execute(
            sa.text(
                "INSERT INTO checklist_responses (project_id, wp_id, item_id, conclusion) "
                "VALUES (:p, :w, 'M10-2-row-0001', :c)"
            ),
            {"p": world.project_a, "w": world.wp_a, "c": json.dumps(legacy, ensure_ascii=False)},
        )
        writer = await ChecklistResponseWriter.for_workpaper(db, world.wp_a)
        page_row = {"key": "page-2", "instrumentType": "preferredStock", "instrumentName": "页面优先股",
                    "beginning": 30, "grossIssuance": 5, "issuanceCost": 1, "redemption": 2, "conversion": 1,
                    "unadjustedEnd": 0, "ajeAmount": 3, "isDeferrable": True}
        await writer.upsert("M10-2-row-2-data", remark=json.dumps(page_row, ensure_ascii=False))
        await db.commit()
        before, _present = restore_rows(
            (item["item_id"], item["remark"], item["conclusion"]) for item in await _detail_items(db, world.wp_a)
        )

        first = await m10.import_data(wp, (await m10.export_data(wp, db, sheet="M10-2")).getvalue(), db, sheet="M10-2")
        await db.commit()
        after_first = await _detail_items(db, world.wp_a)
        second = await m10.import_data(wp, (await m10.export_data(wp, db, sheet="M10-2")).getvalue(), db, sheet="M10-2")
        await db.commit()
        after_second = await _detail_items(db, world.wp_a)

    assert first == second == {"imported_count": 2, "warnings": []}
    assert after_first == after_second
    with_content = [item for item in after_second if item["remark"] or item["conclusion"]]
    assert [item["item_id"] for item in with_content] == ["M10-2-row-1-data", "M10-2-row-2-data"]
    assert all(item["conclusion"] is None for item in with_content)
    legacy_row = next(item for item in after_second if item["item_id"] == "M10-2-row-0001")
    assert legacy_row["remark"] is None and legacy_row["conclusion"] is None
    restored, _present = restore_rows((item["item_id"], item["remark"], item["conclusion"]) for item in after_second)
    assert restored == before
