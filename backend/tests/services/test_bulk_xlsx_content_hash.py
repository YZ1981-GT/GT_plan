"""XLSX 增量基线哈希必须忽略容器时间与 Office 核心属性噪声。"""
from __future__ import annotations

import hashlib
import io
import zipfile

from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256


def _archive(*, core: bytes, sheet: bytes, reverse: bool, year: int) -> bytes:
    members = [
        ("[Content_Types].xml", b"<Types/>"),
        ("xl/workbook.xml", b"<workbook/>"),
        ("xl/worksheets/sheet1.xml", sheet),
        ("docProps/core.xml", core),
    ]
    if reverse:
        members.reverse()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members:
            info = zipfile.ZipInfo(name, date_time=(year, 1, 2, 3, 4, 6))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return output.getvalue()


def test_hash_ignores_zip_order_timestamp_and_core_properties():
    first = _archive(
        core=b"<created>2026-12-24T08:00:00Z</created>",
        sheet=b"<sheetData><v>100</v></sheetData>",
        reverse=False,
        year=2025,
    )
    second = _archive(
        core=b"<created>2026-12-24T09:00:00Z</created>",
        sheet=b"<sheetData><v>100</v></sheetData>",
        reverse=True,
        year=2026,
    )
    assert first != second
    assert xlsx_content_sha256(first) == xlsx_content_sha256(second)


def test_hash_changes_when_worksheet_content_changes():
    first = _archive(
        core=b"same",
        sheet=b"<sheetData><v>100</v></sheetData>",
        reverse=False,
        year=2026,
    )
    second = _archive(
        core=b"same",
        sheet=b"<sheetData><v>101</v></sheetData>",
        reverse=False,
        year=2026,
    )
    assert xlsx_content_sha256(first) != xlsx_content_sha256(second)


def test_non_xlsx_falls_back_to_raw_sha256():
    payload = b"not-an-xlsx"
    assert xlsx_content_sha256(payload) == hashlib.sha256(payload).hexdigest()
