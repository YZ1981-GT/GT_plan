# -*- coding: utf-8 -*-
"""SOE 附注 Word 模板的动态编号与存货样板表列宽。

spec note-deliverable-content-and-template-quality R2/R3。修复限定在 SOE 单体/合并；
上市模板只做可读与不含 `X、数据资源` 的阴性回归。
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from lxml import etree

BASE = Path(__file__).resolve().parents[2] / "data/audit_report_templates/disclosure_notes"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LONG = "尚未开发的土地储备"
TARGET_PCT = {
    7: [1050, 681, 681, 648, 642, 681, 617],
    8: [1000, 497, 598, 598, 598, 598, 598, 513],
}
TARGET_GRID = {
    7: [1810, 1176, 1176, 1119, 1107, 1176, 1055],
    8: [1724, 857, 1031, 1031, 1031, 1031, 1031, 883],
}


def _root(name: str):
    with zipfile.ZipFile(BASE / name) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(f"{W}t")).strip()


def _row_cells(tr):
    col = 0
    for tc in tr.findall(f"{W}tc"):
        tcpr = tc.find(f"{W}tcPr")
        span_el = tcpr.find(f"{W}gridSpan") if tcpr is not None else None
        span = int(span_el.get(f"{W}val") or 1) if span_el is not None else 1
        yield col, span, tc
        col += span


def test_all_four_templates_are_readable_and_have_no_literal_x_data_resource() -> None:
    for name in ("soe_standalone.docx", "soe_consolidated.docx", "listed_standalone.docx", "listed_consolidated.docx"):
        root = _root(name)
        assert "X、数据资源" not in _text(root), name


def test_soe_data_resource_title_uses_heading_automatic_numbering() -> None:
    for name in ("soe_standalone.docx", "soe_consolidated.docx"):
        root = _root(name)
        hits = []
        for p in root.iter(f"{W}p"):
            style = p.find(f"{W}pPr/{W}pStyle")
            if _text(p) == "数据资源" and style is not None and style.get(f"{W}val") == "4":
                hits.append(p)
        assert len(hits) == 1, (name, len(hits))
        p = hits[0]
        style = p.find(f"{W}pPr/{W}pStyle")
        assert style is not None and style.get(f"{W}val") == "4"
        assert p.find(f"{W}pPr/{W}numPr") is None, "显式 numId=0 会关闭标题样式自动编号"


def test_soe_inventory_sample_tables_have_fixed_effective_widths() -> None:
    for name in ("soe_standalone.docx", "soe_consolidated.docx"):
        root = _root(name)
        tables = [tbl for tbl in root.iter(f"{W}tbl") if LONG in _text(tbl)]
        assert len(tables) == 2, (name, len(tables))
        seen: set[int] = set()
        for tbl in tables:
            grid = tbl.find(f"{W}tblGrid")
            cols = grid.findall(f"{W}gridCol") if grid is not None else []
            n = len(cols)
            seen.add(n)
            assert [int(g.get(f"{W}w")) for g in cols] == TARGET_GRID[n]
            layout = tbl.find(f"{W}tblPr/{W}tblLayout")
            assert layout is not None and layout.get(f"{W}type") == "fixed"
            rows = tbl.findall(f"{W}tr")
            for tr in rows:
                for col, span, tc in _row_cells(tr):
                    tcw = tc.find(f"{W}tcPr/{W}tcW")
                    assert tcw is not None and tcw.get(f"{W}type") == "pct"
                    assert int(tcw.get(f"{W}w")) == sum(TARGET_PCT[n][col: col + span])
            # 两张宽表的数据金额用 7pt 原型；clone 写值保留该字号，表头与首列仍沿用原模板
            for tr in rows[2:]:
                for _col, _span, tc in list(_row_cells(tr))[1:]:
                    sizes = {int(sz.get(f"{W}val")) for sz in tc.iter(f"{W}sz")}
                    assert sizes == {14}, (name, n, sizes)
        assert seen == {7, 8}
