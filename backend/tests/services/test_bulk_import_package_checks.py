"""批量导入的整包检查与「未修改即跳过」（spec writer-bulk-m10-review-followups R1~R3）。

用真实导出服务产出的 ZIP 走真实导入服务：manifest 双哈希、回填改文件 / 删文件、CRC 损坏、
其他项目的包、导出后底稿已重建。数据库与单表适配器用替身，判据都落在导入服务的真实分支上。
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from openpyxl import Workbook, load_workbook

from app.services.bulk_tab import bulk_export_service, bulk_import_service
from app.services.bulk_tab.import_plan import align, is_unchanged
from app.services.bulk_tab.manifest_builder import BulkManifest, ManifestFileEntry
from app.services.bulk_tab.single_tab_adapter import TabImportResult
from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256
from app.services.bulk_tab.zip_handler import ZipReader

_PATCH_LIST_IMPORT = "app.services.wp_bulk_tab_export.list_import_sheets"
_PROJECT = str(uuid.uuid4())
_WP = {"D2-1": str(uuid.uuid4()), "D2-2": str(uuid.uuid4())}


def _xlsx(*values: str) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["列"])
    for value in values:
        sheet.append([value])
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _entry(code: str) -> ManifestFileEntry:
    return ManifestFileEntry(
        addr_id=f"D2/{code}/rows", wp_code="D2", parent_wp_code="D2", sheet_code=code,
        sheet_name=f"明细-{code}", origin="standard", api_prefix="d2", item_id=f"{code}-rows",
        storage_field="remark", wp_id=_WP[code], import_order=1, depends_on_sheets=[],
        zip_path=f"D/D2/{code}_明细表_数据.xlsx", sha256="",
    )


def _topology() -> list[dict]:
    return [
        {"sheet_code": code, "wp_id": wp, "api_prefix": "d2", "import_order": i, "depends_on_sheets": []}
        for i, (code, wp) in enumerate(_WP.items(), start=1)
    ]


@pytest.fixture(scope="module")
def exported() -> bytes:
    """真实导出服务产出的数据包（manifest、README、目录表都由服务写）。"""
    import asyncio

    payloads = {"D2-1": _xlsx("A"), "D2-2": _xlsx("B")}
    manifest = BulkManifest(project_id=_PROJECT, audit_year=2025, exported_at="2026-12-25T00:00:00+00:00",
                            mode="data", cycles=["D"], files=[_entry("D2-1"), _entry("D2-2")])

    async def _export_tab(**kwargs):
        return payloads[kwargs["sheet_code"]]

    async def _go() -> bytes:
        with patch.object(bulk_export_service, "build_manifest", AsyncMock(return_value=manifest)), \
             patch.object(bulk_export_service, "export_tab", _export_tab), \
             patch.object(bulk_export_service, "_write_project_data_files", AsyncMock(return_value=([], None))):
            result = await bulk_export_service.export_with_baseline(AsyncMock(), uuid.UUID(_PROJECT), ["D"], "data")
        return result.buffer.getvalue()

    return asyncio.run(_go())


def _rezip(original: bytes, *, edit: str | None = None, drop: str | None = None,
           manifest_patch=None, stored: bool = False) -> bytes:
    out = io.BytesIO()
    mode = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(io.BytesIO(original)) as src, zipfile.ZipFile(out, "w", compression=mode) as dst:
        for name in src.namelist():
            if name == drop:
                continue
            data = src.read(name)
            if name == edit:
                workbook = load_workbook(io.BytesIO(data))
                workbook.active["A2"] = "改过"
                buf = io.BytesIO()
                workbook.save(buf)
                data = buf.getvalue()
            if name == "manifest.json" and manifest_patch is not None:
                manifest = json.loads(data)
                manifest_patch(manifest)
                data = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
            dst.writestr(name, data)
    return out.getvalue()


def _path(code: str) -> str:
    return f"D/D2/{code}_明细表_数据.xlsx"


async def _dry_run(payload: bytes, *, project: str = _PROJECT, preflight=None):
    with patch(_PATCH_LIST_IMPORT, AsyncMock(return_value=_topology())), \
         patch.object(bulk_import_service, "_get_wp_statuses", AsyncMock(return_value={})):
        return await bulk_import_service.dry_run(AsyncMock(), project, payload, "overwrite", preflight=preflight)


def _status(report) -> dict[str, str]:
    return {sheet.sheet_code: sheet.status for sheet in report.sheets}


def test_manifest_sha256_is_raw_bytes_and_content_hash_is_semantic(exported: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for entry in manifest["files"]:
            member = archive.read(entry["zip_path"])
            assert entry["sha256"] == hashlib.sha256(member).hexdigest()
            assert entry["content_sha256"] == xlsx_content_sha256(member)
            assert entry["sha256"] != entry["content_sha256"]
    with ZipReader.from_bytes(exported) as reader:
        assert reader.verify_integrity() == [], "离线核对：原样导出包逐文件原始字节一致"
        reader.verify_readable()


@pytest.mark.asyncio
async def test_original_package_dry_run_reports_every_sheet_unchanged(exported: bytes) -> None:
    report = await _dry_run(exported)
    assert _status(report) == {"D2-1": "unchanged", "D2-2": "unchanged"}
    assert all(sheet.reason for sheet in report.sheets)


@pytest.mark.asyncio
async def test_edited_file_is_imported_untouched_file_skipped_without_snapshot(exported: bytes) -> None:
    payload = _rezip(exported, edit=_path("D2-1"))
    imported: list[str] = []

    async def _import_tab(db, wp_id, api_prefix, sheet_code, xlsx_bytes, strategy):
        imported.append(sheet_code)
        return TabImportResult(status="success", rows_imported=1)

    snapshot = AsyncMock(return_value=[])
    with patch(_PATCH_LIST_IMPORT, AsyncMock(return_value=_topology())), \
         patch.object(bulk_import_service, "_get_wp_statuses", AsyncMock(return_value={})), \
         patch.object(bulk_import_service, "import_tab", _import_tab), \
         patch.object(bulk_import_service.SnapshotGuard, "snapshot", snapshot), \
         patch.object(bulk_import_service, "_write_import_audit_log", AsyncMock()):
        report = await bulk_import_service.run(
            AsyncMock(), _PROJECT, payload, "overwrite", user=SimpleNamespace(id=uuid.uuid4())
        )
    assert _status(report) == {"D2-1": "success", "D2-2": "unchanged"}
    assert imported == ["D2-1"]
    assert snapshot.await_args.args[1] == [uuid.UUID(_WP["D2-1"])], "未修改的表不建快照"


@pytest.mark.asyncio
async def test_deleted_file_is_missing_and_the_rest_continue(exported: bytes) -> None:
    report = await _dry_run(_rezip(exported, drop=_path("D2-2"), edit=_path("D2-1")))
    assert _status(report) == {"D2-1": "success", "D2-2": "missing"}


@pytest.mark.asyncio
async def test_crc_corruption_rejects_the_whole_package_before_any_work(exported: bytes) -> None:
    stored = _rezip(exported, stored=True)
    target = zipfile.ZipFile(io.BytesIO(stored)).read(_path("D2-1"))
    offset = stored.index(target) + len(target) // 2
    corrupted = stored[:offset] + bytes([stored[offset] ^ 0xFF]) + stored[offset + 1:]
    topology = AsyncMock(return_value=_topology())
    with patch(_PATCH_LIST_IMPORT, topology):
        report = await bulk_import_service.dry_run(AsyncMock(), _PROJECT, corrupted, "overwrite")
    assert [(s.sheet_code, s.status) for s in report.sheets] == [("__integrity__", "failed")]
    assert "损坏" in (report.sheets[0].reason or "")
    topology.assert_not_awaited()


@pytest.mark.asyncio
async def test_package_from_another_project_is_rejected_before_preflight(exported: bytes) -> None:
    preflight = AsyncMock()
    report = await _dry_run(_rezip(exported, edit=_path("D2-1")), project=str(uuid.uuid4()), preflight=preflight)
    assert [(s.sheet_code, s.status) for s in report.sheets] == [("__project__", "failed")]
    assert "其他项目" in (report.sheets[0].reason or "")
    preflight.assert_not_awaited()


@pytest.mark.asyncio
async def test_package_whose_workpapers_were_regenerated_is_rejected(exported: bytes) -> None:
    def _stale(manifest: dict) -> None:
        manifest["files"][0]["wp_id"] = str(uuid.uuid4())

    report = await _dry_run(_rezip(exported, edit=_path("D2-1"), manifest_patch=_stale))
    assert [(s.sheet_code, s.status) for s in report.sheets] == [("__project__", "failed")]
    assert "重新生成" in (report.sheets[0].reason or "")


def test_align_targets_the_current_project_topology() -> None:
    manifest_files = [{"sheet_code": "D2-1", "zip_path": "a.xlsx", "wp_id": "other", "api_prefix": "d2"}]
    plan = align(manifest_files, [{"sheet_code": "D2-1", "wp_id": "mine"}], ["a.xlsx"])
    assert plan.items[0].wp_id == "mine"
    assert plan.binding_conflicts == ["D2-1"]
    plan = align([{**manifest_files[0], "wp_id": ""}], [{"sheet_code": "D2-1", "wp_id": "mine"}], ["a.xlsx"])
    assert plan.items[0].wp_id == "mine" and plan.binding_conflicts == []


def test_unchanged_detection_across_three_package_generations() -> None:
    payload = _xlsx("A")
    raw, content = hashlib.sha256(payload).hexdigest(), xlsx_content_sha256(payload)
    assert is_unchanged({"sha256": raw, "content_sha256": content}, payload)
    assert is_unchanged({"sha256": raw}, payload), "12-24 之前的包：sha256 是原始字节摘要"
    assert is_unchanged({"sha256": content}, payload), "v1.0.678 的包：sha256 是语义哈希"
    edited = _xlsx("B")
    for entry in ({"sha256": raw, "content_sha256": content}, {"sha256": raw}, {"sha256": content}, {}):
        assert not is_unchanged(entry, edited), entry


def test_every_production_preflight_is_bound_to_a_route_project() -> None:
    """全仓 AST：每个 make_bulk_preflight(...) 调用都显式传 expected_project_id。"""
    app = Path(__file__).resolve().parents[2] / "app"
    calls = []
    for path in sorted(app.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "make_bulk_preflight":
                calls.append((path.name, node.lineno, {kw.arg for kw in node.keywords}))
    assert len(calls) >= 7, calls
    missing = [(name, line) for name, line, kws in calls if "expected_project_id" not in kws]
    assert missing == [], f"preflight 没绑定路由项目：{missing}"
