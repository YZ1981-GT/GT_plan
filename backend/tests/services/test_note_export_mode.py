# -*- coding: utf-8 -*-
"""附注 Word 导出模式判定、模板缺失错误与导出提醒编码（spec note-word-export-entry-unification R1 / R2.5 / R3.3）。"""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.services.note_export_mode import (
    WARNINGS_HEADER,
    WARNINGS_HEADER_MAX_CHARS,
    NoteTemplateMissingError,
    decode_export_warnings,
    encode_export_warnings,
    resolve_note_export_mode,
    template_missing_message,
    warnings_headers,
    warnings_text,
)


# ─── R1 模式判定 ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("flag, expected", [(True, "template"), (False, "programmatic")])
@pytest.mark.parametrize("explicit", [None, ""])
def test_unspecified_mode_follows_the_switch(monkeypatch, flag, expected, explicit):
    monkeypatch.setattr(settings, "USE_TEMPLATE_FILL_SERVICE", flag)
    assert resolve_note_export_mode(explicit) == expected


@pytest.mark.parametrize("flag", [True, False])
@pytest.mark.parametrize("explicit", ["template", "programmatic"])
def test_explicit_mode_wins_over_the_switch(monkeypatch, flag, explicit):
    monkeypatch.setattr(settings, "USE_TEMPLATE_FILL_SERVICE", flag)
    assert resolve_note_export_mode(explicit) == explicit


@pytest.mark.parametrize("explicit", ["Template", "html", "auto", " template"])
def test_unknown_mode_is_rejected_in_chinese(explicit):
    with pytest.raises(ValueError) as info:
        resolve_note_export_mode(explicit)
    assert "只能是 template 或 programmatic" in str(info.value)


# ─── R2.5 模板缺失 ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "variant, label",
    [("soe_standalone", "国企单体"), ("soe_consolidated", "国企合并"),
     ("listed_standalone", "上市单体"), ("listed_consolidated", "上市合并")],
)
def test_template_missing_message_names_the_variant_in_chinese(variant, label):
    message = template_missing_message(variant)
    assert f"（{label}附注模板）" in message and "未生成文件" in message


def test_template_missing_error_keeps_file_not_found_semantics():
    assert issubclass(NoteTemplateMissingError, FileNotFoundError)


@pytest.mark.asyncio
async def test_missing_template_error_hides_the_server_path(monkeypatch, caplog):
    """模板缺失时用户看到的消息不含服务器路径；路径只进日志（便于运维定位）。"""
    from app.services import note_word_exporter as nwe

    secret = Path("D:/srv/secret-dir/soe_standalone.docx")
    entry = SimpleNamespace(exists=False, abs_path=secret)
    monkeypatch.setattr(
        nwe, "get_template_manifest_loader",
        lambda: SimpleNamespace(resolve_disclosure_notes=lambda *_a: entry),
    )
    with caplog.at_level(logging.ERROR, logger=nwe.logger.name):
        with pytest.raises(NoteTemplateMissingError) as info:
            await nwe.NoteWordExporter(db=None).export_with_meta(  # type: ignore[arg-type]
                uuid4(), 2025, template_type="soe", report_scope="standalone", mode="template",
            )
    message = str(info.value)
    assert "国企单体附注模板" in message
    assert "secret-dir" not in message and ".docx" not in message
    assert "secret-dir" in caplog.text


# ─── R3.3 导出提醒编码 ────────────────────────────────────────────────────────

_WARNINGS = [
    "以下章节库内有内容，但附注模板里没有对应位置，未导出：八、94 一般风险准备。",
    "以下报表项目有余额，但附注没有表格数据：使用权资产。",
    "以下各章没有可出具的内容，交付件只保留章标题：税项、资产负债表日后事项。",
]


def test_no_warnings_means_no_header():
    assert encode_export_warnings([]) is None
    assert encode_export_warnings(None) is None
    assert encode_export_warnings(["", "   "]) is None
    assert warnings_headers([]) == {}


def test_round_trip_keeps_chinese_and_order():
    encoded = encode_export_warnings(_WARNINGS)
    assert encoded is not None and encoded.isascii() and "=" not in encoded
    assert decode_export_warnings(encoded) == (_WARNINGS, 0)
    assert warnings_headers(_WARNINGS) == {WARNINGS_HEADER: encoded}


def test_blank_items_are_dropped_and_items_trimmed():
    assert decode_export_warnings(encode_export_warnings(["  甲  ", "", "乙"])) == (["甲", "乙"], 0)


def test_long_lists_are_truncated_from_the_end_and_counted():
    many = [f"第 {i} 条：以下章节报表余额为 0 且没有表格数据，未导出：八、{i} 某某科目。" for i in range(60)]
    encoded = encode_export_warnings(many)
    assert encoded is not None and len(encoded) <= WARNINGS_HEADER_MAX_CHARS
    items, omitted = decode_export_warnings(encoded)
    assert items == many[: len(items)] and len(items) + omitted == len(many)
    assert omitted > 0


def test_a_single_oversized_item_still_yields_a_valid_header():
    encoded = encode_export_warnings(["很长" * 2000])
    assert encoded is not None and len(encoded) <= WARNINGS_HEADER_MAX_CHARS
    assert decode_export_warnings(encoded) == ([], 1)


def test_warnings_text_for_package_files():
    assert warnings_text([]) is None
    text = warnings_text(_WARNINGS)
    assert text is not None
    lines = text.splitlines()
    assert lines[0] == "附注导出提醒（不影响本次导出）"
    assert [line[2:] for line in lines if line.startswith("- ")] == _WARNINGS
