"""租赁负债三行没有真实金额时，用测试金额核对模板落格。"""
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn

from app.services.note_export_table_merge import merge_export_tables
from app.services.note_template_table_look import render_cloned_table

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TEMPLATE = Path(__file__).resolve().parents[2] / "data" / "audit_report_templates" / "disclosure_notes" / "soe_standalone.docx"


def _texts(el) -> str:
    return "".join(node.text or "" for node in el.iter(qn("w:t"))).strip()


def _rows(tbl):
    return tbl.findall(qn("w:tr"))


def _cells(tr) -> list[str]:
    return [_texts(tc) for tc in tr.findall(qn("w:tc"))]


def test_lease_component_rows_keep_test_amounts_on_the_template():
    """七个真实项目的付款额、未确认融资费用、一年内到期都没有数。填测试金额后应落在对应行。"""
    if not TEMPLATE.is_file():
        pytest.skip("真实附注模板缺失")
    doc = Document(str(TEMPLATE))
    sample = next(
        (tbl for tbl in doc.element.body.iter(f"{W}tbl") if "租赁付款额" in _texts(tbl) and "租赁负债净额" in _texts(tbl)),
        None,
    )
    assert sample is not None
    rows = [
        {"label": "租赁付款额", "values": [111.11, 11.1]},
        {"label": "减：未确认的融资费用", "values": [222.22, 22.2]},
        {"label": "重分类至一年内到期的非流动负债", "values": [333.33, 33.3]},
        {"label": "……", "values": [444.44, 44.4]},
        {"label": "租赁负债净额", "values": [444.44, 44.4]},
    ]
    stored = {"name": "租赁负债", "headers": ["项目", "期末余额", "期初余额"], "rows": rows}
    projected = {"name": "租赁负债", "headers": ["项目", "期末余额", "期初余额"], "rows": [
        {"label": "租赁负债净额", "values": [0, 0]},
        {"label": "租赁负债净额", "values": [444.44, 44.4]},
    ]}
    merged = merge_export_tables({"_source": "workpaper", "_tables": [stored]}, [projected])
    cloned = render_cloned_table(sample, merged[0])
    assert cloned is not None
    got = {_cells(tr)[0]: _cells(tr)[1:] for tr in _rows(cloned) if _cells(tr) and _cells(tr)[0]}
    assert got["租赁付款额"] == ["111.11", "11.10"]
    assert got["减：未确认的融资费用"] == ["222.22", "22.20"]
    assert got["重分类至一年内到期的非流动负债"] == ["333.33", "33.30"]
    assert got["……"] == ["", ""]
    assert got["租赁负债净额"] == ["444.44", "44.40"]
