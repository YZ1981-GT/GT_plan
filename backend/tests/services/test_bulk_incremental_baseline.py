"""批量数据导出 v2 增量基线的累计、隔离与成功边界测试。"""
from __future__ import annotations

import io
import uuid
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from openpyxl import Workbook

from app.models.core import Project
from app.services.bulk_tab import bulk_export_service
from app.services.bulk_tab.exceptions import BulkExportNothingToExportError
from app.services.bulk_tab.incremental_baseline import (
    BASELINE_KEY,
    BaselineUpdate,
    data_baseline_hashes,
    merge_incremental_baseline,
    persist_incremental_baseline,
)
from app.services.bulk_tab.manifest_builder import BulkManifest, ManifestFileEntry
from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256


class _Db:
    def __init__(self, wizard_state=None):
        self.project = SimpleNamespace(wizard_state=wizard_state)
        self.get_calls = 0
        self.flushed = False

    async def get(self, *_args, **_kwargs):
        self.get_calls += 1
        return self.project

    async def flush(self):
        self.flushed = True


def _entry(addr_id: str, prefix: str, *, sheet_code: str = "D2-1") -> ManifestFileEntry:
    return ManifestFileEntry(
        addr_id=addr_id,
        wp_code="D2",
        parent_wp_code="D2",
        sheet_code=sheet_code,
        sheet_name=f"明细-{prefix}",
        origin="standard",
        api_prefix=prefix,
        item_id="rows",
        storage_field="remark",
        wp_id=str(uuid.uuid4()),
        import_order=1,
        depends_on_sheets=[],
        zip_path=f"D/D2/{prefix}.xlsx",
        sha256="",
    )


def _manifest(entries: list[ManifestFileEntry], *, mode: str = "data") -> BulkManifest:
    return BulkManifest(
        project_id=str(uuid.uuid4()),
        audit_year=2025,
        exported_at="2026-12-24T12:00:00+00:00",
        exported_by="tester",
        platform_version="test",
        mode=mode,
        cycles=["D"],
        files=entries,
    )


def _xlsx(*rows: str) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["列"])
    for row in rows:
        sheet.append([row])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _digest(payload: bytes) -> str:
    return xlsx_content_sha256(payload)


def _zip_xlsx_names(buffer: io.BytesIO) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        return {name for name in archive.namelist() if name.endswith(".xlsx") and not name.startswith("_")}


def _patch_export_world(monkeypatch, entries_factory, payloads):
    monkeypatch.setattr(
        bulk_export_service,
        "build_manifest",
        AsyncMock(side_effect=lambda **kw: _manifest(entries_factory(), mode=kw["mode"])),
    )

    async def _export_tab(**kwargs):
        value = payloads[kwargs["api_prefix"]]
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(bulk_export_service, "export_tab", _export_tab)
    monkeypatch.setattr(
        bulk_export_service,
        "_write_project_data_files",
        AsyncMock(return_value=([], None)),
    )


def test_reader_ignores_legacy_template_and_malformed_baselines():
    assert data_baseline_hashes({BASELINE_KEY: {"mode": "data", "file_hashes": {"a": "1"}}}) == {}
    assert data_baseline_hashes({BASELINE_KEY: {"version": 2, "mode": "template", "file_hashes": {"a": "1"}}}) == {}
    assert data_baseline_hashes({BASELINE_KEY: {"version": 2, "mode": "data", "file_hashes": []}}) == {}
    assert data_baseline_hashes(
        {BASELINE_KEY: {"version": 2, "mode": "data", "file_hashes": {"a": "1", "": "x", "b": None}}}
    ) == {"a": "1"}


@pytest.mark.asyncio
async def test_three_rounds_use_addr_id_and_keep_cumulative_baseline(monkeypatch):
    addr_a = "D/D2/a"
    addr_b = "D/D2/b"
    state = {"other": {"keep": True}}
    db = _Db(state)

    def entries():
        # 故意使用相同 sheet_code；旧实现按 sheet_code 会碰撞。
        return [_entry(addr_a, "a"), _entry(addr_b, "b")]

    payloads = {"a": b"A1", "b": b"B1"}
    _patch_export_world(monkeypatch, entries, payloads)

    first = await bulk_export_service.export_with_baseline(
        db, uuid.uuid4(), ["D"], "data"
    )
    assert first.baseline_update is not None
    state, hashes = merge_incremental_baseline(state, first.baseline_update)
    db.project.wizard_state = state
    assert hashes == {addr_a: _digest(b"A1"), addr_b: _digest(b"B1")}
    assert db.project.wizard_state["other"] == {"keep": True}
    assert _zip_xlsx_names(first.buffer) == {"D/D2/a.xlsx", "D/D2/b.xlsx"}

    payloads["a"] = b"A2"
    second = await bulk_export_service.export_with_baseline(
        db, uuid.uuid4(), ["D"], "data", incremental=True
    )
    state, hashes = merge_incremental_baseline(state, second.baseline_update)
    db.project.wizard_state = state
    assert _zip_xlsx_names(second.buffer) == {"D/D2/a.xlsx"}
    assert hashes == {addr_a: _digest(b"A2"), addr_b: _digest(b"B1")}

    payloads["b"] = b"B2"
    third = await bulk_export_service.export_with_baseline(
        db, uuid.uuid4(), ["D"], "data", incremental=True
    )
    state, hashes = merge_incremental_baseline(state, third.baseline_update)
    assert _zip_xlsx_names(third.buffer) == {"D/D2/b.xlsx"}
    assert hashes == {addr_a: _digest(b"A2"), addr_b: _digest(b"B2")}


@pytest.mark.asyncio
async def test_partial_visibility_no_data_and_fail_soft_preserve_old_keys(monkeypatch):
    entries = lambda: [
        _entry("addr-a", "a"),
        _entry("addr-b", "b"),
        _entry("addr-c", "c"),
        _entry("addr-d", "d"),
    ]
    a2 = _xlsx("A2")
    b1 = _xlsx("B1")
    payloads = {
        "a": a2,
        "b": b1,
        "c": _xlsx(),
        "d": RuntimeError("单 Tab 失败"),
    }
    _patch_export_world(monkeypatch, entries, payloads)
    state = {
        "unrelated": 7,
        BASELINE_KEY: {
            "version": 2,
            "mode": "data",
            "exported_at": "old",
            "file_hashes": {
                "addr-a": "old-a",
                "addr-b": _digest(b1),
                "addr-c": "old-c",
                "addr-d": "old-d",
                "addr-unselected": "old-e",
            },
        },
    }
    db = _Db(state)

    result = await bulk_export_service.export_with_baseline(
        db,
        uuid.uuid4(),
        ["D"],
        "data",
        incremental=True,
        only_with_data=True,
    )
    assert result.baseline_update is not None
    assert dict(result.baseline_update.file_hashes) == {
        "addr-a": _digest(a2),
        "addr-b": _digest(b1),
    }
    merged_state, hashes = merge_incremental_baseline(state, result.baseline_update)
    assert _zip_xlsx_names(result.buffer) == {"D/D2/a.xlsx"}
    assert hashes == {
        "addr-a": _digest(a2),
        "addr-b": _digest(b1),
        "addr-c": "old-c",
        "addr-d": "old-d",
        "addr-unselected": "old-e",
    }
    assert merged_state["unrelated"] == 7


@pytest.mark.asyncio
async def test_template_never_reads_or_returns_data_baseline(monkeypatch):
    _patch_export_world(monkeypatch, lambda: [_entry("addr-a", "a")], {"a": b"template"})

    class _NoReadDb:
        async def get(self, *_args, **_kwargs):
            raise AssertionError("模板导出不应读取数据基线")

    result = await bulk_export_service.export_with_baseline(
        _NoReadDb(), uuid.uuid4(), ["D"], "template", incremental=True
    )
    assert result.baseline_update is None


@pytest.mark.asyncio
async def test_all_unchanged_keeps_actionable_422_and_no_baseline_write(monkeypatch):
    payload = b"same"
    _patch_export_world(monkeypatch, lambda: [_entry("addr-a", "a")], {"a": payload})
    extras = AsyncMock(return_value=([], None))
    monkeypatch.setattr(bulk_export_service, "_write_project_data_files", extras)
    db = _Db(
        {
            BASELINE_KEY: {
                "version": 2,
                "mode": "data",
                "file_hashes": {"addr-a": _digest(payload)},
            }
        }
    )

    with pytest.raises(BulkExportNothingToExportError, match="增量导出"):
        await bulk_export_service.export_with_baseline(
            db, uuid.uuid4(), ["D"], "data", incremental=True
        )
    extras.assert_not_awaited()
    assert db.flushed is False


@pytest.mark.asyncio
async def test_finalize_failure_cannot_expose_baseline_update(monkeypatch):
    _patch_export_world(monkeypatch, lambda: [_entry("addr-a", "a")], {"a": b"changed"})
    monkeypatch.setattr(
        bulk_export_service.ZipAssembler,
        "finalize",
        lambda self: (_ for _ in ()).throw(RuntimeError("finalize failed")),
    )
    db = _Db({"keep": 1})

    with pytest.raises(RuntimeError, match="finalize failed"):
        await bulk_export_service.export_with_baseline(
            db, uuid.uuid4(), ["D"], "data"
        )
    assert db.project.wizard_state == {"keep": 1}
    assert db.flushed is False


class _PersistDb:
    def __init__(self, project: Project, *, flush_error: Exception | None = None):
        self.project = project
        self.statement = None
        self.flush_error = flush_error
        self.flush_calls = 0

    async def execute(self, statement):
        self.statement = statement
        return SimpleNamespace(scalar_one_or_none=lambda: self.project)

    async def flush(self):
        self.flush_calls += 1
        if self.flush_error:
            raise self.flush_error


@pytest.mark.asyncio
async def test_persist_locks_reloads_merges_and_preserves_other_wizard_keys():
    project_id = uuid.uuid4()
    original = {
        "other": {"keep": True},
        BASELINE_KEY: {
            "version": 2,
            "mode": "data",
            "exported_at": "old",
            "file_hashes": {"old": "hash-old"},
        },
    }
    project = Project(
        id=project_id,
        name="测试项目",
        client_name="测试客户",
        wizard_state=original,
    )
    db = _PersistDb(project)
    update = BaselineUpdate("new-time", {"new": "hash-new"})

    merged = await persist_incremental_baseline(db, project_id, update)

    assert merged == {"old": "hash-old", "new": "hash-new"}
    assert project.wizard_state["other"] == {"keep": True}
    assert project.wizard_state[BASELINE_KEY] == {
        "version": 2,
        "mode": "data",
        "exported_at": "new-time",
        "file_hashes": merged,
    }
    assert original[BASELINE_KEY]["file_hashes"] == {"old": "hash-old"}
    assert db.flush_calls == 1
    assert db.statement._for_update_arg is not None
    assert db.statement.get_execution_options()["populate_existing"] is True


@pytest.mark.asyncio
async def test_persist_failure_is_not_swallowed():
    project_id = uuid.uuid4()
    project = Project(
        id=project_id,
        name="测试项目",
        client_name="测试客户",
        wizard_state={},
    )
    db = _PersistDb(project, flush_error=RuntimeError("flush failed"))
    with pytest.raises(RuntimeError, match="flush failed"):
        await persist_incremental_baseline(
            db,
            project_id,
            BaselineUpdate("now", {"addr": "hash"}),
        )


@pytest.mark.asyncio
async def test_aes_failure_cannot_expose_baseline_update(monkeypatch):
    _patch_export_world(monkeypatch, lambda: [_entry("addr-a", "a")], {"a": b"changed"})
    monkeypatch.setattr(bulk_export_service, "_require_zip_encryption", lambda: None)
    monkeypatch.setattr(
        bulk_export_service,
        "_encrypt_zip",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("aes failed")),
    )
    db = _Db({"keep": 1})

    with pytest.raises(RuntimeError, match="aes failed"):
        await bulk_export_service.export_with_baseline(
            db,
            uuid.uuid4(),
            ["D"],
            "data",
            password="Audit-Pa55!",
        )
    assert db.project.wizard_state == {"keep": 1}
    assert db.flushed is False
