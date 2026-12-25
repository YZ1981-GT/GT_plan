# -*- coding: utf-8 -*-
"""底稿批量导出（数据模式）附带的附注走统一排版模式（spec note-word-export-entry-unification R5）。

替身沿用 ``test_bulk_export_usability``：manifest 与逐 Tab 导出换成定值，报表 / 试算表换成必定成功的替身。
本文件只换附注导出器，看三件事：模式与交付口径；导出提醒进包并登记进 README；附注失败时 README 写明
原因、其他文件照常导出。
"""
from __future__ import annotations

import io
import uuid
import zipfile
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.services.bulk_tab.bulk_export_extras import NOTE_WARNINGS_PATH
from app.services.bulk_tab.bulk_export_service import export
from app.services.note_export_mode import NoteTemplateMissingError, template_missing_message
from app.services.note_word_exporter import NoteExportMeta
from tests.services.test_bulk_export_usability import (
    _entry,
    _manifest,
    _quiet_db,
    _SpyReportExporter,
    _SpyTrialBalance,
    _world,
)

NOTE_DOCX = "_附注/财务报表附注.docx"
OTHER_FILES = ("_报表/财务报表.xlsx", "_试算表/试算平衡表.xlsx", "_底稿目录.xlsx", "manifest.json")
WARNINGS = [
    "以下报表项目有余额，但附注没有表格数据：使用权资产。",
    "以下各章没有可出具的内容，交付件只保留章标题：税项。",
]


def _note_exporter(outcome: list[str] | BaseException):
    """附注导出器替身：``outcome`` 为提醒列表时成功，为异常实例时抛出；调用参数记在 ``calls``。"""

    class _Note:
        calls: list[dict] = []

        def __init__(self, _db):  # noqa: ANN001
            pass

        async def export_with_meta(self, **kw):  # noqa: ANN003, ANN201
            type(self).calls.append(kw)
            if isinstance(outcome, BaseException):
                raise outcome
            return io.BytesIO(b"docx-bytes"), NoteExportMeta(delivery_warnings=list(outcome))

    return _Note


@contextmanager
def _exporters(note_cls):
    _SpyReportExporter.calls = []
    _SpyTrialBalance.calls = []
    with patch("app.services.report_excel_exporter.ReportExcelExporter", _SpyReportExporter), \
            patch("app.services.note_word_exporter.NoteWordExporter", note_cls), \
            patch("app.services.trial_balance_service.TrialBalanceService", _SpyTrialBalance):
        yield


async def _run(note_cls) -> tuple[dict[str, bytes], str]:
    manifest = _manifest(files=[_entry("D2-1")], mode="data")
    with _world(manifest), _exporters(note_cls):
        result = await export(db=_quiet_db(), project_id=uuid.uuid4(), cycles=["D"], mode="data")
    with zipfile.ZipFile(result) as zf:
        files = {name: zf.read(name) for name in zf.namelist()}
    return files, files["README.txt"].decode("utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize(("switch", "mode"), [(True, "template"), (False, "programmatic")])
async def test_note_follows_the_unified_mode_with_delivery_flags(monkeypatch, switch, mode):
    """模式跟统一判定走（开关两态各一例，写死任一种都会有一例红）；交付口径与交付中心一致。"""
    monkeypatch.setattr(settings, "USE_TEMPLATE_FILL_SERVICE", switch)
    note = _note_exporter([])
    files, readme = await _run(note)

    (kw,) = note.calls
    assert kw["mode"] == mode and kw["flatten_formulas"] is True
    # db.get 回 None（项目未取到）⇒ 按国企单体，与交付中心的归一规则相同
    assert kw["template_type"] == "soe" and kw["report_scope"] == "standalone"
    assert NOTE_DOCX in files
    # 没有提醒 ⇒ 不写提醒文件，README 也不提它
    assert NOTE_WARNINGS_PATH not in files and NOTE_WARNINGS_PATH not in readme
    assert "本次未附带附注" not in readme


@pytest.mark.asyncio
async def test_warnings_file_goes_into_the_package_and_readme():
    files, readme = await _run(_note_exporter(WARNINGS))

    text = files[NOTE_WARNINGS_PATH].decode("utf-8")
    assert [line[2:] for line in text.splitlines() if line.startswith("- ")] == WARNINGS
    assert f"{NOTE_WARNINGS_PATH} — 附注导出提醒（未导出的章节等）" in readme
    assert NOTE_DOCX in files


@pytest.mark.asyncio
async def test_missing_template_is_explained_in_readme_and_other_files_still_export():
    """模板缺失（D2=A）：不出附注文件，README 写明哪套模板缺失；其他文件照常导出。"""
    error = NoteTemplateMissingError(template_missing_message("soe_standalone"))
    files, readme = await _run(_note_exporter(error))

    assert NOTE_DOCX not in files and NOTE_WARNINGS_PATH not in files
    assert f"本次未附带附注：{template_missing_message('soe_standalone')}" in readme
    for path in OTHER_FILES:
        assert path in files, path


@pytest.mark.asyncio
async def test_other_note_errors_give_a_chinese_reason_without_internals():
    """其他异常：README 给通用中文原因，不夹带异常原文（可能含英文与服务器路径）。"""
    files, readme = await _run(_note_exporter(RuntimeError("boom at /srv/app/notes.py")))

    assert NOTE_DOCX not in files
    line = next(row for row in readme.splitlines() if "本次未附带附注：" in row)
    assert "生成附注时出错（RuntimeError）" in line
    assert "boom" not in readme and "/srv/" not in readme
    for path in OTHER_FILES:
        assert path in files, path
