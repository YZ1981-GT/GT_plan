"""附注 Word 模板模式：数据行样板、列按含义对位、续表表位、节外表、编号级别、空分节（spec note-word-template-fidelity）。

夹具都是合成文档（不连库）；模板守卫读 ``backend/data/audit_report_templates/disclosure_notes`` 下 4 套真实模板。
2027-01-01 七个单体项目导出实测的缺陷见 spec requirements.md 背景表。
"""
from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from app.services import note_template_block_fill as tbf
from app.services import note_template_table_look as tl
from app.services.note_template_column_plan import plan_columns, split_compound_header_paths
from app.services.note_template_docx_base import _transfer_restarts
from app.services.word_doc_utils import scan_section_blocks

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TEMPLATES = Path(__file__).resolve().parents[2] / "data" / "audit_report_templates" / "disclosure_notes"


# ── 夹具 ─────────────────────────────────────────────────────────────────────


def _mark_header(tr) -> None:
    tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))


def _border(cell, side: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    borders = tcpr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tcpr.append(borders)
    el = OxmlElement(f"w:{side}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), "4")
    borders.append(el)


def _bold_blue(tc) -> None:
    for r in tc._tc.iter(qn("w:r")):
        rpr = r.get_or_add_rPr()
        rpr.append(OxmlElement("w:b"))
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "0000FF")
        rpr.append(color)


def _flat(doc, headers: list[str], labels: list[str]):
    """一行表头 + 按 ``labels`` 的数据行（首列写标签、其余写 0.00）。"""
    t = doc.add_table(rows=1 + len(labels), cols=len(headers))
    for i, h in enumerate(headers):
        t.cell(0, i).text = h
    _mark_header(t.rows[0]._tr)
    for r, lab in enumerate(labels):
        t.cell(r + 1, 0).text = lab
        for c in range(1, len(headers)):
            t.cell(r + 1, c).text = "0.00"
    return t


def _two_level(doc, first: str, groups: list[str], leaves: list[str], labels: list[str]):
    """两行表头：首列纵向合并，每个分组横跨 ``len(leaves)`` 列；第二行是叶子列名。"""
    width = 1 + len(groups) * len(leaves)
    t = doc.add_table(rows=2 + len(labels), cols=width)
    t.cell(0, 0).merge(t.cell(1, 0)).text = first
    for g, name in enumerate(groups):
        start = 1 + g * len(leaves)
        cell = t.cell(0, start)
        if len(leaves) > 1:
            cell = cell.merge(t.cell(0, start + len(leaves) - 1))
        cell.text = name
        for k, leaf in enumerate(leaves):
            t.cell(1, start + k).text = leaf
    _mark_header(t.rows[0]._tr)
    _mark_header(t.rows[1]._tr)
    for r, lab in enumerate(labels):
        t.cell(2 + r, 0).text = lab
    return t


def _texts(el) -> str:
    return "".join(x.text or "" for x in el.iter(qn("w:t"))).strip()


def _rows(tbl):
    return tbl.findall(qn("w:tr"))


def _cell_texts(tr) -> list[str]:
    return [_texts(tc) for tc in tr.findall(qn("w:tc"))]


def _run_props(tr, tag: str) -> list:
    """行内文字 run 的 rPr 子元素（段落标记的 rPr 不显示文字，不算）。"""
    return [el for r in tr.iter(qn("w:r")) for el in r.findall(f"{qn('w:rPr')}/{qn(tag)}")]


def _is_bold(tr) -> bool:
    return any((b.get(qn("w:val")) or "true") not in ("0", "false") for b in _run_props(tr, "w:b"))


def _colors(tr) -> set[str]:
    return {c.get(qn("w:val")) for c in _run_props(tr, "w:color")}


def _has(tr, side: str) -> bool:
    return any(tc.find(f"{qn('w:tcPr')}/{qn('w:tcBorders')}/{qn('w:' + side)}") is not None
               for tc in tr.findall(qn("w:tc")))


def _lib(headers, rows, groups=None, name="表"):
    d = {"name": name, "headers": list(headers), "rows": rows}
    if groups is not None:
        d["_column_groups"] = groups
    return d


class _Exporter:
    def __new__(cls):
        from app.services.note_word_exporter import NoteWordExporter

        return NoteWordExporter(db=None)


def _note(code, title, tables):
    return SimpleNamespace(note_section=code, section_title=title, text_content="",
                           table_data={"_tables": tables}, source_template=None,
                           is_deleted=False, status=None, is_empty=False)


def _rebuild(doc, code, note):
    tbf.absorb_trailing_content(doc)
    blocks = {b.section_code: b for b in scan_section_blocks(doc)}
    return tbf.rebuild_block(doc, blocks[code], note, exporter=_Exporter())


def _block_elements(doc, code):
    b = next(x for x in scan_section_blocks(doc) if x.section_code == code)
    return b.elements[1:-1]


# ── R1 数据行样板 ─────────────────────────────────────────────────────────────


def _top5_sample(doc):
    """真实模板「按欠款方归集的期末余额前五名」的版式：三条空白数据行（首行上框线、末行下框线）+ 加粗蓝字的合计行。"""
    t = _flat(doc, ["债务人名称", "账面余额"], ["", "", "", "合  计"])
    _border(t.cell(1, 0), "top")
    _border(t.cell(3, 0), "bottom")
    total = t.cell(4, 0)
    _border(total, "top")
    _border(total, "bottom")
    _bold_blue(total)
    _bold_blue(t.cell(4, 1))
    return t._tbl


def test_unmatched_rows_use_plain_rows_with_first_and_last_rules_only():
    doc = Document()
    sample = _top5_sample(doc)
    lib = _lib(["债务人名称", "账面余额"],
               [{"label": f"客户{i}", "values": [float(i)]} for i in range(1, 6)] + [{"label": "合 计", "values": [15.0]}])
    out = tl.render_cloned_table(sample, lib, header_rows=1)
    data = _rows(out)[1:]
    assert [_cell_texts(tr)[0] for tr in data] == ["客户1", "客户2", "客户3", "客户4", "客户5", "合 计"]
    assert not any(_is_bold(tr) for tr in data[:5]) and _is_bold(data[5])  # 只有合计行加粗
    assert all(not _colors(tr) - {None} for tr in data)  # 批注蓝色去掉（合计行也不带）
    assert _has(data[0], "top") and not any(_has(tr, "top") for tr in data[1:5])
    assert _has(data[4], "bottom") and not any(_has(tr, "bottom") for tr in data[:4])


def test_middle_rows_drop_rules_when_sample_has_no_neutral_row():
    """样例表只有两条数据行（上框线行、下框线行）：中间行照首行克隆但去掉上框线，只有末行保留下框线。"""
    doc = Document()
    t = _flat(doc, ["项目", "金额"], ["", "", "合  计"])
    _border(t.cell(1, 0), "top")
    _border(t.cell(2, 0), "bottom")
    lib = _lib(["项目", "金额"], [{"label": f"行{i}", "values": [1.0]} for i in range(4)] + [{"label": "合计", "values": [4.0]}])
    data = _rows(tl.render_cloned_table(t._tbl, lib, header_rows=1))[1:]
    assert [_has(tr, "top") for tr in data[:4]] == [True, False, False, False]
    assert [_has(tr, "bottom") for tr in data[:4]] == [False, False, False, True]


def test_only_total_rows_in_sample_clone_without_bold():
    doc = Document()
    t = _flat(doc, ["项目", "金额"], ["合计"])
    _bold_blue(t.cell(1, 0))
    lib = _lib(["项目", "金额"], [{"label": "房屋", "values": [1.0]}, {"label": "合计", "values": [1.0]}])
    data = _rows(tl.render_cloned_table(t._tbl, lib, header_rows=1))[1:]
    assert not _is_bold(data[0]) and _is_bold(data[1])


def test_repeated_labels_follow_template_order():
    """分组表里同名行出现多次（原价 / 累计摊销下都有「土地使用权」）：依次对位，不是都取第一处。"""
    doc = Document()
    t = _flat(doc, ["项目", "期末余额"], ["一、原价合计", "土地使用权", "二、累计摊销合计", "土地使用权"])
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "ABCDEF")
    t.cell(4, 0)._tc.get_or_add_tcPr().append(shd)  # 标记第二处「土地使用权」
    lib = _lib(["项目", "期末余额"], [{"label": x, "values": [1.0]} for x in
                                      ["一、原价合计", "土地使用权", "二、累计摊销合计", "土地使用权"]])
    data = _rows(tl.render_cloned_table(t._tbl, lib, header_rows=1))[1:]
    assert data[1].find(f".//{W}shd") is None and data[3].find(f".//{W}shd") is not None


# ── R3 列按含义对位 ───────────────────────────────────────────────────────────


def test_swapped_columns_are_reordered_by_meaning():
    """递延所得税：库内「递延所得税资产/负债」在「可抵扣/应纳税暂时性差异」之前，模板相反。"""
    doc = Document()
    sample = _two_level(doc, "项目", ["期末余额", "期初余额"],
                        ["可抵扣/应纳税暂时性差异", "递延所得税资产/负债"], ["资产减值准备"])._tbl
    lib = _lib(["项目", "递延所得税资产/负债", "可抵扣/应纳税暂时性差异", "递延所得税资产/负债", "可抵扣/应纳税暂时性差异"],
               [{"label": "资产减值准备", "values": [13.75, 91.7, 10.0, 66.0]}],
               groups=[{"group": "期末余额", "start": 1, "span": 2}, {"group": "期初余额", "start": 3, "span": 2}])
    assert plan_columns(sample, lib).mode == "permutation"
    data = _rows(tl.render_cloned_table(sample, lib, header_rows=2))[2]
    assert _cell_texts(data) == ["资产减值准备", "91.70", "13.75", "66.00", "10.00"]


def test_extra_empty_columns_are_dropped_and_periods_follow_the_template():
    """应交税费：库内 期初 / 本期应交 / 本期已交 / 期末，模板只有 期末 / 期初；本期应交、已交无数 ⇒ 套模板表头。"""
    doc = Document()
    sample = _flat(doc, ["项目", "期末余额", "期初余额"], ["增值税", "合计"])._tbl
    lib = _lib(["项目", "期初余额", "本期应交", "本期已交", "期末余额"],
               [{"label": "增值税", "values": [100.0, None, 0, 200.0]}, {"label": "合计", "values": [100.0, None, 0, 200.0]}])
    plan = plan_columns(sample, lib)
    assert plan.mode == "projected" and set(plan.dropped) == {"本期应交", "本期已交"}
    data = _rows(tl.render_cloned_table(sample, lib, header_rows=1))[1]
    assert _cell_texts(data) == ["增值税", "200.00", "100.00"]


def test_extra_column_with_values_keeps_platform_layout():
    doc = Document()
    sample = _flat(doc, ["项目", "期末余额", "期初余额"], ["增值税"])._tbl
    lib = _lib(["项目", "期初余额", "本期应交", "本期已交", "期末余额"],
               [{"label": "增值税", "values": [100.0, 5.0, None, 105.0]}])
    plan = plan_columns(sample, lib)
    assert plan.mode == "lossy" and plan.lost == ("本期应交",)
    assert tl.render_cloned_table(sample, lib, header_rows=1) is None


def test_template_only_text_column_is_left_blank():
    doc = Document()
    sample = _flat(doc, ["项目", "本期发生额", "上期发生额", "是否为政府补助"], ["补助"])._tbl
    lib = _lib(["项目", "本期发生额", "上期发生额"], [{"label": "稳岗补贴", "values": [3.0, 4.0]}])
    assert plan_columns(sample, lib).mode == "projected"
    assert _cell_texts(_rows(tl.render_cloned_table(sample, lib, header_rows=1))[1]) == ["稳岗补贴", "3.00", "4.00", ""]


def test_balance_measure_columns_map_onto_plain_template_columns():
    """预付款项：模板「期末数 / 金额」对上库内「期末数 / 账面余额-金额」；库内坏账准备列无数，不导出。"""
    doc = Document()
    sample = _two_level(doc, "账龄", ["期末数", "期初数"], ["金额", "比例（%）"], ["1年以内"])._tbl
    lib = _lib(["账龄", "账面余额-金额", "账面余额-比例（%）", "坏账准备", "账面余额-金额", "账面余额-比例（%）", "坏账准备"],
               [{"label": "1年以内", "values": [45.0, 100.0, None, 52.0, 100.0, None]}],
               groups=[{"group": "期末数", "start": 1, "span": 3}, {"group": "期初数", "start": 4, "span": 3}])
    assert plan_columns(sample, lib).mode == "projected"
    assert _cell_texts(_rows(tl.render_cloned_table(sample, lib, header_rows=2))[2]) == [
        "1年以内", "45.00", "100.00", "52.00", "100.00"]


def test_same_column_count_without_semantic_match_keeps_position():
    doc = Document()
    sample = _flat(doc, ["坏账准备", "第一阶段", "第二阶段"], ["期初余额"])._tbl
    lib = _lib(["坏账准备", "未来12个月预期信用损失", "整个存续期预期信用损失"], [{"label": "期初余额", "values": [1.0, 2.0]}])
    assert plan_columns(sample, lib).mode == "identity"
    assert _cell_texts(_rows(tl.render_cloned_table(sample, lib, header_rows=1))[1]) == ["期初余额", "1.00", "2.00"]


def test_reordered_columns_use_the_source_column_kind():
    """度量目录与表头等长（第 0 项是标签列）。列对调后，金额列仍按单位折算，比例列不折算。"""
    doc = Document()
    sample = _two_level(doc, "项目", ["期末余额", "期初余额"],
                        ["可抵扣/应纳税暂时性差异", "递延所得税资产/负债"], ["资产减值准备"])._tbl
    lib = _lib(["项目", "递延所得税资产/负债", "可抵扣/应纳税暂时性差异",
                "递延所得税资产/负债", "可抵扣/应纳税暂时性差异"],
               [{"label": "资产减值准备", "values": [137500.0, 91.7, 100000.0, 66.0]}],
               groups=[{"group": "期末余额", "start": 1, "span": 2}, {"group": "期初余额", "start": 3, "span": 2}])
    region = SimpleNamespace(divisor=10000)
    kinds = ["text", "amount", "ratio", "amount", "ratio"]
    scales = [None, None, "percent_points", None, "percent_points"]
    out = tl.render_cloned_table(sample, lib, header_rows=2, unit_region=region,
                                 column_kinds=kinds, column_ratio_scales=scales)
    assert _cell_texts(_rows(out)[2]) == ["资产减值准备", "91.70", "13.75", "66.00", "10.00"]


def test_platform_table_skips_the_label_kind():
    """程序生成的表同样认目录：第 0 项是标签列，期末余额按金额折算，不拿标签列的 text。"""
    from docx import Document as Doc

    doc = Doc()
    _Exporter()._render_table(
        doc,
        {"headers": ["项目", "期末余额"], "rows": [{"label": "货币资金", "values": [10000]}]},
        unit_region=SimpleNamespace(divisor=10000),
        column_kinds=["text", "amount"],
    )
    joined = _texts(doc.element.body)
    assert "1.00" in joined and "10,000.00" not in joined


def test_extra_repeated_label_does_not_reuse_an_earlier_row():
    """模板里同名行用完之后，多出来的行用普通行，不再回头用第一条。"""
    doc = Document()
    t = _flat(doc, ["项目", "期末余额"], ["累计摊销", "土地使用权"])
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "ABCDEF")
    t.cell(2, 0)._tc.get_or_add_tcPr().append(shd)
    lib = _lib(["项目", "期末余额"], [{"label": x, "values": [1.0]} for x in ("土地使用权", "土地使用权")])
    data = _rows(tl.render_cloned_table(t._tbl, lib, header_rows=1))[1:]
    assert data[0].find(f".//{W}shd") is not None
    assert data[1].find(f".//{W}shd") is None


def test_merged_sample_row_keeps_every_value_on_the_platform_layout():
    """样例数据行把两列并成一格时，不克隆（会丢掉最后一列），改按平台表结构导出并写进提醒。"""
    doc = Document()
    doc.add_paragraph("##SECTION:测、1##")
    doc.add_paragraph("坏账准备", style="Heading 3")
    doc.add_paragraph("{{table:测、1:0}}")
    t = _flat(doc, ["坏账准备", "第一阶段", "第二阶段", "第三阶段"], [""])
    t.cell(1, 1).merge(t.cell(1, 2))
    doc.add_paragraph("##/SECTION:测、1##")
    lib = _lib(["坏账准备", "第一阶段", "第二阶段", "第三阶段"],
               [{"label": "期初余额", "values": [1.0, 2.0, 3.0]}], name="坏账准备")
    rebuilt = _rebuild(doc, "测、1", _note("测、1", "坏账准备", [lib]))
    assert rebuilt.stats.tables_cloned == 0 and rebuilt.stats.platform_layout == ["坏账准备"]
    tbl = next(e for e in _block_elements(doc, "测、1") if e.tag == f"{W}tbl")
    assert _cell_texts(_rows(tbl)[1]) == ["期初余额", "1.00", "2.00", "3.00"]


def test_continuation_without_a_slot_still_gets_a_caption():
    """没有续表表位时，续表跟在主表后面，并按表名补一行表题。"""
    doc = Document()
    doc.add_paragraph("##SECTION:测、9##")
    doc.add_paragraph("其他应收款", style="Heading 3")
    doc.add_paragraph("{{table:测、9:0}}")
    _flat(doc, ["类别", "期末余额"], ["单项计提"])
    doc.add_paragraph("##/SECTION:测、9##")
    tables = [
        _lib(["类别", "期末余额"], [{"label": "单项计提", "values": [10.0]}], name="按计提方法披露"),
        _lib(["类别", "期初余额"], [{"label": "单项计提", "values": [5.0]}], name="按计提方法披露（续：期初余额）"),
    ]
    rebuilt = _rebuild(doc, "测、9", _note("测、9", "其他应收款", tables))
    assert rebuilt.stats.extra_tables == 0
    paras = [_texts(e) for e in _block_elements(doc, "测、9") if e.tag == f"{W}p" and _texts(e)]
    assert "按计提方法披露（续：期初余额）" in paras


# ── R4 平台结构表 ─────────────────────────────────────────────────────────────


def test_compound_headers_split_into_three_levels():
    lib = _lib(["账龄", "账面余额-金额", "账面余额-比例（%）", "坏账准备"], [],
               groups=[{"group": "期末数", "start": 1, "span": 3}])
    paths = split_compound_header_paths(lib)["_header_paths"]
    assert paths[1] == ["期末数", "账面余额", "金额"] and paths[3] == ["期末数", "坏账准备"]
    assert split_compound_header_paths(_lib(["项目", "1-2年"], [])) is None  # 带数字不拆


def test_lossy_table_is_rendered_with_platform_headers_and_reported():
    doc = Document()
    doc.add_paragraph("##SECTION:测、7##")
    doc.add_paragraph("预付款项", style="Heading 3")
    doc.add_paragraph("{{table:测、7:0}}")
    _two_level(doc, "账龄", ["期末数", "期初数"], ["金额", "比例（%）"], ["1年以内"])
    doc.add_paragraph("##/SECTION:测、7##")
    lib = _lib(["账龄", "账面余额-金额", "账面余额-比例（%）", "坏账准备"],
               [{"label": "1年以内", "values": [45.0, 100.0, 3.0]}],
               groups=[{"group": "期末数", "start": 1, "span": 3}], name="预付款项按账龄列示")
    rebuilt = _rebuild(doc, "测、7", _note("测、7", "预付款项", [lib]))
    assert rebuilt.stats.platform_layout == ["预付款项按账龄列示"] and rebuilt.stats.tables_cloned == 0
    tbl = next(e for e in _block_elements(doc, "测、7") if e.tag == f"{W}tbl")
    header = [_texts(tr) for tr in _rows(tbl)[:3]]
    assert "账面余额" in header[1] and "金额" in header[2]  # 三级表头：期末数 / 账面余额 / 金额
    from app.services.note_template_doc_ops import DeliveryReport

    report = DeliveryReport(platform_layout_tables=["测、7 预付款项「预付款项按账龄列示」"])
    assert any("按平台表结构导出" in w for w in report.warnings())


# ── R2 续表表位 / R6 块标题主表与节外表 ───────────────────────────────────────


def _other_receivables_doc():
    doc = Document()
    doc.add_paragraph("##SECTION:测、9##")
    doc.add_paragraph("其他应收款", style="Heading 3")
    doc.add_paragraph("{{table:测、9:0}}")
    _flat(doc, ["项  目", "期末余额", "期初余额"], ["其他应收款项", "合  计"])
    doc.add_paragraph("其他应收款项", style="Heading 4")
    doc.add_paragraph("按坏账准备计提方法分类披露其他应收款项")
    doc.add_paragraph("{{table:测、9:1}}")
    _flat(doc, ["类  别", "期末余额"], ["单项计提", "合  计"])
    doc.add_paragraph("续：")
    doc.add_paragraph("{{table:测、9:2}}")
    _flat(doc, ["类  别", "期初余额"], ["单项计提", "合  计"])
    doc.add_paragraph("##/SECTION:测、9##")
    return doc


def test_continuation_goes_to_bare_continuation_slot_and_summary_to_title_slot():
    doc = _other_receivables_doc()
    tables = [
        # 排在最前、模板里没有位置的表：不能按序号兜底占走块标题表位（汇总表在库内排在后面）
        _lib(["项目", "金额"], [{"label": "期初", "values": [1.0]}], name="其他应收款项账面余额变动"),
        _lib(["类别", "期末余额"], [{"label": "单项计提", "values": [10.0]}], name="按坏账准备计提方法分类披露其他应收款项"),
        _lib(["类别", "期初余额"], [{"label": "单项计提", "values": [5.0]}],
             name="按坏账准备计提方法分类披露其他应收款项（续：期初余额）"),
        _lib(["项目", "期末余额", "期初余额"], [{"label": "其他应收款项", "values": [10.0, 5.0]}], name="其他应收款"),
    ]
    rebuilt = _rebuild(doc, "测、9", _note("测、9", "其他应收款", tables))
    assert rebuilt.stats.extra_tables == 1  # 只有「其他应收款项账面余额变动」
    seq = [(_texts(e)[:20] if e.tag == f"{W}p" else "T:" + _texts(_rows(e)[0])) for e in _block_elements(doc, "测、9")]
    seq = [s for s in seq if s]
    assert seq[:2] == ["其他应收款", "T:项  目期末余额期初余额"]  # 汇总表回到节首
    assert "续：" in seq and seq[seq.index("续：") + 1] == "T:类  别期初余额"  # 续表用续表表位的表头
    assert not any("（续：期初余额）" in s for s in seq)


def test_table_name_starting_with_continuation_mark_is_a_continuation():
    # 真实模板的续表表位有表题键「续」与所属子标题键：按序号兜底接不住它，只能靠续表判定
    lay = SimpleNamespace(slots=[
        tbf._Slot(order=0, index=0, keys=("重要合营企业的主要财务信息",)),
        tbf._Slot(order=1, index=1, caption=OxmlElement("w:p"), keys=("续", "重要合营企业的主要财务信息")),
    ])
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "续："
    r.append(t)
    lay.slots[1].caption.append(r)
    assigned, extras = tbf._match_tables(lay, [(0, {"name": "重要合营企业的主要财务信息"}),
                                               (1, {"name": "续：重要合营企业本期及上期经营成果"})])
    assert assigned == {0: [{"name": "重要合营企业的主要财务信息"}], 1: [{"name": "续：重要合营企业本期及上期经营成果"}]}
    assert extras == []


def test_table_after_close_marker_matches_without_duplicate_caption():
    """模板把块结束标记打在末表之前（长期待摊费用）：表收进节内取得序号，库内同名表对上，标题下不再补一行同名表题。"""
    doc = Document()
    doc.add_paragraph("##SECTION:测、30##")
    doc.add_paragraph("长期待摊费用", style="Heading 3")
    doc.add_paragraph("##/SECTION:测、30##")
    _flat(doc, ["项  目", "期初余额", "期末余额"], ["合  计"])
    lib = _lib(["项目", "期初余额", "期末余额"], [{"label": "装修费", "values": [1.0, 2.0]}], name="长期待摊费用")
    rebuilt = _rebuild(doc, "测、30", _note("测、30", "长期待摊费用", [lib]))
    assert rebuilt.stats.extra_tables == 0 and rebuilt.stats.tables_cloned == 1
    paras = [_texts(e) for e in _block_elements(doc, "测、30") if e.tag == f"{W}p" and _texts(e)]
    assert paras == ["长期待摊费用"]


def test_extra_table_named_like_the_title_gets_no_caption():
    doc = Document()
    doc.add_paragraph("##SECTION:测、65##")
    doc.add_paragraph("销售费用", style="Heading 3")
    doc.add_paragraph("##/SECTION:测、65##")
    _flat(doc, ["项  目", "本期发生额", "上期发生额"], ["合  计"])
    first = _lib(["项目", "本期发生额", "上期发生额"], [{"label": "职工薪酬", "values": [1.0, 2.0]}], name="销售费用")
    second = _lib(["项目", "本期发生额", "上期发生额"], [{"label": "广告费", "values": [3.0, 4.0]}], name="销售费用")
    rebuilt = _rebuild(doc, "测、65", _note("测、65", "销售费用", [first, second]))
    assert rebuilt.stats.extra_tables == 1
    paras = [_texts(e) for e in _block_elements(doc, "测、65") if e.tag == f"{W}p" and _texts(e)]
    assert paras == ["销售费用"]


def test_extra_tables_are_not_reported_as_platform_layout():
    """额外表（模板没有这张表）本就按平台表结构出，不进「列与模板不同」提醒；只有对上表位却套不进模板表头的才报。"""
    doc = Document()
    doc.add_paragraph("##SECTION:测、41##")
    doc.add_paragraph("应交税费", style="Heading 3")
    doc.add_paragraph("{{table:测、41:0}}")
    _flat(doc, ["项  目", "期末余额", "期初余额"], ["合  计"])
    doc.add_paragraph("##/SECTION:测、41##")
    main = _lib(["项目", "期初余额", "本期应交", "本期已交", "期末余额"],
                [{"label": "增值税", "values": [1.0, 2.0, 3.0, 0.0]}], name="应交税费")
    extra = _lib(["项目", "金额"], [{"label": "其他", "values": [1.0]}], name="模板里没有的表")
    rebuilt = _rebuild(doc, "测、41", _note("测、41", "应交税费", [main, extra]))
    assert rebuilt.stats.platform_layout == ["应交税费"] and rebuilt.stats.extra_tables == 1


@pytest.mark.parametrize("variant", ["soe_standalone", "soe_consolidated", "listed_standalone", "listed_consolidated"])
def test_every_template_table_gets_a_slot_index(variant):
    doc = Document(str(TEMPLATES / f"{variant}.docx"))
    tbf.absorb_trailing_content(doc)
    names = tbf.style_map(doc)
    missing = []
    titled = 0
    for block in scan_section_blocks(doc):
        lay = tbf.block_layout(block, names)
        missing += [block.section_code for s in lay.slots if s.table is not None and s.index is None]
        titled += sum(1 for s in lay.slots if s.title_key)
    assert missing == [] and titled > 0


def test_soe_single_table_sections_after_close_marker_have_title_slot():
    doc = Document(str(TEMPLATES / "soe_standalone.docx"))
    tbf.absorb_trailing_content(doc)
    names = tbf.style_map(doc)
    blocks = {b.section_code: b for b in scan_section_blocks(doc)}
    for code in ("八、30", "八、65", "八、73", "八、92", "八、93"):
        slot = tbf.block_layout(blocks[code], names).slots[0]
        assert slot.index == 0 and slot.title_key, code


def test_real_top5_template_rows_are_not_total_formatted():
    """真实国企模板的前五名表：五个客户行不加粗、不带蓝色，只有合计行加粗。"""
    doc = Document(str(TEMPLATES / "soe_standalone.docx"))
    sample = next(tbl for tbl in doc.element.body.iter(f"{W}tbl")
                  if "占应收账款合计的比例" in _texts(_rows(tbl)[0]))
    lib = _lib(["债务人名称", "账面余额", "占应收账款合计的比例（%）", "坏账准备"],
               [{"label": f"医院{i}", "values": [100.0 * i, 1.0, None]} for i in range(1, 6)]
               + [{"label": "合  计", "values": [1500.0, 5.0, None]}])
    data = _rows(tl.render_cloned_table(sample, lib, header_rows=1))[1:]
    assert not any(_is_bold(tr) or _colors(tr) - {None} for tr in data[:5])
    assert _is_bold(data[5]) and not _colors(data[5]) - {None}


# ── R5 编号重启按级别 ─────────────────────────────────────────────────────────


def _numbered_doc():
    doc = Document()
    for name, num, ilvl in (("Heading 4", "4", "3"), ("Heading 5", "5", "4")):
        st = doc.styles[name].element
        ppr = st.find(f"{W}pPr")
        if ppr is None:
            ppr = OxmlElement("w:pPr")
            st.append(ppr)
        np_ = OxmlElement("w:numPr")
        for tag, val in (("w:ilvl", ilvl), ("w:numId", num)):
            el = OxmlElement(tag)
            el.set(qn("w:val"), val)
            np_.append(el)
        ppr.insert(0, np_)
    return doc


def _restart(p, num_id: str, ilvl: str) -> None:
    np_ = OxmlElement("w:numPr")
    for tag, val in (("w:ilvl", ilvl), ("w:numId", num_id)):
        el = OxmlElement(tag)
        el.set(qn("w:val"), val)
        np_.append(el)
    p._p.get_or_add_pPr().append(np_)


def _numpr(p):
    np_ = p._p.find(f"{W}pPr/{W}numPr")
    if np_ is None:
        return None
    return np_.find(f"{W}numId").get(f"{W}val"), np_.find(f"{W}ilvl").get(f"{W}val")


def test_deleted_level5_restart_is_not_moved_to_level4_heading():
    doc = _numbered_doc()
    styles = tbf.styles_by_id(doc)
    a = doc.add_paragraph("应收利息", style="Heading 4")
    _restart(a, "27", "3")
    b = doc.add_paragraph("重要逾期利息", style="Heading 5")
    _restart(b, "28", "4")
    c = doc.add_paragraph("其他应收款项", style="Heading 4")
    d = doc.add_paragraph("按欠款方归集的前五名", style="Heading 5")
    alive = {id(c._p), id(d._p)}
    assert _transfer_restarts([a._p, b._p, c._p, d._p], lambda e: id(e) in alive, styles) == 2
    assert _numpr(c) == ("27", "3") and _numpr(d) == ("28", "4")


# ── R7 空分节 ─────────────────────────────────────────────────────────────────


def test_section_holding_only_block_markers_is_collapsed():
    doc = Document()
    doc.add_paragraph("正文一")
    p1 = doc.add_paragraph()
    p1._p.get_or_add_pPr().append(copy.deepcopy(doc.sections[0]._sectPr))
    doc.add_paragraph("##/SECTION:五、其他调整事项##")
    p2 = doc.add_paragraph()
    land = copy.deepcopy(doc.sections[0]._sectPr)
    land.find(f"{W}pgSz").set(f"{W}orient", "landscape")
    p2._p.get_or_add_pPr().append(land)
    doc.add_paragraph("正文二")
    assert tbf.collapse_empty_sections(doc) == 2
    assert doc.element.body.findall(f".//{W}pPr/{W}sectPr") == []
    texts = [t for t in ("".join(x.text or "" for x in p.iter(f"{W}t")) for p in doc.element.body.iter(f"{W}p")) if t]
    assert texts == ["正文一", "##/SECTION:五、其他调整事项##", "正文二"]  # 标记段留给收尾清理，不在这里删


# ── 真实模板端到端（export_with_meta 全链路，假数据库） ───────────────────────


class _Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Result:
    def __init__(self, *, rows=None, scalars=None, first=None):
        self._rows, self._scalars, self._first = rows or [], scalars or [], first

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self._scalars))

    def all(self):
        return list(self._rows)

    def first(self):
        return self._first


class _FakeDB:
    def __init__(self, notes):
        self.notes = notes

    def begin_nested(self):
        return _Nested()

    async def execute(self, stmt):
        from app.models.core import Project
        from app.models.report_models import DisclosureNote, FinancialReport

        ents = {d.get("entity") for d in getattr(stmt, "column_descriptions", [])}
        if DisclosureNote in ents:
            return _Result(scalars=self.notes)
        if FinancialReport in ents:
            return _Result(rows=[("其他应收款", 10.0, 5.0), ("长期待摊费用", 2.0, 1.0)])
        if Project in ents:
            return _Result(first=("测试科技有限公司", "测试科技_2025"))
        return _Result()


@pytest.mark.asyncio
async def test_real_template_export_places_tables_and_numbers_like_the_template():
    from uuid import uuid4

    from app.services.note_deliverable_outline import load_note_template_outline
    from app.services.note_word_exporter import NoteWordExporter

    if load_note_template_outline("soe", "standalone") is None:
        pytest.skip("真实附注模板缺失")
    other = _note("八、9", "其他应收款", [
        _lib(["类别", "金额", "比例(%)", "金额", "预期信用损失率(%)", "账面价值"],
             [{"label": "单项计提坏账准备的其他应收款项", "values": [10.0, 100.0, None, None, 10.0]}],
             name="按坏账准备计提方法分类披露其他应收款项"),
        _lib(["类别", "金额", "比例(%)", "金额", "预期信用损失率(%)", "账面价值"],
             [{"label": "单项计提坏账准备的其他应收款项", "values": [5.0, 100.0, None, None, 5.0]}],
             name="按坏账准备计提方法分类披露其他应收款项（续：期初余额）"),
        _lib(["项目", "期末余额", "期初余额"], [{"label": "其他应收款项", "values": [10.0, 5.0]},
                                          {"label": "合计", "values": [10.0, 5.0]}], name="其他应收款"),
    ])
    prepaid = _note("八、30", "长期待摊费用", [
        _lib(["项目", "期初余额", "本期增加额", "本期摊销额", "其他减少额", "期末余额", "其他减少的原因"],
             [{"label": "合计", "values": [1.0, None, None, None, 2.0, None]}], name="长期待摊费用")])
    buf, _meta = await NoteWordExporter(_FakeDB([other, prepaid])).export_with_meta(
        uuid4(), 2025, template_type="soe", report_scope="standalone", mode="template")
    doc = Document(buf)
    styles = tbf.styles_by_id(doc)
    names = tbf.style_map(doc)
    seq = []
    for el in doc.element.body.iter():
        if el.tag == f"{W}tbl":
            seq.append(("T", _texts(_rows(el)[0])))
        elif el.tag == f"{W}p" and el.getparent() is not None and el.getparent().tag in (f"{W}body", f"{W}sdtContent"):
            if _texts(el):
                seq.append(("P", _texts(el), el))
    texts = [s[1] for s in seq]
    i = texts.index("其他应收款")
    assert seq[i + 1][0] == "T" and "期末余额" in seq[i + 1][1]  # 汇总表紧跟节标题
    j = texts.index("续：")
    assert seq[j + 1][0] == "T" and "期初余额" in seq[j + 1][1]
    sub = next(s[2] for s in seq if s[0] == "P" and s[1] == "其他应收款项")
    from app.services.note_template_docx_base import _num_level, _style_num_level

    style_id = sub.find(f"{W}pPr/{W}pStyle").get(f"{W}val")
    assert _num_level(sub, styles) == _style_num_level(styles, style_id)  # 没有接到 5 级的重启编号
    k = texts.index("长期待摊费用")
    assert seq[k + 1][0] == "T" and texts.count("长期待摊费用") == 1  # 标题下不再重复一行同名表题
    assert names


def test_aging_period_total_lands_in_the_template_amount_column():
    """库内只有「期末数 / 期初数」时，套进模板的金额列，比例留空，不再整张退回平台表结构。"""
    doc = Document()
    doc.add_paragraph("##SECTION:测、5##")
    doc.add_paragraph("应收账款", style="Heading 3")
    doc.add_paragraph("{{table:测、5:0}}")
    _two_level(doc, "账  龄", ["期末数", "期初数"], ["账面余额", "坏账准备"], ["1年以内"])
    doc.add_paragraph("##/SECTION:测、5##")
    lib = _lib(["账 龄", "期末数", "期初数"],
               [{"label": "1年以内", "values": [10.0, 8.0]},
                {"label": "合 计", "values": [10.0, 8.0], "is_total": True}],
               name="（1）按账龄披露应收账款")
    rebuilt = _rebuild(doc, "测、5", _note("测、5", "应收账款", [lib]))
    assert rebuilt.stats.tables_cloned == 1 and rebuilt.stats.platform_layout == []
    tbl = next(e for e in _block_elements(doc, "测、5") if e.tag == f"{W}tbl")
    assert _cell_texts(_rows(tbl)[2]) == ["1年以内", "10.00", "", "8.00", ""]


def test_restricted_cash_keeps_the_main_table_and_drops_its_rows():
    """银行存款写进了受限子表时，导出仍带货币资金主表，受限表只留保证金并重算合计。"""
    from app.services.note_export_table_merge import merge_export_tables

    main = {"name": "货币资金", "headers": ["项目", "期末余额", "期初余额"], "rows": [
        {"label": "银行存款", "values": [-297771168.89, 93581547.49]},
        {"label": "其他货币资金", "values": [409938004.92, 0.0]},
        {"label": "合计", "values": [112166836.03, 93581547.49], "is_total": True},
    ]}
    restricted = {"name": "受限制的货币资金明细", "headers": ["项目", "期末余额", "期初余额"], "rows": [
        {"label": "银行承兑汇票保证金", "values": [99504201.24, 84843541.65]},
        {"label": "银行存款", "values": [-297771168.89, 93581547.49]},
        {"label": "其他货币资金", "values": [409938004.92, 0.0]},
        {"label": "合计", "values": [221210596.07, 178425089.14], "is_total": True},
    ]}
    raw = {"_source": "workpaper", "_tables": [main], "sub_table_data": {"受限制的货币资金明细": []}}
    merged = merge_export_tables(raw, [restricted])
    names = [t["name"] for t in merged]
    assert names == ["受限制的货币资金明细", "货币资金"]
    labels = [r["label"] for r in merged[0]["rows"]]
    assert labels == ["银行承兑汇票保证金", "合计"]
    assert merged[0]["rows"][-1]["values"] == [99504201.24, 84843541.65]


def test_summary_with_amounts_wins_over_an_empty_same_named_subtable():
    """子表没有金额时用原表；占位行「……」上的金额挪到还没数的净额行。"""
    from app.services.note_export_table_merge import merge_export_tables

    stored = {"name": "租赁负债", "headers": ["项目", "期末余额", "期初余额"], "rows": [
        {"label": "租赁付款额", "values": [None, None]},
        {"label": "……", "values": [4108683.78, 7664713.36]},
        {"label": "租赁负债净额", "values": [None, None]},
    ]}
    projected = {"name": "租赁负债", "headers": ["项目"], "rows": [
        {"label": "租赁负债净额", "values": []},
        {"label": "租赁负债净额", "values": []},
    ]}
    raw = {"_source": "workpaper", "_tables": [stored]}
    merged = merge_export_tables(raw, [projected])
    assert [r["label"] for r in merged[0]["rows"]] == ["租赁付款额", "……", "租赁负债净额"]
    assert merged[0]["rows"][1]["values"] == [None, None]
    assert merged[0]["rows"][2]["values"] == [4108683.78, 7664713.36]
    duplicated = {"name": "租赁负债", "headers": ["项目", "期末余额", "期初余额"], "rows": [
        {"label": "租赁付款额", "values": [None, None]},
        {"label": "减：未确认的融资费用", "values": [None, None]},
        {"label": "重分类至一年内到期的非流动负债", "values": [None, None]},
        {"label": "……", "values": [4108683.78, 7664713.36]},
        {"label": "租赁负债净额", "values": [4108683.78, 7664713.36]},
    ]}
    again = merge_export_tables({"_source": "workpaper", "_tables": [duplicated]}, [projected])
    assert [r["label"] for r in again[0]["rows"]][3:] == ["……", "租赁负债净额"]
    assert again[0]["rows"][3]["values"] == [None, None]
    assert again[0]["rows"][4]["values"] == [4108683.78, 7664713.36]
    other = {"name": "所有权受限", "headers": ["项目", "期末账面价值"], "rows": [
        {"label": "货币资金", "values": [112166836.03]},
        {"label": "应收票据", "values": [24970667.82]},
    ]}
    live = {"name": "所有权受限", "headers": ["项目", "期末账面价值"], "rows": [
        {"label": "货币资金", "values": [109043760.04]},
    ]}
    kept = merge_export_tables({"_source": "workpaper", "_tables": [other]}, [live])
    assert kept[0]["rows"] == live["rows"]


def test_depreciation_bar_lines_become_a_table_and_keep_the_intro():
    """折旧政策的竖线行（中间有空行）导出成表，「如下：」不再因为后面不是表被删掉。"""
    from app.services.note_text_word_render import fill_paragraph_with_note_text

    doc = Document()
    p = doc.add_paragraph()
    text = (
        "各类固定资产的折旧年限、残值率和年折旧率如下：\n\n"
        "类别 | 折旧年限（年）| 残值率（%）| 年折旧率（%）\n\n"
        "房屋及建筑物 | 20-40 | 3-5 | 2.375-4.85\n\n"
        "机器设备 | 10-15 | 3-5 | 6.33-9.7\n"
    )
    fill_paragraph_with_note_text(p, text)
    assert any("如下：" in para.text for para in doc.paragraphs)
    assert doc.tables and [c.text for c in doc.tables[0].rows[1].cells] == ["房屋及建筑物", "20-40", "3-5", "2.375-4.85"]
    assert not any("|" in para.text for para in doc.paragraphs)
