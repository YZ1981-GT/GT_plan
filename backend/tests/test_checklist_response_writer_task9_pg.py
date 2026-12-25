"""Task 9: real PostgreSQL transaction, HTTP, and duplicate-entry evidence."""
from __future__ import annotations

import importlib
import io
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from fastapi import FastAPI
import httpx
from openpyxl import Workbook
import pytest
import sqlalchemy as sa

from app.services.checklist_response_writer import ChecklistResponseWriter
from tests.checklist_response_pg_world import (
    ChecklistResponsePgWorld,
    checklist_response_pg_world,
)
from tests.test_checklist_response_writer_task3_sites import _install_aux_sources
from tests.test_checklist_response_writer_task8_pg import (
    _Upload,
    _configured_sheet,
    _xlsx,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]


async def _seed_response(
    world: ChecklistResponsePgWorld,
    wp_id: UUID,
    item_id: str,
    *,
    remark: str | None = None,
    conclusion: str | None = None,
) -> None:
    writer = await ChecklistResponseWriter.for_workpaper(world.session, wp_id)
    await writer.upsert(item_id, remark=remark, conclusion=conclusion)
    await world.session.commit()


def _first_json_element_bytes(payload: str) -> bytes:
    array_body = payload.lstrip()
    assert array_body.startswith("[")
    first = array_body[1:].lstrip()
    _value, end = json.JSONDecoder().raw_decode(first)
    return first[:end].encode("utf-8")


async def _rows_for_wp(
    world: ChecklistResponsePgWorld,
    wp_id: UUID,
    *,
    prefix: str | None = None,
) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, project_id, wp_id, item_id, conclusion, remark, wp_ref, "
        "updated_by, created_at, updated_at, content_version "
        "FROM checklist_responses WHERE wp_id = :wp_id"
    )
    params: dict[str, Any] = {"wp_id": wp_id}
    if prefix is not None:
        sql += " AND item_id LIKE :prefix"
        params["prefix"] = f"{prefix}%"
    sql += " ORDER BY item_id"
    async with world.session_factory() as observer:
        result = await observer.execute(sa.text(sql), params)
        return [dict(row) for row in result.mappings().all()]


def _physical_fingerprint(rows: list[dict[str, Any]]) -> bytes:
    serializable = [
        {key: str(value) if value is not None else None for key, value in row.items()}
        for row in rows
    ]
    return json.dumps(
        serializable,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _logical_fingerprint(rows: list[dict[str, Any]]) -> bytes:
    stable = [
        {
            key: str(row[key]) if row[key] is not None else None
            for key in (
                "project_id",
                "wp_id",
                "item_id",
                "conclusion",
                "remark",
                "wp_ref",
                "content_version",
            )
        }
        for row in rows
    ]
    return json.dumps(
        stable,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


async def _install_write_guard(
    world: ChecklistResponsePgWorld,
    *,
    fail_wp_id: UUID | None = None,
    fail_item_id: str | None = None,
    required_absent_items: tuple[str, ...] = (),
) -> None:
    statements = [
        "CREATE SEQUENCE task9_attempt_seq",
        "CREATE SEQUENCE task9_delete_seq",
        "CREATE TABLE task9_write_audit ("
        "attempt BIGINT NOT NULL, wp_id UUID NOT NULL, item_id TEXT NOT NULL, "
        "txid BIGINT NOT NULL)",
        "CREATE TABLE task9_failpoints ("
        "wp_id UUID NOT NULL, item_id TEXT NOT NULL, PRIMARY KEY (wp_id, item_id))",
        "CREATE TABLE task9_required_absent ("
        "wp_id UUID NOT NULL, item_id TEXT NOT NULL, PRIMARY KEY (wp_id, item_id))",
    ]
    async with world.engine.begin() as connection:
        for statement in statements:
            await connection.exec_driver_sql(statement)
        if fail_wp_id is not None and fail_item_id is not None:
            await connection.execute(
                sa.text(
                    "INSERT INTO task9_failpoints (wp_id, item_id) "
                    "VALUES (:wp_id, :item_id)"
                ),
                {"wp_id": fail_wp_id, "item_id": fail_item_id},
            )
        if required_absent_items:
            assert fail_wp_id is not None
            await connection.execute(
                sa.text(
                    "INSERT INTO task9_required_absent (wp_id, item_id) "
                    "VALUES (:wp_id, :item_id)"
                ),
                [
                    {"wp_id": fail_wp_id, "item_id": item_id}
                    for item_id in required_absent_items
                ],
            )
        await connection.exec_driver_sql(
            """
            CREATE FUNCTION task9_guard_checklist_write() RETURNS trigger
            LANGUAGE plpgsql AS $$
            DECLARE attempt_no BIGINT;
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM task9_required_absent required
                    JOIN checklist_responses existing
                      ON existing.wp_id = required.wp_id
                     AND existing.item_id = required.item_id
                    WHERE required.wp_id = NEW.wp_id
                ) THEN
                    RAISE EXCEPTION 'task9 old rows still existed before insert'
                        USING ERRCODE = '23514';
                END IF;
                attempt_no := nextval('task9_attempt_seq');
                INSERT INTO task9_write_audit(attempt, wp_id, item_id, txid)
                VALUES (attempt_no, NEW.wp_id, NEW.item_id, txid_current());
                IF EXISTS (
                    SELECT 1 FROM task9_failpoints
                    WHERE wp_id = NEW.wp_id AND item_id = NEW.item_id
                ) THEN
                    RAISE EXCEPTION 'task9 injected database failure for %', NEW.item_id
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END
            $$
            """
        )
        await connection.exec_driver_sql(
            """
            CREATE TRIGGER task9_guard_checklist_write
            BEFORE INSERT OR UPDATE ON checklist_responses
            FOR EACH ROW EXECUTE FUNCTION task9_guard_checklist_write()
            """
        )
        await connection.exec_driver_sql(
            """
            CREATE FUNCTION task9_track_checklist_delete() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM nextval('task9_delete_seq');
                RETURN OLD;
            END
            $$
            """
        )
        await connection.exec_driver_sql(
            """
            CREATE TRIGGER task9_track_checklist_delete
            BEFORE DELETE ON checklist_responses
            FOR EACH ROW EXECUTE FUNCTION task9_track_checklist_delete()
            """
        )


async def _clear_failpoints(world: ChecklistResponsePgWorld) -> None:
    async with world.engine.begin() as connection:
        await connection.exec_driver_sql("DELETE FROM task9_failpoints")
        await connection.exec_driver_sql("DELETE FROM task9_required_absent")


async def _attempt_count(world: ChecklistResponsePgWorld) -> int:
    async with world.engine.connect() as connection:
        return int(await connection.scalar(sa.text("SELECT last_value FROM task9_attempt_seq")))


async def _delete_attempt_count(world: ChecklistResponsePgWorld) -> int:
    async with world.engine.connect() as connection:
        row = (
            await connection.execute(
                sa.text("SELECT last_value, is_called FROM task9_delete_seq")
            )
        ).one()
        return int(row[0]) if row[1] else 0


async def _write_audit(world: ChecklistResponsePgWorld) -> list[dict[str, Any]]:
    async with world.engine.connect() as connection:
        rows = (
            await connection.execute(
                sa.text(
                    "SELECT attempt, wp_id, item_id, txid "
                    "FROM task9_write_audit ORDER BY attempt"
                )
            )
        ).mappings().all()
        return [dict(row) for row in rows]


_MERGE_CASES = (
    (
        "app.routers.wp_render_strategies._d3_import_export",
        "d3_import_aux_balance",
        "D3-det-rows",
        "customerName",
    ),
    (
        "app.routers.wp_render_strategies._d5_import_export",
        "d5_import_aux_balance",
        "D5-2-rows",
        "itemName",
    ),
    (
        "app.routers.wp_render_strategies._d6_import_export",
        "d6_import_aux_balance",
        "D6-2-rows",
        "contractName",
    ),
)


@pytest.mark.parametrize(
    ("module_name", "endpoint_name", "item_id", "business_key"),
    _MERGE_CASES,
    ids=("d3", "d5", "d6"),
)
async def test_aux_merge_preserves_manual_bytes_and_is_idempotent_on_pg(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    endpoint_name: str,
    item_id: str,
    business_key: str,
) -> None:
    _install_aux_sources(monkeypatch)
    module = importlib.import_module(module_name)
    manual_row = {
        "rowId": "manual-row",
        business_key: "已有单位",
        "manualNote": "人工值不得覆盖",
        "nested": {"flag": True, "amount": "001.2300"},
    }
    manual_bytes = json.dumps(manual_row, ensure_ascii=False).encode("utf-8")

    async with checklist_response_pg_world() as world:
        await _seed_response(
            world,
            world.wp_a,
            item_id,
            remark=json.dumps([manual_row], ensure_ascii=False),
        )

        first = await getattr(module, endpoint_name)(
            str(world.wp_a),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        first_row = await world.response(world.wp_a, item_id)
        assert first["imported_count"] == 1
        assert first_row is not None
        first_payload = json.loads(first_row["remark"])
        assert _first_json_element_bytes(first_row["remark"]) == manual_bytes
        assert [row[business_key] for row in first_payload] == [
            "已有单位",
            "新增单位",
        ]
        assert first_row["project_id"] == world.project_a
        assert first_row["content_version"] == 2

        second = await getattr(module, endpoint_name)(
            str(world.wp_a),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        second_row = await world.response(world.wp_a, item_id)
        assert second["imported_count"] == 0
        assert second_row is not None
        second_payload = json.loads(second_row["remark"])
        assert _first_json_element_bytes(second_row["remark"]) == manual_bytes
        assert len(second_payload) == 2
        assert second_row["project_id"] == world.project_a
        assert second_row["content_version"] == 3


@pytest.mark.parametrize(
    ("module_name", "endpoint_name", "item_id", "business_key"),
    _MERGE_CASES,
    ids=("d3", "d5", "d6"),
)
async def test_aux_merge_database_failure_restores_existing_row_on_pg(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    endpoint_name: str,
    item_id: str,
    business_key: str,
) -> None:
    _install_aux_sources(monkeypatch)
    module = importlib.import_module(module_name)
    manual_row = {
        "rowId": "manual-row",
        business_key: "已有单位",
        "manualNote": "数据库失败后必须原样保留",
        "nested": {"flag": True, "amount": "001.2300"},
    }

    async with checklist_response_pg_world() as world:
        await _seed_response(
            world,
            world.wp_a,
            item_id,
            remark=json.dumps([manual_row], ensure_ascii=False),
        )
        before = await _rows_for_wp(world, world.wp_a)
        before_fingerprint = _physical_fingerprint(before)
        await _install_write_guard(
            world,
            fail_wp_id=world.wp_a,
            fail_item_id=item_id,
        )

        with pytest.raises(sa.exc.DBAPIError):
            await getattr(module, endpoint_name)(
                str(world.wp_a),
                db=world.session,
                current_user=SimpleNamespace(id=world.actor_id),
            )

        after = await _rows_for_wp(world, world.wp_a)
        assert _physical_fingerprint(after) == before_fingerprint
        assert await _attempt_count(world) == 1
        assert await _write_audit(world) == []
        restored = await world.response(world.wp_a, item_id)
        assert restored is not None
        assert restored["project_id"] == world.project_a
        assert restored["content_version"] == 1
        assert json.loads(restored["remark"]) == [manual_row]


async def test_l4_three_items_are_atomic_and_share_one_pg_transaction() -> None:
    from app.routers import l4_bonds_payable as router_module
    from app.services import l4_bonds_payable_service as service

    content = _xlsx(
        [
            _configured_sheet(service, "L4-6", "任务9债券"),
            _configured_sheet(service, "L4-7", "任务9债券"),
            _configured_sheet(service, "L4-2-基础", "任务9债券"),
        ]
    )
    item_ids = {
        "L4-initial-measure-rows",
        "L4-schedule-rows",
        "L4-detail-rows",
    }

    async with checklist_response_pg_world() as world:
        await _install_write_guard(
            world,
            fail_wp_id=world.wp_a,
            fail_item_id="L4-detail-rows",
        )
        with pytest.raises(sa.exc.DBAPIError):
            await router_module.l4_import_data(
                str(world.wp_a),
                file=_Upload(content),
                db=world.session,
                current_user=SimpleNamespace(id=world.actor_id),
            )

        assert await _attempt_count(world) == 3
        assert await _write_audit(world) == []
        for item_id in item_ids:
            assert await world.response(world.wp_a, item_id) is None

        await _clear_failpoints(world)
        result = await router_module.l4_import_data(
            str(world.wp_a),
            file=_Upload(content),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        assert result["imported_counts"]["L4-2-merged"] == 1

        committed_rows = {
            row["item_id"]: row
            for row in await _rows_for_wp(world, world.wp_a)
            if row["item_id"] in item_ids
        }
        assert set(committed_rows) == item_ids
        assert {row["project_id"] for row in committed_rows.values()} == {
            world.project_a
        }
        audit = await _write_audit(world)
        assert [row["item_id"] for row in audit] == [
            "L4-initial-measure-rows",
            "L4-schedule-rows",
            "L4-detail-rows",
        ]
        assert len({row["txid"] for row in audit}) == 1


async def test_s_delete_then_partial_insert_failure_restores_old_rows_on_pg() -> None:
    from app.routers import s_estimate_calculation as router_module
    from app.services import s_estimate_import_export_service as service

    grid_prefix = "s-estimate-S21-2-row-"
    old_item_ids = (f"{grid_prefix}0090", f"{grid_prefix}0091")
    async with checklist_response_pg_world() as world:
        writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
        await writer.upsert(
            old_item_ids[0],
            remark=json.dumps({"category": "旧行甲", "monthly": [9] * 12}, ensure_ascii=False),
        )
        await writer.upsert(
            old_item_ids[1],
            remark=json.dumps({"category": "旧行乙", "monthly": [8] * 12}, ensure_ascii=False),
        )
        await world.session.commit()
        before = await _rows_for_wp(world, world.wp_a, prefix=grid_prefix)
        before_fingerprint = _physical_fingerprint(before)

        await _install_write_guard(
            world,
            fail_wp_id=world.wp_a,
            fail_item_id=f"{grid_prefix}0002",
            required_absent_items=old_item_ids,
        )
        grid = service._SHEET_CONFIGS["S21-2"]
        grid_content = _xlsx(
            [
                (
                    grid["title"],
                    grid["headers"],
                    [
                        ["新行甲", *([1] * 12), 12],
                        ["新行乙", *([2] * 12), 24],
                    ],
                )
            ]
        )
        with pytest.raises(sa.exc.DBAPIError):
            await router_module.s_estimate_import_data(
                str(world.wp_a),
                sheet="S21-2",
                file=_Upload(grid_content),
                db=world.session,
                current_user=SimpleNamespace(id=world.actor_id),
            )

        after = await _rows_for_wp(world, world.wp_a, prefix=grid_prefix)
        assert _physical_fingerprint(after) == before_fingerprint
        assert await _delete_attempt_count(world) == 2
        assert await _attempt_count(world) == 2
        assert await _write_audit(world) == []
        assert {row["item_id"] for row in after} == set(old_item_ids)

        await _clear_failpoints(world)
        dynamic = service._SHEET_CONFIGS["S20-unrelated"]
        dynamic_content = _xlsx(
            [
                (
                    dynamic["title"],
                    dynamic["headers"],
                    [["收入甲", 100, 80, "理由甲"], ["收入乙", 90, 70, "理由乙"]],
                )
            ]
        )
        dynamic_result = await router_module.s_estimate_import_data(
            str(world.wp_a),
            sheet="S20-unrelated",
            file=_Upload(dynamic_content),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        assert dynamic_result["imported_count"] == 2
        dynamic_rows = await _rows_for_wp(
            world,
            world.wp_a,
            prefix="s-estimate-S20-unrelated-row-",
        )
        assert len(dynamic_rows) == 2
        assert {row["project_id"] for row in dynamic_rows} == {world.project_a}
        assert {row["content_version"] for row in dynamic_rows} == {1}


async def test_s_dynamic_partial_insert_failure_restores_old_rows_on_pg() -> None:
    from app.routers import s_estimate_calculation as router_module
    from app.services import s_estimate_import_export_service as service

    prefix = "s-estimate-S20-unrelated-row-"
    old_item_ids = (f"{prefix}0090", f"{prefix}0091")
    async with checklist_response_pg_world() as world:
        writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
        await writer.upsert(
            old_item_ids[0],
            remark=json.dumps(
                {"item": "旧行甲", "currentYear": 9, "priorYear": 8},
                ensure_ascii=False,
            ),
        )
        await writer.upsert(
            old_item_ids[1],
            remark=json.dumps(
                {"item": "旧行乙", "currentYear": 7, "priorYear": 6},
                ensure_ascii=False,
            ),
        )
        await world.session.commit()
        before = await _rows_for_wp(world, world.wp_a, prefix=prefix)
        before_fingerprint = _physical_fingerprint(before)

        await _install_write_guard(
            world,
            fail_wp_id=world.wp_a,
            fail_item_id=f"{prefix}0002",
            required_absent_items=old_item_ids,
        )
        dynamic = service._SHEET_CONFIGS["S20-unrelated"]
        content = _xlsx(
            [
                (
                    dynamic["title"],
                    dynamic["headers"],
                    [["收入甲", 100, 80, "理由甲"], ["收入乙", 90, 70, "理由乙"]],
                )
            ]
        )

        with pytest.raises(sa.exc.DBAPIError):
            await router_module.s_estimate_import_data(
                str(world.wp_a),
                sheet="S20-unrelated",
                file=_Upload(content),
                db=world.session,
                current_user=SimpleNamespace(id=world.actor_id),
            )

        after = await _rows_for_wp(world, world.wp_a, prefix=prefix)
        assert _physical_fingerprint(after) == before_fingerprint
        assert await _delete_attempt_count(world) == 2
        assert await _attempt_count(world) == 2
        assert await _write_audit(world) == []
        assert {row["item_id"] for row in after} == set(old_item_ids)


def _h7_payload(prefix: str) -> bytes:
    return _xlsx(
        [
            (
                "H7-数据",
                ["编号", "项目", "金额", "备注"],
                [
                    [f"H7-{prefix}-1", "苗木甲", 10, f"{prefix}备注甲"],
                    [f"H7-{prefix}-2", "苗木乙", 20, f"{prefix}备注乙"],
                ],
            )
        ]
    )


async def test_h7_real_http_commits_and_propagates_pg_failure() -> None:
    from app.routers import h7_biological_assets as h7_router

    async with checklist_response_pg_world() as world:
        app = FastAPI()
        app.include_router(h7_router.router)

        async def provide_db():
            yield world.session

        app.dependency_overrides[h7_router.get_db] = provide_db
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://task9.local",
        ) as client:
            success = await client.post(
                f"/api/workpapers/{world.wp_a}/h7/import-data",
                params={"sheet": "H7-数据"},
                files={
                    "file": (
                        "h7-success.xlsx",
                        _h7_payload("success"),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert success.status_code == 200
            assert success.json()["data"]["imported_count"] == 2
            success_row_1 = await world.response(world.wp_a, "H7-success-1")
            success_row_2 = await world.response(world.wp_a, "H7-success-2")
            assert success_row_1 is not None and success_row_2 is not None
            assert {
                success_row_1["project_id"],
                success_row_2["project_id"],
            } == {world.project_a}

            await _install_write_guard(
                world,
                fail_wp_id=world.wp_a2,
                fail_item_id="H7-fail-2",
            )
            failed = await client.post(
                f"/api/workpapers/{world.wp_a2}/h7/import-data",
                params={"sheet": "H7-数据"},
                files={
                    "file": (
                        "h7-fail.xlsx",
                        _h7_payload("fail"),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
        assert failed.status_code == 500
        assert "task9 injected" not in failed.text
        assert await _attempt_count(world) == 2
        assert await _write_audit(world) == []
        assert await world.response(world.wp_a2, "H7-fail-1") is None
        assert await world.response(world.wp_a2, "H7-fail-2") is None
        assert await world.response(world.wp_a, "H7-success-1") is not None


async def _stored_payload(
    world: ChecklistResponsePgWorld,
    wp_id: UUID,
    item_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    row = await world.response(wp_id, item_id)
    assert row is not None and row["remark"] is not None
    payload = json.loads(row["remark"])
    assert isinstance(payload, list) and len(payload) == 1
    return row, payload[0]


def _values_for_headers(
    headers: list[str],
    values: dict[str, Any],
) -> list[Any]:
    return [values.get(header) for header in headers]


def _titled_xlsx(title: str, headers: list[str], row: list[Any]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = title[:31]
    worksheet.append([title])
    worksheet.append(headers)
    worksheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()

