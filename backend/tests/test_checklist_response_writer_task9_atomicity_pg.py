"""Task 9: PostgreSQL bulk and G7 atomicity evidence."""
from __future__ import annotations

import hashlib
import io
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID
import zipfile

import pytest

from tests.checklist_response_pg_world import (
    ChecklistResponsePgWorld,
    checklist_response_pg_world,
)
from tests.test_checklist_response_writer_task8_pg import _xlsx
from tests.test_checklist_response_writer_task9_pg import (
    _attempt_count,
    _install_write_guard,
    _logical_fingerprint,
    _rows_for_wp,
    _seed_response,
    _write_audit,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]


async def _install_snapshot_schema(world: ChecklistResponsePgWorld) -> None:
    async with world.engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TABLE wp_index (id UUID PRIMARY KEY, wp_code VARCHAR(64) NOT NULL)"
        )
        await connection.exec_driver_sql(
            "ALTER TABLE working_paper ADD COLUMN wp_index_id UUID REFERENCES wp_index(id)"
        )
        await connection.exec_driver_sql(
            """
            INSERT INTO wp_index(id, wp_code)
            SELECT id, 'TASK9-' || left(id::text, 8) FROM working_paper
            """
        )
        await connection.exec_driver_sql(
            "UPDATE working_paper SET wp_index_id = id"
        )
        await connection.exec_driver_sql(
            """
            CREATE TABLE workpaper_snapshots (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                project_id UUID NOT NULL REFERENCES projects(id),
                workpaper_id UUID NOT NULL REFERENCES working_paper(id),
                user_id UUID NOT NULL,
                snapshot_type VARCHAR(50) NOT NULL,
                description TEXT,
                change_summary TEXT,
                data_json JSONB NOT NULL,
                item_count INTEGER NOT NULL DEFAULT 0,
                data_size_bytes INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                is_locked BOOLEAN NOT NULL DEFAULT false,
                bound_dataset_id UUID
            )
            """
        )
        await connection.exec_driver_sql(
            "CREATE INDEX idx_task9_snapshots_wp_created "
            "ON workpaper_snapshots(workpaper_id, created_at DESC)"
        )


class _Task9VersionSidecar:
    """Keep snapshot restore on real PG while omitting unrelated content-lane tables."""

    async def current_revision(self, _wp_id: UUID) -> int:
        return 0

    async def commit_projection(self, **_kwargs: Any) -> object:
        return object()

    async def publish_committed_events(self, _receipt: object) -> None:
        return None


def _make_bulk_zip(files: dict[str, bytes], manifest: dict[str, Any]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
        )
    return output.getvalue()


def _valid_bulk_tab(api_prefix: str, marker: str) -> tuple[str, bytes, str]:
    if api_prefix == "d3":
        from app.routers.wp_render_strategies import _d3_import_export as module

        sheet_code = "D3-3"
        headers = module._required_import_headers(sheet_code)
        row = [marker, *range(1, len(headers))]
        return (
            sheet_code,
            _xlsx([(sheet_code, headers, [row])]),
            module._SHEET_ITEM_ID[sheet_code],
        )
    if api_prefix == "c24-journal":
        from app.routers.wp_render_strategies import _c24_import_export as module

        row = [
            "2025-01-15",
            1,
            "转",
            marker,
            "结转",
            "6001",
            "主营业务收入",
            0,
            100,
            1,
            "甲",
            "乙",
            "丙",
        ]
        return (
            "C24",
            _xlsx([("C24", module._HEADERS, [row])]),
            "C24-journal-entries",
        )
    raise AssertionError(api_prefix)


@pytest.mark.parametrize(
    ("success_prefix", "failure_prefix"),
    (("d3", "c24-journal"), ("c24-journal", "d3")),
    ids=("d-then-c-fails", "c-then-d-fails"),
)
async def test_bulk_all_or_nothing_restores_pg_fingerprint_and_no_commit(
    monkeypatch: pytest.MonkeyPatch,
    success_prefix: str,
    failure_prefix: str,
) -> None:
    from app.services.bulk_tab import _d_cycle_adapters as _d_registration
    from app.services.bulk_tab import _kfgh_cycle_adapters as _kfgh_registration
    from app.services.bulk_tab import bulk_import_service as bulk
    from app.services.bulk_tab.single_tab_adapter import import_tab
    from app.services.bulk_tab.snapshot_guard import AtomicityMode
    from app.services import version_trail_service
    from app.services import wp_bulk_tab_export

    assert _d_registration is not None and _kfgh_registration is not None
    success_sheet, success_bytes, success_item = _valid_bulk_tab(
        success_prefix,
        f"任务9-{success_prefix}",
    )
    failure_sheet = "C24" if failure_prefix == "c24-journal" else "D3-3"

    async with checklist_response_pg_world() as world:
        direct = await import_tab(
            world.session,
            str(world.wp_a2),
            success_prefix,
            success_sheet,
            success_bytes,
            "overwrite",
        )
        assert direct.status == "success"
        assert await world.response(world.wp_a2, success_item, session=world.session)
        assert await world.response(world.wp_a2, success_item) is None
        await world.session.rollback()
        assert await world.response(world.wp_a2, success_item) is None

        await _install_snapshot_schema(world)
        await _seed_response(
            world,
            world.wp_a,
            "bulk-existing",
            remark='{"manual":"keep"}',
        )
        before = _logical_fingerprint(await _rows_for_wp(world, world.wp_a))
        await _install_write_guard(world)
        entries = [
            (success_sheet, success_prefix, "task9/01-success.xlsx", success_bytes),
            (failure_sheet, failure_prefix, "task9/02-failure.xlsx", b"not-an-xlsx"),
        ]
        manifest_files = [
            {
                "sheet_code": sheet,
                "zip_path": path,
                "wp_id": str(world.wp_a),
                "api_prefix": prefix,
                "import_order": index,
                # 导出时的摘要 ≠ 回填后的文件：两张表都要真的导入（与导出时一致的表会被跳过，
                # spec writer-bulk-m10-review-followups R2.3）
                "sha256": hashlib.sha256(b"exported:" + content).hexdigest(),
            }
            for index, (sheet, prefix, path, content) in enumerate(entries, start=1)
        ]
        zip_bytes = _make_bulk_zip(
            {path: content for _sheet, _prefix, path, content in entries},
            {"cycles": ["TASK9"], "files": manifest_files},
        )
        topology = [
            {
                "sheet_code": entry["sheet_code"],
                "wp_id": entry["wp_id"],
                "api_prefix": entry["api_prefix"],
                "import_order": entry["import_order"],
                "depends_on_sheets": [],
            }
            for entry in manifest_files
        ]

        async def list_sheets(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
            return topology

        async def statuses(*_args: Any, **_kwargs: Any) -> dict[str, str]:
            return {str(world.wp_a): "draft"}

        async def no_audit(*_args: Any, **_kwargs: Any) -> None:
            return None

        monkeypatch.setattr(wp_bulk_tab_export, "list_import_sheets", list_sheets)
        monkeypatch.setattr(bulk, "_get_wp_statuses", statuses)
        monkeypatch.setattr(bulk, "_write_import_audit_log", no_audit)
        monkeypatch.setattr(
            version_trail_service,
            "build_content_mutation_service_writer",
            lambda _db: _Task9VersionSidecar(),
        )

        user = SimpleNamespace(
            id=world.actor_id,
            role=SimpleNamespace(value="admin"),
        )
        report = await bulk.run(
            world.session,
            str(world.project_a),
            zip_bytes,
            "overwrite",
            user=user,
            atomicity=AtomicityMode.ALL_OR_NOTHING,
        )
        assert report.rolled_back is True
        await world.session.commit()

        after_rows = await _rows_for_wp(world, world.wp_a)
        assert _logical_fingerprint(after_rows) == before
        assert await world.response(world.wp_a, success_item) is None
        audit_items = [row["item_id"] for row in await _write_audit(world)]
        assert success_item in audit_items
        assert "bulk-existing" in audit_items


async def test_g7_event_failure_keeps_commit_and_db_failure_skips_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_main_service as module,
    )

    async with checklist_response_pg_world() as world:
        service = module.G7LongTermEquityMainService(world.session)

        async def resolve_codes(
            project_id: UUID,
            year: int | None,
        ) -> tuple[list[str], list[str]]:
            assert project_id == world.project_a
            assert year == 2025
            return ["1511"], ["1511"]

        published: list[Any] = []

        async def fail_publish(payload: Any) -> None:
            published.append(payload)
            raise RuntimeError("task9 event broker unavailable")

        monkeypatch.setattr(service, "_resolve_codes", resolve_codes)
        monkeypatch.setattr(module.event_bus, "publish", fail_publish)
        result = await service.save_adjudication(
            world.wp_a,
            {
                "project_id": str(world.project_a),
                "year": 2025,
                "total_adjudicated": 12,
                "by_control_type": {"subsidiary": 12},
                "marker": "任务9事件失败仍保存",
            },
        )
        assert result["success"] is True
        assert result["warning"] == "审定数据已保存，但联动事件发布失败"
        assert len(published) == 1
        await world.session.commit()
        saved = await world.response(world.wp_a, "G7-1-adjudicated-amount")
        assert saved is not None
        assert saved["project_id"] == world.project_a
        assert "任务9事件失败仍保存" in saved["conclusion"]

        await _install_write_guard(
            world,
            fail_wp_id=world.wp_a2,
            fail_item_id="G7-1-adjudicated-amount",
        )
        db_failure_publishes: list[Any] = []

        async def publish_after_db(payload: Any) -> None:
            db_failure_publishes.append(payload)

        monkeypatch.setattr(module.event_bus, "publish", publish_after_db)
        failed = await service.save_adjudication(
            world.wp_a2,
            {
                "project_id": str(world.project_a),
                "year": 2025,
                "total_adjudicated": 99,
            },
        )
        assert failed["success"] is False
        assert failed["errors"][0]["field"] == "save"
        assert db_failure_publishes == []
        await world.session.rollback()
        assert await _attempt_count(world) == 1
        assert await _write_audit(world) == []
        assert await world.response(world.wp_a2, "G7-1-adjudicated-amount") is None
        assert await world.response(world.wp_a, "G7-1-adjudicated-amount") is not None
