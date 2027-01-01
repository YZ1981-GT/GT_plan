"""无分段符的页眉页脚：不告警，文字留在居中段，保存后还在。"""

from __future__ import annotations

import re
import warnings
import zipfile
from html import unescape
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet import header_footer as header_footer

from app.core.openpyxl_header_footer import install_openpyxl_header_footer


def _xlsx_with_raw_footer(footer: str) -> bytes:
    wb = Workbook()
    wb.active.oddHeader.center.text = "&P/&N"
    wb.active.oddFooter.center.text = "MARKER"
    raw = BytesIO()
    wb.save(raw)
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(raw.getvalue())) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                escaped = footer.replace("&", "&amp;")
                text, count = re.subn(
                    r"(<oddFooter[^>]*>).*?(</oddFooter>)",
                    lambda match, body=escaped: match.group(1) + body + match.group(2),
                    text,
                    count=1,
                    flags=re.DOTALL,
                )
                assert count == 1
                data = text.encode("utf-8")
            dst.writestr(info, data)
    return out.getvalue()


def test_sectioned_header_still_uses_openpyxl_split() -> None:
    install_openpyxl_header_footer()
    parts = header_footer._split_string("&Lleft&Cmid&Rright")
    assert parts == {"left": "left", "center": "mid", "right": "right"}


def test_unsectioned_footer_is_centered_without_warning() -> None:
    install_openpyxl_header_footer()
    footer = "第 &P 页，共 &N 页"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        wb = load_workbook(BytesIO(_xlsx_with_raw_footer(footer)))
    assert not [item for item in caught if "header or footer" in str(item.message)]
    ws = wb.active
    assert ws.oddHeader.center.text == "&P/&N"
    assert ws.oddFooter.center.text == footer
    assert ws.oddFooter.left.text is None
    assert ws.oddFooter.right.text is None

    saved = BytesIO()
    wb.save(saved)
    xml = zipfile.ZipFile(saved).read("xl/worksheets/sheet1.xml").decode("utf-8")
    footer_xml = re.search(r"<oddFooter[^>]*>(.*?)</oddFooter>", xml).group(1)
    assert unescape(footer_xml) == "&C" + footer


def test_plain_page_footer_is_kept() -> None:
    install_openpyxl_header_footer()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        parts = header_footer._split_string("Page &P")
    assert parts == {"left": None, "center": "Page &P", "right": None}
    assert not [item for item in caught if "header or footer" in str(item.message)]
