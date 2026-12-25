# -*- coding: utf-8 -*-
"""组合导出包里的附注走统一排版模式（spec note-word-export-entry-unification R4）。

替身沿用 ``test_export_package_fail_closed``（一致性门禁恒通过、最小 AsyncSession），本文件只看附注：
模式与交付口径、导出提醒文件与 manifest 字段、模板缺失时整包失败。
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.services.export_package_service import ExportPackageBuildError, ExportPackageService
from app.services.note_export_mode import (
    NoteTemplateMissingError,
    resolve_note_export_mode,
    template_missing_message,
)
from app.services.note_word_exporter import NoteExportMeta
from tests.test_export_package_fail_closed import _FakeDb, _FakeProject, _gate_ok


def _ok_excel_cls():
    class _OkExcel:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export(self, **_kw):  # noqa: ANN003
            return BytesIO(b"xlsx-bytes-real")

    return _OkExcel


@pytest.mark.anyio
async def test_note_warnings_go_into_package_file_and_manifest():
    """组合包里的附注按统一模式生成；导出提醒写进 `_附注导出提醒.txt`，manifest 附注条目带同一份提醒。"""
    project = _FakeProject()
    db = _FakeDb(project)
    _Gate, _decision = _gate_ok()
    warnings = ["以下报表项目有余额，但附注没有表格数据：使用权资产。", "以下各章没有可出具的内容，交付件只保留章标题：税项。"]
    seen: dict = {}

    class _WarnWord:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export_with_meta(self, **kw):  # noqa: ANN003
            seen.update(kw)
            return BytesIO(b"docx-bytes-real"), NoteExportMeta(delivery_warnings=warnings)

    snapshot = json.dumps({"unit": "yuan", "divisor": 1, "_digest": "b" * 64, "_project_id": str(project.id)})
    with (
        patch("app.services.consistency_gate.ConsistencyGate", _Gate),
        patch("app.services.consistency_gate.gate_decision", _decision),
        patch("app.services.report_excel_exporter.ReportExcelExporter", _ok_excel_cls()),
        patch("app.services.note_word_exporter.NoteWordExporter", _WarnWord),
        patch(
            "app.services.export_policy_snapshot.resolve_policy_snapshot_for_project",
            AsyncMock(return_value=snapshot),
        ),
    ):
        output = await ExportPackageService(db).export_package(project_id=project.id, year=2025)

    assert seen["mode"] == resolve_note_export_mode() and seen["flatten_formulas"] is True
    with zipfile.ZipFile(output) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        text = zf.read("_附注导出提醒.txt").decode("utf-8")
        zip_names = set(zf.namelist()) - {"manifest.json"}
    assert [line[2:] for line in text.splitlines() if line.startswith("- ")] == warnings
    notes = next(e for e in manifest["files"] if e["type"] == "notes_to_financial_statements")
    assert notes["delivery_warnings"] == warnings
    reminder = next(e for e in manifest["files"] if e["type"] == "note_delivery_warnings")
    assert reminder["filename"] == "_附注导出提醒.txt"
    assert reminder["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert reminder["classification"] == "metadata"
    assert {e["filename"] for e in manifest["files"]} == zip_names


@pytest.mark.anyio
async def test_no_note_warnings_means_no_extra_file():
    project = _FakeProject()
    db = _FakeDb(project)
    _Gate, _decision = _gate_ok()

    class _QuietWord:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export_with_meta(self, **_kw):  # noqa: ANN003
            return BytesIO(b"docx-bytes-real"), NoteExportMeta()

    snapshot = json.dumps({"unit": "yuan", "divisor": 1, "_digest": "c" * 64, "_project_id": str(project.id)})
    with (
        patch("app.services.consistency_gate.ConsistencyGate", _Gate),
        patch("app.services.consistency_gate.gate_decision", _decision),
        patch("app.services.report_excel_exporter.ReportExcelExporter", _ok_excel_cls()),
        patch("app.services.note_word_exporter.NoteWordExporter", _QuietWord),
        patch(
            "app.services.export_policy_snapshot.resolve_policy_snapshot_for_project",
            AsyncMock(return_value=snapshot),
        ),
    ):
        output = await ExportPackageService(db).export_package(project_id=project.id, year=2025)

    with zipfile.ZipFile(output) as zf:
        assert "_附注导出提醒.txt" not in zf.namelist()
        manifest = json.loads(zf.read("manifest.json"))
    notes = next(e for e in manifest["files"] if e["type"] == "notes_to_financial_statements")
    assert "delivery_warnings" not in notes


@pytest.mark.anyio
async def test_force_export_warning_file_has_integrity_metadata():
    project = _FakeProject()
    db = _FakeDb(project)

    class _Result:
        overall = "warning"
        has_blocking_failures = True
        checks = [SimpleNamespace(
            passed=False, check_name="测试勾稽", details="差异 100.00", severity="warning",
        )]

    class _Gate:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def run_all_checks(self, *_args):  # noqa: ANN002
            return _Result()

    class _Decision:
        blocks = False
        summary = "只提示"

    class _QuietWord:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export_with_meta(self, **_kw):  # noqa: ANN003
            return BytesIO(b"docx-bytes-real"), NoteExportMeta()

    snapshot = json.dumps({"unit": "yuan", "divisor": 1, "_digest": "d" * 64})
    with (
        patch("app.services.consistency_gate.ConsistencyGate", _Gate),
        patch("app.services.consistency_gate.gate_decision", lambda *_a, **_k: _Decision()),
        patch("app.services.report_excel_exporter.ReportExcelExporter", _ok_excel_cls()),
        patch("app.services.note_word_exporter.NoteWordExporter", _QuietWord),
        patch("app.services.export_policy_snapshot.resolve_policy_snapshot_for_project", AsyncMock(return_value=snapshot)),
    ):
        output = await ExportPackageService(db).export_package(project_id=project.id, year=2025, force_export=True)

    with zipfile.ZipFile(output) as zf:
        payload = zf.read("_warnings.txt")
        manifest = json.loads(zf.read("manifest.json"))
    warning = next(entry for entry in manifest["files"] if entry["filename"] == "_warnings.txt")
    assert warning["sha256"] == hashlib.sha256(payload).hexdigest()
    assert warning["classification"] == "metadata"


@pytest.mark.anyio
async def test_missing_note_template_fails_the_package_without_server_path():
    """模板缺失（D2=A）⇒ 整包失败；错误中文、只说哪套模板，不暴露服务器路径。"""
    project = _FakeProject()
    db = _FakeDb(project)
    _Gate, _decision = _gate_ok()

    class _MissingTemplateWord:
        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export_with_meta(self, **_kw):  # noqa: ANN003
            raise NoteTemplateMissingError(template_missing_message("soe_standalone"))

    with (
        patch("app.services.consistency_gate.ConsistencyGate", _Gate),
        patch("app.services.consistency_gate.gate_decision", _decision),
        patch("app.services.report_excel_exporter.ReportExcelExporter", _ok_excel_cls()),
        patch("app.services.note_word_exporter.NoteWordExporter", _MissingTemplateWord),
    ):
        with pytest.raises(ExportPackageBuildError) as exc:
            await ExportPackageService(db).export_package(project_id=project.id, year=2025)
    message = str(exc.value)
    assert "组合包未生成" in message and "国企单体附注模板" in message and ".docx" not in message
