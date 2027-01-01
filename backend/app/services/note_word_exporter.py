"""附注 Word 导出引擎 — 致同标准格式

Sprint 6 Task 6.1 + 6.2: 重写 NoteWordExporter
Sprint 2 Task 2.2: 接入 ``backend/data/note_export_template.docx`` GTNote* 模板
                   + 6 个 D7 helper（GTNote 命名空间）
                   + D1 sidecar 公式/手工标记可选渲染

致同标准格式：
  - 页面设置：A4、左 3cm/右 3.18cm/上 3.2cm/下 2.54cm、页眉 1.3cm/页脚 1.3cm
  - 字体：中文仿宋_GB2312 小四(12pt)、数字 Arial Narrow
  - 标题层级：一级"一、二、三..."加粗、二级"（一）（二）..."、三级"1. 2. 3."
  - 表格样式：上下边框 1 磅、标题行下边框 1/2 磅、标题行加粗居中、数据行金额右对齐；
    行高至少 0.7cm（atLeast，不裁换行内容）、表头行跨页重复、单元格垂直居中
    （2026-12-23 按《Word排版规范》§7.1/§7.3/§7.5 与生产模板路径口径统一）
  - 段落格式：段前 0 行/段后 0.9 行、单倍行距

Requirements: 4.2-4.10, 27.1-27.10, R5.2 致同 21 项排版规范
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import sqlalchemy as sa
from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.report_models import DisclosureNote
from app.services.note_content_utils import (
    effective_table_data as _shared_effective_table_data,
    note_has_data as _shared_note_has_data,
)
from app.services.note_section_catalog import (
    build_variant_key,
    detect_heading_level,
    note_applies_to_report_scope,
    normalize_report_scope,
    normalize_template_type,
)
from app.services.note_section_numbering import compute_section_numbers
from app.services.note_export_mode import NoteTemplateMissingError, template_missing_message
from app.services.note_html_sanitizer import note_text_to_html
from app.schemas.export_unit_policy import ExportUnitPolicy, ExportUnitRegion
from app.services.note_period_layout import apply_period_layout, export_header_defs
from app.services.note_text_word_render import (
    append_note_text,
    fill_paragraph_with_note_text,
    note_text_plain,
)
from app.services.note_sub_table_projector import (
    is_zero_visible_row as _is_zero_visible_row,
)
from app.services.note_word_dynamic_styles import (
    get_table_render_mode,
    should_skip_empty_section,
)
from app.services.template_manifest_loader import get_template_manifest_loader
from app.services.word_doc_utils import (
    delete_section_block,
    iter_all_paragraphs,
    remove_section_markers,
    scan_section_blocks,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 导出元数据（供交付中心落章节状态；spec deliverable-lineage-wiring-…）
# ---------------------------------------------------------------------------


@dataclass
class NoteExportMeta:
    """一次附注导出的章节级元数据。

    交付中心据此 upsert ``deliverable_section_state``（章节溯源 / stale 增量刷新 /
    回填的全部前提）。programmatic 模式无 SECTION 块，三项均为空 —— 与接线前
    行为一致。
    """

    kept_codes: list[str] = field(default_factory=list)
    #: section_code → anchor_name（Section_Anchor 书签名）
    anchor_map: dict[str, str] = field(default_factory=dict)
    #: section_code → Rendered_Block_Hash（生成时写入块内文字的规范化 sha256）
    rendered_block_hashes: dict[str, str] = field(default_factory=dict)
    variant_key: str = ""
    #: 模板模式交付统计形成的导出提醒（剔除行数 / 残留占位 / 报表有余额附注无表…；交付中心回传，不阻断）
    delivery_warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 致同标准格式常量
# ---------------------------------------------------------------------------

PAGE_MARGINS = {"top": Cm(3.2), "bottom": Cm(2.54), "left": Cm(3), "right": Cm(3.18)}
HEADER_MARGIN = Cm(1.3)
FOOTER_MARGIN = Cm(1.3)
BODY_FONT = "仿宋_GB2312"
BODY_SIZE = Pt(12)  # 小四
NUMBER_FONT = "Arial Narrow"
HEADING1_FONT_SIZE = Pt(12)
HEADING2_FONT_SIZE = Pt(12)
HEADING3_FONT_SIZE = Pt(12)

# 中文数字序列
_CN_NUMBERS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
               "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
               "二十一", "二十二", "二十三", "二十四", "二十五", "二十六", "二十七", "二十八", "二十九", "三十"]

_CN_NUMBERS_PAREN = ["（一）", "（二）", "（三）", "（四）", "（五）", "（六）", "（七）", "（八）", "（九）", "（十）",
                     "（十一）", "（十二）", "（十三）", "（十四）", "（十五）", "（十六）", "（十七）", "（十八）", "（十九）", "（二十）"]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def _set_cell_border(cell, **kwargs):
    """Set cell border. Usage: _set_cell_border(cell, top={"sz": 12, "val": "single"})"""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for edge in ("start", "top", "end", "bottom", "insideH", "insideV"):
        edge_data = kwargs.get(edge)
        if edge_data:
            element = OxmlElement(f"w:{edge}")
            for attr, val in edge_data.items():
                element.set(qn(f"w:{attr}"), str(val))
            tcBorders.append(element)
    tcPr.append(tcBorders)


def _set_table_borders(table, top_sz=8, bottom_sz=8, header_bottom_sz=4):
    """Set 致同 standard table borders: top/bottom 1pt, header bottom 0.5pt."""
    tbl = table._tbl
    tblPr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")

    borders = OxmlElement("w:tblBorders")
    for edge_name, sz in [("top", top_sz), ("bottom", bottom_sz)]:
        edge = OxmlElement(f"w:{edge_name}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), str(sz))
        edge.set(qn("w:space"), "0")
        edge.set(qn("w:color"), "000000")
        borders.append(edge)

    # Remove left/right/insideV borders (致同 style = only top/bottom)
    for edge_name in ("left", "right", "insideV"):
        edge = OxmlElement(f"w:{edge_name}")
        edge.set(qn("w:val"), "none")
        edge.set(qn("w:sz"), "0")
        edge.set(qn("w:space"), "0")
        borders.append(edge)

    # insideH = none (we'll set header row bottom separately)
    insideH = OxmlElement("w:insideH")
    insideH.set(qn("w:val"), "none")
    insideH.set(qn("w:sz"), "0")
    insideH.set(qn("w:space"), "0")
    borders.append(insideH)

    tblPr.append(borders)
    if tbl.tblPr is None:
        tbl.append(tblPr)


def _set_row_bottom_border(row, sz=4):
    """Set bottom border on a specific row (for header row 0.5pt line)."""
    for cell in row.cells:
        tc = cell._tc
        tcPr = tc.get_or_add_tcPr()
        tcBorders = OxmlElement("w:tcBorders")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), str(sz))
        bottom.set(qn("w:space"), "0")
        bottom.set(qn("w:color"), "000000")
        tcBorders.append(bottom)
        tcPr.append(tcBorders)


def _format_amount(value) -> str:
    """Format amount with thousands separator."""
    if value is None or value == "" or value == 0:
        return "-"
    try:
        num = float(value)
        if num == 0:
            return "-"
        return f"{num:,.2f}"
    except (ValueError, TypeError):
        return str(value)


def _is_amount(value) -> bool:
    """Check if a value looks like a numeric amount."""
    if value is None or value == "" or value == "-":
        return False
    try:
        float(value)
        return True
    except (ValueError, TypeError):
        return False


def _add_toc(doc):
    """Add TOC field code that auto-updates on open."""
    paragraph = doc.add_paragraph()
    run = paragraph.add_run()
    fldChar = OxmlElement("w:fldChar")
    fldChar.set(qn("w:fldCharType"), "begin")
    run._r.append(fldChar)

    run2 = paragraph.add_run()
    instrText = OxmlElement("w:instrText")
    instrText.set(qn("xml:space"), "preserve")
    instrText.text = ' TOC \\o "1-3" \\h \\z \\u '
    run2._r.append(instrText)

    run3 = paragraph.add_run()
    fldChar2 = OxmlElement("w:fldChar")
    fldChar2.set(qn("w:fldCharType"), "separate")
    run3._r.append(fldChar2)

    run4 = paragraph.add_run("目录将在打开文档时自动更新")
    run4.font.color.rgb = RGBColor(128, 128, 128)

    run5 = paragraph.add_run()
    fldChar3 = OxmlElement("w:fldChar")
    fldChar3.set(qn("w:fldCharType"), "end")
    run5._r.append(fldChar3)

    return paragraph


def _add_page_number_footer(section):
    """Add footer with '第 X 页 共 Y 页' format."""
    footer = section.footer
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # "第 "
    run1 = paragraph.add_run("第 ")
    run1.font.name = BODY_FONT
    run1.font.size = Pt(9)

    # PAGE field
    run2 = paragraph.add_run()
    fldChar = OxmlElement("w:fldChar")
    fldChar.set(qn("w:fldCharType"), "begin")
    run2._r.append(fldChar)

    run3 = paragraph.add_run()
    instrText = OxmlElement("w:instrText")
    instrText.set(qn("xml:space"), "preserve")
    instrText.text = " PAGE "
    run3._r.append(instrText)

    run4 = paragraph.add_run()
    fldChar2 = OxmlElement("w:fldChar")
    fldChar2.set(qn("w:fldCharType"), "end")
    run4._r.append(fldChar2)

    # " 页 共 "
    run5 = paragraph.add_run(" 页 共 ")
    run5.font.name = BODY_FONT
    run5.font.size = Pt(9)

    # NUMPAGES field
    run6 = paragraph.add_run()
    fldChar3 = OxmlElement("w:fldChar")
    fldChar3.set(qn("w:fldCharType"), "begin")
    run6._r.append(fldChar3)

    run7 = paragraph.add_run()
    instrText2 = OxmlElement("w:instrText")
    instrText2.set(qn("xml:space"), "preserve")
    instrText2.text = " NUMPAGES "
    run7._r.append(instrText2)

    run8 = paragraph.add_run()
    fldChar4 = OxmlElement("w:fldChar")
    fldChar4.set(qn("w:fldCharType"), "end")
    run8._r.append(fldChar4)

    # " 页"
    run9 = paragraph.add_run(" 页")
    run9.font.name = BODY_FONT
    run9.font.size = Pt(9)


def _set_paragraph_format(paragraph, space_before=0, space_after=Pt(12), line_spacing=1.0):
    """Set 致同 standard paragraph format."""
    pf = paragraph.paragraph_format
    pf.space_before = space_before
    pf.space_after = space_after  # 段后 0.9 行 ≈ 12pt
    pf.line_spacing = line_spacing


def _body_run_style(run, bold: bool) -> None:
    """正文渲染回调（note_text_word_render）：致同正文字体，加粗按 HTML。"""
    _set_run_font(run, bold=bold)


def _template_body_run_style(run, bold: bool) -> None:
    """模板模式正文：Arial Narrow / 仿宋_GB2312 小四（与模板正文段同款），加粗按 HTML。"""
    apply_gt_dual_font(run)
    if bold:
        run.bold = True


def _set_run_font(run, font_name=BODY_FONT, size=BODY_SIZE, bold=False):
    """Set run font properties."""
    run.font.name = font_name
    run.font.size = size
    run.bold = bold
    # Set East Asian font
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)


# 提示性文字（guidance）样式常量：灰色小字斜体，区分正式正文
GUIDANCE_FONT_SIZE = Pt(10.5)  # 五号，较正文小四(12pt)更小
GUIDANCE_COLOR = RGBColor(128, 128, 128)  # 灰色


def _add_guidance_paragraph(doc, text: str):
    """渲染一段提示性文字（guidance）为灰色小字斜体段落，视觉上区分正式正文.

    用于 note-per-table-guidance Phase 4：章节级 ``guidance_text`` 与
    表格级 ``_tables[n].guidance`` 均以此样式输出，避免与实质正文混淆。

    Returns the created paragraph (or None if text is empty).
    """
    clean = (text or "").strip()
    if not clean:
        return None
    p = doc.add_paragraph()
    run = p.add_run(clean)
    # 灰色小字斜体 + 致同中文字体
    run.font.name = BODY_FONT
    run.font.size = GUIDANCE_FONT_SIZE
    run.font.italic = True
    run.font.color.rgb = GUIDANCE_COLOR
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), BODY_FONT)
    _set_paragraph_format(p, space_after=Pt(6))
    return p


def _set_outline_level(paragraph, level: int) -> None:
    """标题段落设大纲级别（Word 第 ``level`` 级）：目录域 ``TOC \\o "1-3" \\u``、导航窗格与附注解析（上年附注导入 /
    上传附注文档，``note_document_parser.docx_paragraph_heading``）都靠它认标题。只设大纲级别、不套标题样式（字体照旧）。"""
    ppr = paragraph._p.get_or_add_pPr()
    for old in ppr.findall(qn("w:outlineLvl")):
        ppr.remove(old)
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), str(level - 1))
    ppr.insert_element_before(outline, "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")


def _add_bookmark(paragraph, bookmark_name: str):
    """Add a bookmark to a paragraph for cross-reference."""
    import random
    bookmark_id = str(random.randint(1000, 99999))
    bookmarkStart = OxmlElement("w:bookmarkStart")
    bookmarkStart.set(qn("w:id"), bookmark_id)
    bookmarkStart.set(qn("w:name"), bookmark_name)
    paragraph._p.append(bookmarkStart)

    bookmarkEnd = OxmlElement("w:bookmarkEnd")
    bookmarkEnd.set(qn("w:id"), bookmark_id)
    paragraph._p.append(bookmarkEnd)


# ---------------------------------------------------------------------------
# GTNote* 模板 docx（Sprint 2 Task 2.1 产出）
# ---------------------------------------------------------------------------

TEMPLATE_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "note_export_template.docx"

# 附注 section_code 索引（variant → sections[]，含 legacy_aliases / content_type）
SECTION_CODE_INDEX_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "data"
    / "audit_report_templates"
    / "section_code_index.json"
)


def resolve_note_template_path(template_type: str | None, report_scope: str | None) -> Path | None:
    """准则 + 口径 → 附注 docx 模板路径；未登记 / 文件缺失返回 ``None``。

    附注域里只在本模块经 manifest 定位模板（``note_deliverable_outline`` 读轮廓时经此取路径）。
    """
    try:
        entry = get_template_manifest_loader().resolve_disclosure_notes(
            normalize_template_type(template_type), normalize_report_scope(report_scope),
        )
    except KeyError:
        return None
    return Path(entry.abs_path) if entry.exists else None


def _load_section_code_index(variant_key: str) -> list[dict[str, Any]]:
    """读取 section_code_index.json 中某 variant 的 sections 列表（缺失返回 []）."""
    if not SECTION_CODE_INDEX_PATH.exists():
        return []
    try:
        import json

        data = json.loads(SECTION_CODE_INDEX_PATH.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        logger.warning("section_code_index.json 解析失败: %s", SECTION_CODE_INDEX_PATH)
        return []
    variants = data.get("variants", {})
    entry = variants.get(variant_key, {})
    sections = entry.get("sections", [])
    return [s for s in sections if isinstance(s, dict)]


# 模板填充后残留的 note 占位符（未匹配章节/表格），交付前必须清除，禁止泄漏进文档
_RESIDUAL_NOTE_PLACEHOLDER_RE = re.compile(r"\{\{(?:section|table|seq):[^}]*\}\}")


def _strip_residual_note_placeholders(doc: Document) -> int:
    """清除模板填充后残留的 ``{{section:..}}`` / ``{{table:..}}`` / ``{{seq:..}}`` 占位符.

    防御网：当某章节在模板中有占位符但 DB 无匹配 note（或 variant 口径不一致）时，
    占位符不会被 ``_fill_section_block`` 替换 → 交付文档出现原始标记（用户所见"乱"）。
    本函数在标记清理阶段扫描全部段落（含表格单元格 + 嵌套表格），把残留占位符抹除，
    保证交付文档永不出现 ``{{...}}`` 原始 token。返回处理的段落数。
    """
    touched = 0

    def _scrub_para(para) -> None:
        nonlocal touched
        txt = para.text or ""
        if not _RESIDUAL_NOTE_PLACEHOLDER_RE.search(txt):
            return
        new_text = _RESIDUAL_NOTE_PLACEHOLDER_RE.sub("", txt)
        para.clear()
        if new_text.strip():
            run = para.add_run(new_text)
            _set_run_font(run)
        touched += 1

    # 全部段落（含表格单元格、嵌套表格、内容控件）：只看 doc.paragraphs / doc.tables 会漏掉 w:sdt 里的
    # 占位符 —— 交付导出默认注入内容控件，真实项目交付件因此残留原始 token（第 26 组）
    for para in iter_all_paragraphs(doc):
        _scrub_para(para)
    return touched


def _new_document() -> Document:
    """优先加载 GTNote 模板 docx；缺失时降级 Document() 兼容.

    Sprint 2 Task 2.2: 模板提供 6 段落 + 1 字符 + 1 表格 + 2 sidecar 共 10 个 GTNote* 样式
    + 默认 trHeight 397 twip(0.7cm) + 致同 pgMar (3.2/2.54/3/3.18 cm)。
    """
    if TEMPLATE_PATH.exists():
        return Document(str(TEMPLATE_PATH))
    logger.warning(
        "note_export_template.docx 不存在，降级用 Document()。"
        "请运行: python scripts/build_note_export_template.py --apply"
    )
    return Document()


# ---------------------------------------------------------------------------
# D7 GTNote helper API（Sprint 2 Task 2.2 — 6 helper）
# ---------------------------------------------------------------------------


def apply_gt_dual_font(
    run,
    ascii_font: str = "Arial Narrow",
    east_asia_font: str = "仿宋_GB2312",
    size: Pt = Pt(12),
):
    """对单个 run 注入致同双字体 rPr.

    中文走 ``w:eastAsia`` (仿宋_GB2312)，数字 / 拉丁字符走 ``w:ascii / w:hAnsi`` (Arial Narrow)。
    Word 渲染时按 Unicode 段自动分流。

    R5.2 验收 1：字体名 / 验收 2：字号小四 12pt 统一。
    """
    run.font.size = size
    run.font.name = ascii_font  # 默认设为 ascii；下面手动注入 eastAsia/cs
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), ascii_font)
    rFonts.set(qn("w:hAnsi"), ascii_font)
    rFonts.set(qn("w:eastAsia"), east_asia_font)
    rFonts.set(qn("w:cs"), ascii_font)


def apply_gt_three_line(table) -> None:
    """对表格应用致同三线表样式：顶/底 1pt + 表头 cell tcBorders.bottom 1/2pt + 其他 nil.

    复用现有 ``_set_table_borders`` (top/bottom sz=8) + ``_set_row_bottom_border`` (sz=4 在表头行)。
    R5.2 验收 6：三线表磅数。
    """
    _set_table_borders(table, top_sz=8, bottom_sz=8, header_bottom_sz=4)
    if len(table.rows) > 0:
        _set_row_bottom_border(table.rows[0], sz=4)


def _build_two_level_header_rows(
    headers: list[str],
    column_groups: list[dict],
) -> list[list[dict]]:
    """从 headers + _column_groups 构建两行表头定义（供 fill_multi_header 消费）。

    Row 0: 分组父表头（合并跨列）+ 无分组列纵向合并 2 行
    Row 1: **仅**分组内子列名

    ⚠️ Row 1 **不得**为 `rowspan=2` 的无分组列补空占位：``fill_multi_header`` 内部
    已用 ``while grid[r][col_cursor] is not None: col_cursor += 1`` 自动跳过被上方
    rowspan 占用的列。多补一个占位会挤占一个真实列位，导致 row 1 子列名整体右移、
    末列被 ``col_cursor >= total_cols`` 分支丢弃。

    实测（Word 导出附注存货章节）曾表现为「存货分类」第二行少了末尾「账面价值」、
    「按组合计提」少了第二个「比例(%)」。约定同
    ``test_fill_multi_header_basic_grid``（row1 只给子列名）。
    """
    num_cols = len(headers)
    row0: list[dict] = []
    row1: list[dict] = []

    # 标记哪些列索引被分组覆盖
    grouped_ranges: dict[int, dict] = {}  # start_col → group_info
    for g in column_groups:
        if "start" in g and "span" in g:
            grouped_ranges[g["start"]] = g

    i = 0
    while i < num_cols:
        if i in grouped_ranges:
            g = grouped_ranges[i]
            span = g["span"]
            # Row 0: 分组名跨 span 列
            row0.append({"text": g["group"], "colspan": span, "rowspan": 1})
            # Row 1: 各子列名
            for j in range(span):
                col_idx = i + j
                row1.append({"text": headers[col_idx] if col_idx < num_cols else "", "colspan": 1, "rowspan": 1})
            i += span
        else:
            # 无分组列：纵向合并 2 行；row1 不补占位（fill_multi_header 会自动跳过该列位）
            row0.append({"text": headers[i], "colspan": 1, "rowspan": 2})
            i += 1

    return [row0, row1]


def fill_multi_header(
    table,
    header_rows: list[list[dict]],
    total_cols: int,
) -> None:
    """多层表头 grid 二阶段填充（rowspan/colspan）.

    Args:
        table: ``docx.table.Table`` 实例（必须已经预分配 ``len(header_rows)`` 行 ×
               ``total_cols`` 列）
        header_rows: 二维 dict 列表，每行一个 list，每 cell 形如 ``{"text": str,
                     "rowspan": int=1, "colspan": int=1}``
        total_cols: 表格总列数（用于占位检查）

    阶段一：构造 ``grid[r][c] = (text, master_r, master_c)`` 网格，标记主从单元格
    阶段二：对每个 master 单元格调用 ``cell.merge()`` 合并 rowspan × colspan 区域

    R5.2 验收 11：多层表头正确合并（如固定资产变动表"本期增加→购置/在建转入"二级表头）。
    """
    n_rows = len(header_rows)
    if n_rows == 0:
        return
    if len(table.rows) < n_rows or table.rows[0]._tr.tc_lst.__len__() < total_cols:
        # 调用方未正确预分配，跳过（防御）
        logger.warning("fill_multi_header: 表格行/列数不足 %dx%d", n_rows, total_cols)
        return

    # ---- 阶段一：grid 占位 ----
    # grid[r][c] = master cell ref (主格自指；合并占位指向主格)
    grid: list[list[tuple[int, int] | None]] = [
        [None] * total_cols for _ in range(n_rows)
    ]
    masters: list[tuple[int, int, int, int, str]] = []  # (r, c, rs, cs, text)

    for r, row_def in enumerate(header_rows):
        col_cursor = 0
        for cell_def in row_def:
            # 跳过已被上方 rowspan 占用的列
            while col_cursor < total_cols and grid[r][col_cursor] is not None:
                col_cursor += 1
            if col_cursor >= total_cols:
                break
            rs = max(1, int(cell_def.get("rowspan", 1)))
            cs = max(1, int(cell_def.get("colspan", 1)))
            text = str(cell_def.get("text", ""))
            # 边界裁剪
            rs = min(rs, n_rows - r)
            cs = min(cs, total_cols - col_cursor)
            for dr in range(rs):
                for dc in range(cs):
                    grid[r + dr][col_cursor + dc] = (r, col_cursor)
            masters.append((r, col_cursor, rs, cs, text))
            col_cursor += cs

    # ---- 阶段二：写文字 + merge ----
    for r, c, rs, cs, text in masters:
        master_cell = table.rows[r].cells[c]
        master_cell.text = ""
        p = master_cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(text)
        _set_run_font(run, bold=True)
        # 表头文字与表格首行不分离（多级表头逐格也写，行级 tblHeader 之外补段落级）
        _keep_with_next(p)
        # 合并会重排 tcPr（python-docx 先清空段落），故垂直居中在合并之后写
        if cs > 1:
            target = table.rows[r].cells[c + cs - 1]
            master_cell.merge(target)
        if rs > 1:
            # 合并后 master_cell 引用仍可用
            bottom = table.rows[r + rs - 1].cells[c]
            master_cell.merge(bottom)
        _set_cell_valign_center(master_cell)


def _keep_with_next(paragraph) -> None:
    """给段落写 ``w:keepNext``：标题、表头格等不单独落在页底（《Word排版规范》§4.4）。

    幂等；已存在时不重复添加。
    """
    pPr = paragraph._p.get_or_add_pPr()
    if pPr.find(qn("w:keepNext")) is None:
        pPr.append(OxmlElement("w:keepNext"))


def _set_cell_valign_center(cell) -> None:
    """单元格垂直居中（``w:vAlign="center"``，《Word排版规范》§7.5）。

    模板导出路径（``note_template_table_look``）早已写这一条，程序化路径此前不写 ⇒
    同一张表在两条路径下文字垂直位置不同。
    """
    tcPr = cell._tc.get_or_add_tcPr()
    va = tcPr.find(qn("w:vAlign"))
    if va is None:
        va = OxmlElement("w:vAlign")
        tcPr.append(va)
    va.set(qn("w:val"), "center")


def apply_gt_row_height(row, cm: float = 0.7, *, header: bool = False) -> None:
    """最小行高（atLeast 0.7cm）+ cantSplit；``header=True`` 另标记跨页重复表头。

    行高用 **atLeast** 而非 exact（2026-12-23 按《Word排版规范》§7.3 修）：exact 是固定
    高度，Word 会把超出该高度的内容**裁掉不显示**——表头文字换行、长项目名折行时数据
    直接丢失。生产默认的模板导出路径（``note_template_table_look``）一直写的是 atLeast，
    程序化路径此前写 exact，两条路径口径不一致。

    ``header=True`` 写 ``w:tblHeader``（跨页重复表头，规范 §7.1）：只有表头行该带，且 Word
    要求它们是从第 0 行起的连续行——本函数只在表头行上被这样调用。默认 False 保持
    「数据行不写 tblHeader」的原语义，既有调用方（诊断 PDF 等）不受影响。
    """
    twip = round(cm * 567)  # 1cm ≈ 567 twip；0.7cm → round(396.9) = 397
    tr = row._tr
    trPr = tr.find(qn("w:trPr"))
    if trPr is None:
        trPr = OxmlElement("w:trPr")
        tr.insert(0, trPr)

    # 移除已有 trHeight / cantSplit / tblHeader（幂等）
    for tag in ("w:trHeight", "w:cantSplit", "w:tblHeader"):
        for el in trPr.findall(qn(tag)):
            trPr.remove(el)

    trHeight = OxmlElement("w:trHeight")
    trHeight.set(qn("w:val"), str(twip))
    trHeight.set(qn("w:hRule"), "atLeast")
    trPr.append(trHeight)
    cantSplit = OxmlElement("w:cantSplit")
    trPr.append(cantSplit)
    if header:
        trPr.append(OxmlElement("w:tblHeader"))


def fmt_amount_gt(val: Any) -> str:
    """致同金额格式：空值/零值留白返回 ``""``（不返 ``"-"``）.

    与现有 ``_format_amount`` 行为差异：
        ``_format_amount(0)``    → ``"-"``
        ``fmt_amount_gt(0)``     → ``""``
        ``fmt_amount_gt(None)``  → ``""``
        ``fmt_amount_gt("")``    → ``""``
        ``fmt_amount_gt(1234.5)``→ ``"1,234.50"``

    R5.2 验收 8：空值 / 零值留白。
    """
    if val is None or val == "":
        return ""
    try:
        num = float(val)
    except (ValueError, TypeError):
        return str(val)
    if num == 0:
        return ""
    return f"{num:,.2f}"


# ── 附注 Word 列语义（spec platform-global-display-settings-closure 任务 6C）──────
#
# 改造前：`_render_table` 对所有数字一律 `fmt_amount_gt`（金额格式 + 千分位），
# 比例列被写成「1,234.50」形态、金额列在万元项目里不折算。6C 把「列语义」下沉到
# 两个渲染内核（`_render_table` 与 `note_template_table_look.render_cloned_table`），
# 两条路径用**同一套** kind/scale 判据，避免普通 Word 与 clone Word 结果不一致。


def _apply_region_policy(
    value: Any, *, kind: str, region: ExportUnitRegion | None
) -> Any:
    """按列语义决定是否折算。

    - `amount`：按 `region.divisor` 折算（Decimal `ROUND_HALF_UP` 到 0.01）；
    - `ratio`：**不折算**（比例与单位无关，只由 `ratio_scale` 决定显示形态）；
    - 其余 kind（`quantity` / `count` / `exchange_rate` / `unit_price` / `text`）：
      **不折算**（数量、次数、汇率、单价都不是「金额」）。
    - `region is None` 或 `divisor <= 1`：原样返回（既有调用方行为不变）。

    非数字（占位文本）原样返回，不中断整份导出。
    """
    if region is None or kind != "amount":
        return value
    divisor = getattr(region, "divisor", 1) or 1
    if divisor == 1:
        return value
    if value is None or (isinstance(value, str) and not value.strip()):
        return value
    try:
        from decimal import ROUND_HALF_UP, Decimal

        num = Decimal(str(value))
    except Exception:  # noqa: BLE001 — 非数字原样保留
        return value
    return float((num / Decimal(divisor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _fmt_ratio(value: Any, ratio_scale: str | None) -> str:
    """比例列显示：`percent_points` 原样（已是百分点）、`fraction` ×100 后加 `%`。

    🔴 两种刻度**不能混**：库里 0.2 表示 20% 时是 `fraction`，表示 0.2% 时是
    `percent_points`。混用会让同一张表里的比例差 100 倍。
    """
    if value is None or value == "":
        return ""
    try:
        num = float(value)
    except (ValueError, TypeError):
        return str(value)
    if num == 0:
        return ""
    if ratio_scale == "percent_points":
        return f"{num:,.2f}"
    if ratio_scale == "fraction":
        return f"{num * 100:,.2f}%"
    # 未声明刻度 ⇒ 保持改造前的金额格式（不猜）
    return f"{num:,.2f}"


def add_landscape_section(doc) -> Any:
    """章节级横向：next page section break + WD_ORIENT.LANDSCAPE.

    在文档末尾追加一个新 section（next page），将其 orientation 翻转为横向，
    并交换 page_width / page_height（python-docx 不会自动交换）。
    返回新 section 对象供后续自定义。
    """
    new_section = doc.add_section(WD_SECTION.NEW_PAGE)
    new_section.orientation = WD_ORIENT.LANDSCAPE
    # python-docx 翻转 orientation 不自动 swap width/height
    old_w, old_h = new_section.page_width, new_section.page_height
    new_section.page_width = old_h
    new_section.page_height = old_w
    return new_section


# ---------------------------------------------------------------------------
# D1 sidecar 公式/手工标记 cell tcPr 注入（R5.2 验收 46，可选渲染）
# ---------------------------------------------------------------------------


def _set_cell_shading(cell, fill_hex: str = "E6FFE6") -> None:
    """对单个 cell 注入背景色 (w:shd)，浅绿 #E6FFE6 表示公式来源."""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    # 移除已有 shd
    for shd in tcPr.findall(qn("w:shd")):
        tcPr.remove(shd)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def _set_cell_gray_borders(cell, color: str = "808080", sz: int = 4) -> None:
    """对单个 cell 注入四边灰色边框（手工标记 cell 视觉提示）."""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcBorders")):
        tcPr.remove(old)
    tcBorders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), str(sz))
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), color)
        tcBorders.append(e)
    tcPr.append(tcBorders)


# ---------------------------------------------------------------------------
# NoteWordExporter class
# ---------------------------------------------------------------------------


class NoteWordExporter:
    """附注 Word 导出引擎 — 致同标准格式

    Requirements: 4.2-4.10, 27.1-27.10
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        # Sprint 2 Task 2.2: D1 sidecar 渲染选项（export() 时被覆盖）
        self._annotate_formulas: bool = False
        self._annotate_manual: bool = False
        # Task 10.1 / Req 18.1/18.3: 交付导出时把残留公式串解析为值（附注单元通常
        # 已由 execute_note_formulas 求值为静态值，此标记作为「产物不留可重算表达式」
        # 的兜底守卫，拦截任何以 '=' 开头的公式串泄漏到交付 docx）。
        self._delivery_flatten: bool = False
        # disclosure-note-follow-actual-content R4.3: 空表省略
        import os
        self._skip_empty_tables: bool = os.getenv(
            "DISCLOSURE_EMPTY_TABLE_COLLAPSE", ""
        ).strip().lower() not in {"0", "false", "no", "off", ""}
        self._skipped_empty_tables: list[str] = []
        # spec platform-global-display-settings-closure 任务 6C：
        # 列语义（`column_kinds` / `column_ratio_scales`）与单位区域。
        # 默认 None ⇒ 保持改造前行为（所有数字按金额格式），既有调用方逐字节不变。
        self._unit_region: ExportUnitRegion | None = None
        self._base_unit_region: ExportUnitRegion | None = None
        self._column_kinds: list[str] | None = None
        self._column_ratio_scales: list[str | None] | None = None

    async def _prepare_unit_policy(
        self, project_id: UUID, unit_policy: ExportUnitPolicy | None = None
    ) -> None:
        """读取项目正式单位并准备附注表格的基础 `ExportUnitRegion`（6C）。

        个人 displayPrefs 不参与正式导出；唯一读取入口是
        `export_unit_policy_resolver.resolve_export_policy`。读取失败由 resolver
        安全回落 yuan，保持既有导出不被配置缺失阻断。
        """
        from app.services.export_unit_policy_resolver import resolve_export_policy

        if unit_policy is None:
            policy = await resolve_export_policy(self.db, project_id)
        else:
            policy = unit_policy
        self._base_unit_region = ExportUnitRegion(
            stable_id="note-document",
            measure_kind="amount",
            unit=policy.unit,
            divisor=policy.divisor,
        )

    def _table_semantics(
        self, table_data: dict
    ) -> tuple[ExportUnitRegion | None, list[str] | None, list[str | None] | None]:
        """从表数据取 6A catalog 的列语义，并绑定项目单位。"""
        base = self._base_unit_region
        region = None
        if base is not None:
            stable_id = str(
                table_data.get("table_id")
                or table_data.get("id")
                or table_data.get("stable_id")
                or "note-table"
            )
            region = base.model_copy(update={"stable_id": stable_id})
        kinds = table_data.get("column_kinds") or table_data.get("_column_kinds")
        scales = table_data.get("column_ratio_scales") or table_data.get("_column_ratio_scales")
        return region, kinds, scales

    def _col_kind(self, data_idx: int) -> str:
        """该数据列的 measure kind。未声明 ⇒ `amount`（保持改造前行为）。"""
        if not self._column_kinds:
            return "amount"
        if 0 <= data_idx < len(self._column_kinds):
            return self._column_kinds[data_idx] or "amount"
        return "amount"

    def _col_ratio_scale(self, data_idx: int) -> str | None:
        """该数据列的 ratio scale（仅 `kind == ratio` 时被 `_fmt_ratio` 使用）。"""
        if not self._column_ratio_scales:
            return None
        if 0 <= data_idx < len(self._column_ratio_scales):
            return self._column_ratio_scales[data_idx]
        return None

    def set_column_semantics(
        self,
        *,
        unit_region: ExportUnitRegion | None = None,
        column_kinds: list[str] | None = None,
        column_ratio_scales: list[str | None] | None = None,
    ) -> None:
        """声明本表的列语义（6C）。

        三个参数**全可选**：不传即保持改造前行为（所有数字按金额格式、不折算）。
        调用方（`export` 的附注路径）按 6A 的 measure catalog 传入。
        """
        self._unit_region = unit_region
        self._column_kinds = column_kinds
        self._column_ratio_scales = column_ratio_scales

    def _new_document(self) -> Document:
        """优先加载 GTNote 模板 docx；缺失时降级 Document() 兼容（Sprint 2 Task 2.2）."""
        return _new_document()

    async def export(
        self,
        project_id: UUID,
        year: int,
        template_type: str = "soe",
        report_scope: str | None = None,
        sections: list[str] | None = None,
        skip_empty: bool = False,
        annotate_formulas: bool = False,
        annotate_manual: bool = False,
        flatten_formulas: bool = False,
        mode: Literal["template", "programmatic"] = "programmatic",
        preloaded_notes: list[Any] | None = None,
        unit_policy: ExportUnitPolicy | None = None,
    ) -> BytesIO:
        """导出附注为 Word 文档（致同标准格式）

        Args:
            project_id: 项目 ID
            year: 年度
            template_type: 模板类型 (soe/listed)
            report_scope: 报表口径 standalone/consolidated；None 时从项目读取
            sections: 指定导出章节列表（None=全部）
            skip_empty: 是否跳过空章节
            annotate_formulas: D1 sidecar 渲染——公式 cell 标浅绿背景（默认关闭）
            annotate_manual:   D1 sidecar 渲染——手工 cell 标灰色边框（默认关闭）
            mode: 导出模式
                - "programmatic"（默认）：从零程序化拼装致同格式（现有行为，不变）
                - "template"：基于附注 docx 模板填充（待 Phase 0.6.2 附注模板全量
                  打标完成后启用，当前抛 NotImplementedError）

        Returns:
            BytesIO containing the docx file
        """
        if mode == "template":
            buf, _meta = await self._export_template_mode_with_meta(
                project_id,
                year,
                template_type=template_type,
                report_scope=report_scope,
                sections=sections,
                annotate_formulas=annotate_formulas,
                annotate_manual=annotate_manual,
                flatten_formulas=flatten_formulas,
                preloaded_notes=preloaded_notes,
                unit_policy=unit_policy,
            )
            return buf

        template_type = normalize_template_type(template_type)
        if report_scope is None:
            report_scope = await self._resolve_report_scope(project_id)
        report_scope = normalize_report_scope(report_scope)

        # Load notes data. 合并项目必须读企业树根节点 ConsolNoteData；单体路径保持原查询。
        notes = preloaded_notes if preloaded_notes is not None else await self._load_export_notes(
            project_id,
            year,
            template_type=template_type,
            report_scope=report_scope,
            sections=sections,
        )
        notes = [
            n for n in notes
            if note_applies_to_report_scope(n.note_section, template_type, report_scope)
            and (not sections or n.note_section in sections)
        ]

        # Filter empty sections if requested
        if skip_empty:
            notes = [
                n for n in notes
                if not self._should_skip_section(n)
            ]

        # Build document（Sprint 2 Task 2.2: 优先加载 GTNote* 模板 docx）
        doc = self._new_document()
        await self._prepare_unit_policy(project_id, unit_policy)
        # 渲染选项透传给 _render_table
        self._annotate_formulas = annotate_formulas
        self._annotate_manual = annotate_manual
        self._delivery_flatten = flatten_formulas

        self._setup_page(doc)
        self._add_title(doc, year)
        _add_toc(doc)
        doc.add_page_break()

        # Render sections
        level1_idx = 0
        level2_idx = 0
        level3_idx = 0

        for note in notes:
            section_code = note.note_section or ""
            level = self._detect_level(section_code)

            if level == 1:
                level1_idx += 1
                level2_idx = 0
                level3_idx = 0
                self._add_heading1(doc, level1_idx, note.section_title or section_code, section_code)
            elif level == 2:
                level2_idx += 1
                level3_idx = 0
                self._add_heading2(doc, level2_idx, note.section_title or section_code, section_code)
            else:
                level3_idx += 1
                self._add_heading3(doc, level3_idx, note.section_title or section_code, section_code)

            # Content
            if self._has_content(note):
                self._render_note_content(doc, note)
            else:
                # Empty section placeholder
                p = doc.add_paragraph()
                run = p.add_run("本期无此项业务。")
                _set_run_font(run)
                _set_paragraph_format(p)

        # Save
        output = BytesIO()
        doc.save(output)
        output.seek(0)
        return output

    async def export_with_meta(
        self,
        project_id: UUID,
        year: int,
        template_type: str = "soe",
        report_scope: str | None = None,
        sections: list[str] | None = None,
        skip_empty: bool = False,
        annotate_formulas: bool = False,
        annotate_manual: bool = False,
        flatten_formulas: bool = False,
        mode: Literal["template", "programmatic"] = "programmatic",
        preloaded_notes: list[Any] | None = None,
        unit_policy: ExportUnitPolicy | None = None,
    ) -> tuple[BytesIO, NoteExportMeta]:
        """与 :meth:`export` 等价，另返回章节级 :class:`NoteExportMeta`。

        交付中心用 meta 落 ``deliverable_section_state``（章节溯源 / stale 刷新 /
        回填的前提）。**additive 设计**：``export`` 的签名与返回值不变，既有 3 个
        生产调用方与大量测试零改动。

        programmatic 模式无 SECTION 块 → meta 为空壳（行为与接线前一致）。
        """
        if mode == "template":
            return await self._export_template_mode_with_meta(
                project_id,
                year,
                template_type=template_type,
                report_scope=report_scope,
                sections=sections,
                annotate_formulas=annotate_formulas,
                annotate_manual=annotate_manual,
                flatten_formulas=flatten_formulas,
                preloaded_notes=preloaded_notes,
                unit_policy=unit_policy,
            )

        buf = await self.export(
            project_id,
            year,
            template_type=template_type,
            report_scope=report_scope,
            sections=sections,
            skip_empty=skip_empty,
            annotate_formulas=annotate_formulas,
            annotate_manual=annotate_manual,
            flatten_formulas=flatten_formulas,
            mode="programmatic",
            preloaded_notes=preloaded_notes,
            unit_policy=unit_policy,
        )
        return buf, NoteExportMeta()

    async def _export_template_mode(
        self,
        project_id: UUID,
        year: int,
        *,
        template_type: str,
        report_scope: str | None,
        sections: list[str] | None,
        annotate_formulas: bool = False,
        annotate_manual: bool = False,
        flatten_formulas: bool = False,
        preloaded_notes: list[Any] | None = None,
        unit_policy: ExportUnitPolicy | None = None,
    ) -> BytesIO:
        """向后兼容薄壳：委托 :meth:`_export_template_mode_with_meta` 只取文档。"""
        buf, _meta = await self._export_template_mode_with_meta(
            project_id,
            year,
            template_type=template_type,
            report_scope=report_scope,
            sections=sections,
            annotate_formulas=annotate_formulas,
            annotate_manual=annotate_manual,
            flatten_formulas=flatten_formulas,
            preloaded_notes=preloaded_notes,
            unit_policy=unit_policy,
        )
        return buf

    async def _export_template_mode_with_meta(
        self,
        project_id: UUID,
        year: int,
        *,
        template_type: str,
        report_scope: str | None,
        sections: list[str] | None,
        annotate_formulas: bool = False,
        annotate_manual: bool = False,
        flatten_formulas: bool = False,
        preloaded_notes: list[Any] | None = None,
        unit_policy: ExportUnitPolicy | None = None,
    ) -> tuple[BytesIO, NoteExportMeta]:
        """基于附注 docx 模板填充导出（design §7 附注模板填充流程）.

        算法：
        1. manifest 解析 variant docx + 读 section_code_index.json
        2. 扫描 ``##SECTION:code##`` 块（body 级，含表格）
        3. 加载 DB notes + 裁剪状态，按 section_code（含 legacy_aliases）join
        4. §7.1 优先级判定跳过 → 删除整 SECTION 块
        5. 保留块：填 {{section:code}} / {{table:code:N}} / 渲染表格
        6. {{seq:prefix}} ← compute_section_numbers（裁剪后）
        7. 清理残留 ##SECTION:## / ##STYLE_REF:## 标记
        8. 返回 BytesIO
        """
        template_type = normalize_template_type(template_type)
        if report_scope is None:
            report_scope = await self._resolve_report_scope(project_id)
        report_scope = normalize_report_scope(report_scope)
        variant_key = build_variant_key(template_type, report_scope)

        # 1. 解析模板路径 + 载入 docx
        loader = get_template_manifest_loader()
        entry = loader.resolve_disclosure_notes(template_type, report_scope)
        if not entry.exists:
            # 绝对路径只写日志，返回给用户的消息只含模板类型与口径（spec note-word-export-entry-unification R2.5）
            logger.error("附注模板缺失: %s（variant=%s）", entry.abs_path, variant_key)
            raise NoteTemplateMissingError(template_missing_message(variant_key))
        # 6C：模板/clone 路径也使用同一项目单位。
        doc = Document(str(entry.abs_path))
        await self._prepare_unit_policy(project_id, unit_policy)
        # 渲染选项透传给 _render_table
        self._annotate_formulas = annotate_formulas
        self._annotate_manual = annotate_manual
        self._delivery_flatten = flatten_formulas

        # 索引：section_code → index entry（含 legacy_aliases）
        index_sections = _load_section_code_index(variant_key)

        # 2~5. 模板预处理 → 块与附注对应 → 删除 / 按模板结构重建（spec deliverable-trio-generation-accuracy §2）
        notes = preloaded_notes if preloaded_notes is not None else await self._load_export_notes(
            project_id,
            year,
            template_type=template_type,
            report_scope=report_scope,
            sections=sections,
            index_sections=index_sections,
        )
        notes = [
            n
            for n in notes
            if note_applies_to_report_scope(n.note_section, template_type, report_scope)
            and (not sections or n.note_section in sections)
        ]
        kept_codes, report = await self._fill_template_blocks(
            doc,
            notes,
            index_sections,
            project_id=project_id,
            year=year,
            template_type=template_type,
            report_scope=report_scope,
            selected=sections,
        )

        # 6. {{seq:prefix}} 填充（仅保留章节，design §13）
        kept_tree = [{"note_section": code} for code in kept_codes]
        seq_numbers = compute_section_numbers(
            kept_tree,
            report_scope=report_scope,
            template_type=template_type,
        )
        self._fill_seq_placeholders(doc, kept_codes, seq_numbers)

        # 6.4 Section_Anchor 写入（spec deliverable-lineage-wiring-…，需求 1.1/1.2）：
        # 隐藏书签 bookmarkStart 落在块首标记**前**、bookmarkEnd 落在块尾标记**后**，
        # 故 step7 清掉标记段落后，锚点区间恰好覆盖章节内部内容 —— 这是标记清理后
        # 唯一可用的章节定位手段（回填 / 增量刷新 / 溯源全部依赖它）。
        # 只对 kept_codes 写（裁剪章节不写，需求 1.1）；写入不改变可见文字（需求 1.3）。
        # 必须在 6.5 内容控件注入之前：注入只包 elements[1:-1]（标记之间），书签在
        # 标记之外，两者互不吞并（已由 test_section_anchor_scan 实证）。
        anchor_map: dict[str, str] = {}
        rendered_block_hashes: dict[str, str] = {}
        try:
            from app.services.section_anchor_utils import (
                SectionBlock as _AnchorSectionBlock,
            )
            from app.services.section_anchor_utils import (
                block_text_hash,
                write_section_anchors,
            )

            kept_set = set(kept_codes)
            post_blocks: list[Any] = []
            seen: set[str] = set()
            for b in scan_section_blocks(doc):
                if b.section_code in kept_set and b.section_code not in seen:
                    seen.add(b.section_code)
                    post_blocks.append(b)

            # Rendered_Block_Hash 在标记清理前按块内正文段落算（block_text_hash 内部
            # 排除 ## 标记行），与 refresh 侧人工编辑检测共用同一函数，禁各写一份。
            rendered_block_hashes = {
                b.section_code: block_text_hash(b.elements) for b in post_blocks
            }
            anchor_map = write_section_anchors(
                doc,
                [
                    _AnchorSectionBlock(
                        section_code=b.section_code,
                        open_el=b.open_el,
                        close_el=b.close_el,
                    )
                    for b in post_blocks
                ],
            )
        except Exception:  # noqa: BLE001 — 锚点写入失败不阻断导出（需求 1.6）
            logger.warning(
                "section anchor write failed, deliverable will lack lineage anchors",
                exc_info=True,
            )

        # 6.5 内容控件化（灰度 DELIVERABLE_LINEAGE_CONTENT_CONTROL_ENABLED）：
        # 为每节「标记之间的内部内容」注入 Block Content Control（Tag=sec_xxx，与 note
        # bookmark 并存），供前端 OnlyOffice 连接器实现真·光标跟随溯源。
        # 必须在 step7 标记清理前、seq 填充后；只包内部内容，开闭标记留 body 级供 step7 清理。
        # 关闭时完全跳过 → 输出与引入前逐字节等价（零回归）。
        if settings.DELIVERABLE_LINEAGE_CONTENT_CONTROL_ENABLED:
            try:
                from app.services.content_control_injector import (
                    inject_content_controls_for_blocks,
                )

                inject_content_controls_for_blocks(doc, scan_section_blocks(doc))
            except Exception:  # noqa: BLE001 — 注入失败不阻断导出
                logger.warning(
                    "content control injection failed, skipped", exc_info=True
                )

        # 7. 清理残留标记
        remove_section_markers(doc)
        # 7.5 防御网：清除任何未被填充的 {{section/table/seq:..}} 占位符（未匹配章节
        #     / variant 口径不一致等边界），保证交付文档永不泄漏原始 token。
        leaked = _strip_residual_note_placeholders(doc)
        if leaked:
            logger.warning(
                "note_word_exporter: 清除 %d 处残留占位符段落（存在未匹配章节，"
                "请核对 Project.template_type 与附注生成口径是否一致）",
                leaked,
            )
        # 7.6 Rendered_Block_Hash 以交付件最终内容为准（第 27 组）：6.4 算哈希时块里还有 7 / 7.5 要清掉的
        #     占位符 ⇒ 没动过的块被增量刷新的人工编辑检测、回填的「交付后改过」判据当成人工改过。按锚点重取块再算
        if rendered_block_hashes:
            try:
                from app.services.section_anchor_utils import block_text_hash, resolve_section_blocks

                # 键是真实章节码 ⇒ 必须传 known_codes：逆映射把「九、1、或有负债」反解成「九、1_或有负债」，
                # 这类块的哈希会一直停在 6.4（含要清掉的占位符），没动过也被当成人工改过
                locate_mode, final_blocks = resolve_section_blocks(doc, known_codes=rendered_block_hashes)
                if locate_mode == "anchor":
                    for b in final_blocks:
                        if b.section_code in rendered_block_hashes:
                            rendered_block_hashes[b.section_code] = block_text_hash(list(b.elements))
            except Exception:  # noqa: BLE001 — 重算失败保留 6.4 的值，不阻断导出
                logger.warning("rendered block hash recompute failed", exc_info=True)

        # 8. 输出
        output = BytesIO()
        doc.save(output)
        output.seek(0)
        return output, NoteExportMeta(
            kept_codes=list(kept_codes),
            anchor_map=anchor_map,
            rendered_block_hashes=rendered_block_hashes,
            variant_key=variant_key,
            delivery_warnings=report.warnings(),
        )

    async def _fill_template_blocks(
        self,
        doc: Document,
        notes: list[DisclosureNote],
        index_sections: list[dict[str, Any]],
        *,
        project_id: UUID,
        year: int,
        template_type: str,
        report_scope: str,
        selected: list[str] | None,
    ) -> tuple[list[str], Any]:
        """模板块 ↔ 库内附注：删除 / 按模板结构重建（实现见 ``note_template_export_fill.fill_template_blocks``）。

        此处只读项目值（页眉页脚占位、报表行金额）并注入导出器依赖：按调用时的本模块名传入，
        测试 monkeypatch ``should_skip_empty_section`` / ``note_applies_to_report_scope`` 照旧生效。
        """
        from app.services.note_deliverable_outline import load_fs_row_amounts
        from app.services.note_template_export_fill import (
            TemplateFillHooks,
            fill_template_blocks,
            template_header_values,
        )

        return fill_template_blocks(
            self,
            doc,
            notes,
            index_sections,
            hooks=TemplateFillHooks(
                scan_blocks=scan_section_blocks,
                delete_block=delete_section_block,
                applies_to_scope=note_applies_to_report_scope,
                skip_fn=should_skip_empty_section,
                run_style=_template_body_run_style,
            ),
            header_values=await template_header_values(self.db, project_id, year),
            fs_amounts=await load_fs_row_amounts(self.db, project_id, year),
            template_type=template_type,
            report_scope=report_scope,
            selected=selected,
        )

    def _fill_section_block(
        self, doc: Document, block, note: DisclosureNote
    ) -> None:
        """填充保留章节块内的 {{section:code}} / {{table:code:N}} 占位符 + 渲染表格.

        说明：当前 GT 模板（Phase 0.6.2 打标）章节块内多为参考标题 + 指引段，
        通常**无** {{section}}/{{table}} 占位符——此时不强行注入，保留模板原貌；
        仅当模板含占位符时才填充（兼容更完整的预备模板与测试夹具）。
        """
        from docx.text.paragraph import Paragraph
        from docx.oxml.ns import qn as _qn

        code = block.section_code
        text_content = (getattr(note, "text_content", None) or "").strip()

        # 收集块内段落（仅 <w:p>）
        p_tag = _qn("w:p")
        paragraphs = [
            Paragraph(el, doc) for el in block.elements if el.tag == p_tag
        ]

        section_token = f"{{{{section:{code}}}}}"
        for para in paragraphs:
            ptext = para.text or ""
            if section_token in ptext:
                if ptext.strip() == section_token and text_content:
                    # 占位段原位按块渲染，其余块插在其后（design §5.5；四版模板占位均独占一段）。
                    # 纯文字同样按编辑器口径（markdown）渲染（第 22 组：首版纯文字原样一段，表格成竖线）
                    fill_paragraph_with_note_text(para, text_content, run_style=_body_run_style)
                    continue
                # 与其它文字同段：按渲染后的文字投影替换，不留标签 / markdown 记号
                new_text = ptext.replace(section_token, note_text_plain(note_text_to_html(text_content)))
                para.clear()
                if new_text:
                    run = para.add_run(new_text)
                    _set_run_font(run)

        # {{table:code:N}} → 渲染对应表（多表按 index 对齐）
        tables_to_render = self._note_tables(note)
        table_re = re.compile(
            r"\{\{table:" + re.escape(code) + r"(?::(\d+))?\}\}"
        )
        for para in paragraphs:
            m = table_re.search(para.text or "")
            if not m:
                continue
            idx = int(m.group(1)) if m.group(1) else 0
            para.clear()
            if 0 <= idx < len(tables_to_render):
                tbl = tables_to_render[idx]
                # 空表 → 无业务段落（§7.1 ⑤）
                if get_table_render_mode(tbl) == "no_business_paragraph":
                    run = para.add_run("本期无此项业务。")
                    _set_run_font(run)
                else:
                    self._render_table_at(doc, para, tbl)

    def _effective_table_data(self, note: DisclosureNote) -> dict | None:
        """返回投影后的 table_data：workpaper 来源记录把 sub_table_data + _sub_table_columns
        投影为 _tables 后与模块渲染一致（spec disclosure-table-sync-convergence Req1.2/Property12）。

        委托到共享纯函数 ``note_content_utils.effective_table_data``（单一真源，与
        ``disclosure_engine`` 的 ``has_data`` 判定同口径，防漂移）。非 workpaper 来源 /
        投影为空 → 原样返回 table_data（导出行为不变）；投影失败降级不阻断导出。
        """
        return _shared_effective_table_data(getattr(note, "table_data", None))

    def _note_tables(self, note: DisclosureNote) -> list[dict]:
        """返回 note 的表列表（多表 _tables 数组优先，降级单表）.

        过滤掉 export_enabled=false 的表格（用户可在前端选择哪些表导出）。
        workpaper 来源记录先经投影得到 _tables（与模块渲染一致）。

        🔴 空表默认省略（disclosure-note-follow-actual-content R4.3）：
        投影后的表经 `is_empty_table` 判定为空 → 跳过导出（被省略表名记入
        `self._skipped_empty_tables` 供导出摘要消费）。只在灰度开关开启时生效。

        🔴 空表头补齐（与前端 get_note_detail 读时投影一致）：历史生成/模板绑定合并
        路径产出的部分 table_data 出现 ``headers: []`` 但 rows 非空（每行带 values +
        ``_cell_meta[col].semantic`` 列语义）。``_render_table`` 遇空表头直接 return →
        科目注释"有数据却空白"。此处对每张表调 ``project_headers`` 从行语义派生中文表头，
        使数据列可渲染（读时派生，不改存量；与前端 note_header_projector 同一纯函数）。
        """
        from app.services.note_header_projector import project_headers
        from app.services.note_empty_table_detector import is_empty_table

        td = self._effective_table_data(note)
        if not isinstance(td, dict):
            return []
        tables = td.get("_tables") or [td]
        from app.services.note_export_table_merge import merge_export_tables

        tables = merge_export_tables(getattr(note, "table_data", None), tables)
        section_number = getattr(note, "note_section", None)
        source_template = getattr(note, "source_template", None)
        result: list[dict] = []
        for idx, t in enumerate(tables):
            if not isinstance(t, dict) or not t.get("export_enabled", True):
                continue
            # 模板表头优先（列数匹配才套用），语义派生兜底 —— 与模块渲染同一纯函数
            projected = project_headers(
                t,
                section_number=section_number,
                source_template=source_template,
                table_index=idx,
            )
            final = projected if projected is not None else t
            # 空表省略（R4.3）：灰度开关 + 空表判定
            if self._skip_empty_tables and is_empty_table(final.get("rows"), final.get("columns")):
                self._skipped_empty_tables.append(str(final.get("name") or f"表{idx + 1}"))
                continue
            result.append(final)
        # 期间层（spec note-pull-header-formula-closure R4）：底稿按期间并列的表合成、最上层期间加回表头
        return apply_period_layout(result, source_template, section_number)

    def _render_table_at(self, doc: Document, anchor_para, table_data: dict) -> None:
        """在 anchor 段落处渲染表格（复用 _render_table，再把它追加的块原样移到锚点之后）.

        ``_render_table`` 经 ``doc.add_table`` / ``doc.add_paragraph`` 把「表 + 表后空段」追加在正文末尾
        （``w:sectPr`` 之前）⇒ 按位置取 body 末尾新增的那几个块，按原顺序移到锚点后。
        🔴 首版按 ``id(t._tbl)`` 认新表：lxml 元素代理用完即回收、id 会被复用 ⇒ 已放好的表被当新表挪走、
        新表被当旧表留在文末（第 22 组真实导出实测：模板模式表总数不变，和平 29 / 安徽 30 / 医疗器械 30 /
        华氏 31 / 宜宾 7 张表位置不对）；且只挪表，表后空段全留在文末（和平文末堆 25 个空段）。
        """
        body = doc.element.body
        count_before = len(body)
        self._render_table(doc, table_data)
        added = len(body) - count_before
        end = len(body) - (1 if len(body) and body[-1].tag == qn("w:sectPr") else 0)
        anchor_el = anchor_para._p
        for el in list(body)[end - added:end]:
            body.remove(el)
            anchor_el.addnext(el)
            anchor_el = el

    def _fill_seq_placeholders(
        self, doc: Document, kept_codes: list[str], seq_numbers: dict[str, str]
    ) -> None:
        """填充 {{seq:prefix}} 占位符为重算后的运行编号（design §13）.

        ``seq_numbers`` 键为完整 note_section（如 ``八、1`` → ``"1"``）。
        模板中的 ``{{seq:八}}`` 出现在某个章节块内 → 用该块 section_code 的编号；
        组内仅 1 条不编号（compute_section_numbers 已处理），此时替换为空串。
        """
        from docx.text.paragraph import Paragraph
        from docx.oxml.ns import qn as _qn

        # 重新扫描块（删除后元素已变）
        blocks = scan_section_blocks(doc)
        p_tag = _qn("w:p")
        seq_re = re.compile(r"\{\{seq:([^}]+)\}\}")
        for block in blocks:
            number = seq_numbers.get(block.section_code, "")
            for el in block.elements:
                if el.tag != p_tag:
                    continue
                para = Paragraph(el, doc)
                ptext = para.text or ""
                if "{{seq:" not in ptext:
                    continue
                new_text = seq_re.sub(number, ptext)
                if new_text != ptext:
                    para.clear()
                    if new_text:
                        run = para.add_run(new_text)
                        _set_run_font(run)

    async def preview_html(self, project_id: UUID, year: int) -> str:
        """Generate HTML preview of notes.

        Requirements: 4.10, 27.10
        """
        notes = await self._load_notes(project_id, year)

        html_parts = ['<div class="note-preview" style="font-family: 仿宋_GB2312, FangSong; font-size: 12pt;">']
        html_parts.append('<h1 style="text-align:center;">财务报表附注</h1>')
        html_parts.append(f'<p style="text-align:center;">（{year}年度）</p>')

        level1_idx = 0
        level2_idx = 0
        level3_idx = 0

        for note in notes:
            level = self._detect_level(note.note_section or "")
            title = note.section_title or note.note_section or ""

            if level == 1:
                level1_idx += 1
                level2_idx = 0
                level3_idx = 0
                prefix = f"{_CN_NUMBERS[level1_idx - 1]}、" if level1_idx <= len(_CN_NUMBERS) else f"{level1_idx}、"
                html_parts.append(f'<h2 style="font-weight:bold;">{prefix}{title}</h2>')
            elif level == 2:
                level2_idx += 1
                level3_idx = 0
                prefix = _CN_NUMBERS_PAREN[level2_idx - 1] if level2_idx <= len(_CN_NUMBERS_PAREN) else f"（{level2_idx}）"
                html_parts.append(f'<h3>{prefix}{title}</h3>')
            else:
                level3_idx += 1
                html_parts.append(f'<h4>{level3_idx}. {title}</h4>')

            if self._has_content(note):
                if note.text_content:
                    html_parts.append(f'<p>{note.text_content}</p>')
                if note.table_data:
                    # Sprint 0 / Task 0.3 P0 修复：HTML 预览也支持多表
                    # 过滤 export_enabled=false（用户选择不导出的表格）
                    # workpaper 来源经投影（与模块渲染一致）
                    tables_to_render = self._note_tables(note)
                    for tbl in tables_to_render:
                        if not isinstance(tbl, dict):
                            continue
                        if len(tables_to_render) > 1 and tbl.get("name"):
                            html_parts.append(f'<h5 style="margin:8px 0 4px;font-weight:bold;">{tbl["name"]}</h5>')
                        html_parts.append(self._table_to_html(tbl))
            else:
                html_parts.append('<p style="color:#999;">本期无此项业务。</p>')

        html_parts.append('</div>')
        return "\n".join(html_parts)

    # -----------------------------------------------------------------------
    # Private methods
    # -----------------------------------------------------------------------

    async def _resolve_report_scope(self, project_id: UUID) -> str:
        from app.models.core import Project

        result = await self.db.execute(
            sa.select(Project.report_scope).where(
                Project.id == project_id,
                Project.is_deleted == sa.false(),
            )
        )
        row = result.scalar_one_or_none()
        return normalize_report_scope(row if isinstance(row, str) else None)

    async def _load_export_notes(
        self,
        project_id: UUID,
        year: int,
        *,
        template_type: str,
        report_scope: str,
        sections: list[str] | None = None,
        index_sections: list[dict[str, Any]] | None = None,
    ) -> list[Any]:
        """按项目口径加载 Word 导出章节；合并项目只读企业树根节点。"""
        if report_scope != "consolidated":
            return await self._load_notes(project_id, year, sections)

        from app.services.consol_note_export_adapter import (
            load_root_consol_export_notes,
        )

        if index_sections is None:
            index_sections = _load_section_code_index(
                build_variant_key(template_type, report_scope)
            )
        return await load_root_consol_export_notes(
            self.db,
            project_id,
            year,
            template_type=template_type,
            index_sections=index_sections,
            selected_sections=sections,
        )

    async def _load_notes(
        self, project_id: UUID, year: int, sections: list[str] | None = None
    ) -> list[DisclosureNote]:
        """Load notes from database.

        排序铁律：必须按 ``sort_order``（章节序号，99/100/199/200...）排序，
        **不可**按 ``note_section`` 字符串排序——中文章节号（一/二/七/九...）的
        Unicode 码点序与审计章节顺序不一致（"七"<"三"<"九"<"二"），字符串排序会
        导致导出 Word 章节顺序完全乱套。sort_order 相同/缺失时用 note_section 兜底。
        """
        q = sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            DisclosureNote.is_deleted == sa.false(),
        ).order_by(
            DisclosureNote.sort_order.asc().nulls_last(),
            DisclosureNote.note_section,
        )

        result = await self.db.execute(q)
        notes = list(result.scalars().all())

        if sections:
            notes = [n for n in notes if n.note_section in sections]

        return notes

    def _has_content(self, note: DisclosureNote) -> bool:
        """Check if a note section has any content.

        委托到共享纯函数 ``note_content_utils.note_has_data``（单一真源，与
        ``disclosure_engine.get_notes_tree`` 的 ``has_data`` 标记同口径，防"树标记≠导出结果"
        漂移；spec disclosure-notes-selective-generation）。判定逻辑与原实现逐字节等价，
        额外前置 ``is_empty``(not_applicable) 短路返回 False——与 ``should_skip_empty_section``
        对 is_empty 章节的处理一致（is_empty=本期无此项业务，视为无内容）。
        """
        return _shared_note_has_data(note)

    def _note_to_skip_dict(self, note: DisclosureNote) -> dict:
        """将 DisclosureNote ORM 转为 should_skip_empty_section 所需 dict 形状.

        字段：is_deleted / status / is_empty / text_content / table_data。
        status 为枚举时取其 value（与 design §7.1 'not_applicable' 字符串比较一致）。
        缺失属性用 getattr 默认值兜底（兼容测试用 Fake 对象）。
        """
        status = getattr(note, "status", None)
        status_value = getattr(status, "value", status)  # 枚举 → str
        return {
            "is_deleted": getattr(note, "is_deleted", False),
            "status": status_value,
            "is_empty": getattr(note, "is_empty", False),
            "text_content": getattr(note, "text_content", None),
            "table_data": getattr(note, "table_data", None),
        }

    def _should_skip_section(self, note: DisclosureNote) -> bool:
        """判断章节在 skip_empty 模式下是否应跳过（design §7.1 ①~④）.

        复用 `should_skip_empty_section`（不重复实现裁剪逻辑）。
        """
        return should_skip_empty_section(self._note_to_skip_dict(note))

    def _detect_level(self, section_code: str) -> int:
        """Detect heading level — delegated to note_section_catalog (唯一规则)."""
        return detect_heading_level(section_code)

    def _setup_page(self, doc: Document):
        """Set up page margins and orientation per 致同 standard."""
        section = doc.sections[0]
        section.page_width = Cm(21)  # A4
        section.page_height = Cm(29.7)
        section.orientation = WD_ORIENT.PORTRAIT
        section.top_margin = PAGE_MARGINS["top"]
        section.bottom_margin = PAGE_MARGINS["bottom"]
        section.left_margin = PAGE_MARGINS["left"]
        section.right_margin = PAGE_MARGINS["right"]
        section.header_distance = HEADER_MARGIN
        section.footer_distance = FOOTER_MARGIN

        # Add page number footer
        _add_page_number_footer(section)

    def _add_title(self, doc: Document, year: int):
        """Add document title."""
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run("财务报表附注")
        run.font.name = BODY_FONT
        run.font.size = Pt(16)
        run.bold = True
        # East Asian font
        rPr = run._r.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.insert(0, rFonts)
        rFonts.set(qn("w:eastAsia"), BODY_FONT)

        p2 = doc.add_paragraph()
        p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run2 = p2.add_run(f"（{year}年度）")
        _set_run_font(run2, size=Pt(14))

    def _add_heading1(self, doc: Document, idx: int, title: str, section_code: str):
        """Add level 1 heading: 一、二、三... (bold)"""
        prefix = f"{_CN_NUMBERS[idx - 1]}、" if idx <= len(_CN_NUMBERS) else f"{idx}、"
        p = doc.add_paragraph()
        run = p.add_run(f"{prefix}{title}")
        _set_run_font(run, bold=True, size=HEADING1_FONT_SIZE)
        _set_paragraph_format(p, space_before=Pt(6))
        # 标题不单独落在页底（《Word排版规范》§4.4）
        _keep_with_next(p)
        _set_outline_level(p, 1)
        _add_bookmark(p, f"note_section_{section_code}")

    def _add_heading2(self, doc: Document, idx: int, title: str, section_code: str):
        """Add level 2 heading: （一）（二）..."""
        prefix = _CN_NUMBERS_PAREN[idx - 1] if idx <= len(_CN_NUMBERS_PAREN) else f"（{idx}）"
        p = doc.add_paragraph()
        run = p.add_run(f"{prefix}{title}")
        _set_run_font(run, size=HEADING2_FONT_SIZE)
        _set_paragraph_format(p)
        _keep_with_next(p)
        _set_outline_level(p, 2)
        _add_bookmark(p, f"note_section_{section_code}")

    def _add_heading3(self, doc: Document, idx: int, title: str, section_code: str):
        """Add level 3 heading: 1. 2. 3."""
        p = doc.add_paragraph()
        run = p.add_run(f"{idx}. {title}")
        _set_run_font(run, size=HEADING3_FONT_SIZE)
        _set_paragraph_format(p)
        _keep_with_next(p)
        _set_outline_level(p, 3)
        _add_bookmark(p, f"note_section_{section_code}")

    def _render_note_content(self, doc: Document, note: DisclosureNote):
        """Render note content (text + tables).

        Sprint 0 / Task 0.3 P0 修复：
        - 优先取 table_data._tables 数组逐张渲染（多表章节如固定资产 5 表 / 应收票据 12 表）
        - 多表章节加 H4 表名标题（如有 name 字段）
        - 空 header 列裁剪（headers 中的空字符串占位过滤掉）
        - 兼容老结构：无 _tables 时降级到单表渲染
        """
        # Text content：HTML 与纯文字同一渲染（段落 / 列表 / 表格；纯文字先按编辑器口径转 HTML）—— design §5.5
        # 交付过滤（spec deliverable-trio-generation-accuracy §2.6）：大模型提示 / 编制指引 / 重复标题不进交付件
        from app.services.note_deliverable_filter import make_block_filter

        append_note_text(doc, note.text_content, run_style=_body_run_style, paragraph_style=_set_paragraph_format,
                         block_filter=make_block_filter(note))

        # 章节级 guidance（note-per-table-guidance Phase 4）：在所有表格前输出一次，
        # 灰色小字斜体区分正文。此前完全不渲染（grep guidance 零命中），属既有缺陷补齐。
        section_guidance = getattr(note, "guidance_text", None)
        if section_guidance and section_guidance.strip():
            _add_guidance_paragraph(doc, section_guidance)

        # Table data
        if not note.table_data or not isinstance(note.table_data, dict):
            return

        # 优先取 _tables 数组（多表章节）；老结构降级到单表
        # 过滤 export_enabled=false 的表格（用户可选择不导出特定表格）
        # workpaper 来源经投影得到 _tables（与模块渲染一致，Property12）
        tables_to_render = self._note_tables(note)

        for tbl in tables_to_render:
            if not isinstance(tbl, dict):
                continue
            # 多表章节加表名 H4 标题
            if len(tables_to_render) > 1 and tbl.get("name"):
                p = doc.add_paragraph()
                run = p.add_run(str(tbl["name"]))
                _set_run_font(run, bold=True, size=HEADING3_FONT_SIZE)
                _set_paragraph_format(p, space_before=Pt(6))
                _keep_with_next(p)
            # 表格级 guidance（note-per-table-guidance Phase 4）：渲染该表前输出
            # 其 _tables[n].guidance，灰色小字斜体区分正文。
            tbl_guidance = tbl.get("guidance")
            if tbl_guidance and str(tbl_guidance).strip():
                _add_guidance_paragraph(doc, str(tbl_guidance))
            self._render_table(doc, tbl)

    def _render_table(
        self,
        doc: Document,
        table_data: dict,
        *,
        unit_region: ExportUnitRegion | None = None,
        column_kinds: list[str] | None = None,
        column_ratio_scales: list[str | None] | None = None,
    ):
        """Render a table with 致同 standard formatting.

        Sprint 0 / Task 0.3 P0 修复：
        - 空 header 列裁剪：headers 中的空字符串占位过滤掉（v2 模板治理前的兼容措施）
        - 列裁剪后同步裁 cells 数据，避免索引越界

        Sprint 2 Task 2.2 增强：
        - 应用 ``apply_gt_three_line`` 三线表（替代旧 _set_table_borders/_set_row_bottom_border 调用）
        - 每行调 ``apply_gt_row_height(cm=0.7)`` 固定行高 + cantSplit + 关闭标题行重复
        - D1 sidecar 渲染：``self._annotate_formulas`` / ``self._annotate_manual`` 控制公式 / 手工 cell 视觉
        """
        headers_raw = table_data.get("headers", [])
        rows = table_data.get("rows", [])

        # 6C：调用方可显式传入三个参数；普通路径未传时从 table_data + 项目策略派生。
        if unit_region is None and column_kinds is None and column_ratio_scales is None:
            derived_region, derived_kinds, derived_scales = self._table_semantics(table_data)
            unit_region = derived_region or self._unit_region
            column_kinds = derived_kinds if derived_kinds is not None else self._column_kinds
            column_ratio_scales = (
                derived_scales
                if derived_scales is not None
                else self._column_ratio_scales
            )
        self.set_column_semantics(
            unit_region=unit_region,
            column_kinds=column_kinds,
            column_ratio_scales=column_ratio_scales,
        )

        # 可扩位行（`row_type=expandable`）是「此处可增行」的位置标记、没有披露内容
        # ⇒ 不渲染成可见数据行（note-template-columns-and-legacy-snapshot-closure
        # Property 33）。判据复用投影器的单一真源谓词，不另写一份。
        # additive：落地前全库 expandable 计数为 0 ⇒ 对存量交付件是空操作。
        if isinstance(rows, list):
            rows = [r for r in rows if not _is_zero_visible_row(r)]

        if not headers_raw or not rows:
            return

        # CP-02 修复：有多级表头（_column_groups / multi_header）时空标题是合并结构占位，
        # 不能裁掉——否则上市六列变两列、金额叶子全丢。只在无分组的扁平表中裁废占位列。
        column_groups = table_data.get("_column_groups")
        has_multi_header = isinstance(column_groups, list) and len(column_groups) > 0
        has_raw_multi = isinstance(table_data.get("multi_header"), list) and len(table_data.get("multi_header", [])) > 0
        # ≥ 3 层表头 / 期间层（合成表、加了期间）：N 行表头（spec note-pull-header-formula-closure R4）
        n_level_defs = export_header_defs(table_data)

        if has_multi_header or has_raw_multi or n_level_defs:
            # 多级表头：保留全部列，空标题是合并子表头占位
            valid_indices = list(range(len(headers_raw)))
        else:
            # 扁平表头：裁掉真正空白的废占位列（v2 模板治理前的兼容）
            valid_indices = [i for i, h in enumerate(headers_raw) if h and str(h).strip()]
        if not valid_indices:
            return
        headers = [headers_raw[i] for i in valid_indices]

        num_cols = len(headers)
        # 多级表头逐行定义：两层分组 = 两行；≥ 3 层 / 期间层 = N 行；扁平表头 = None（一行）
        header_defs = n_level_defs or (_build_two_level_header_rows(headers, column_groups) if has_multi_header else None)
        num_rows = len(rows) + (len(header_defs) if header_defs else 1)

        table = doc.add_table(rows=num_rows, cols=num_cols)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER

        # Sprint 2 Task 2.2: 致同三线表（顶/底 1pt + 表头 cell tcBorders.bottom 1/2pt + 其他 nil）
        apply_gt_three_line(table)

        if header_defs:
            # 多级表头：用 fill_multi_header 渲染合并单元格
            fill_multi_header(table, header_defs, num_cols)
            for r in range(len(header_defs)):
                apply_gt_row_height(table.rows[r], cm=0.7, header=True)
            data_start_row = len(header_defs)
        else:
            # 单级扁平表头
            header_row = table.rows[0]
            for i, h in enumerate(headers):
                cell = header_row.cells[i]
                cell.text = ""
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run(str(h))
                _set_run_font(run, bold=True)
                _keep_with_next(p)
                _set_cell_valign_center(cell)
            apply_gt_row_height(header_row, cm=0.7, header=True)
            data_start_row = 1

        # 表级 sidecar 数据（D1）：_formulas / _cell_modes 优先取 row 级
        formulas_index: dict[tuple[int, int], dict[str, Any]] = {}
        for f in (table_data.get("_formulas") or []):
            if isinstance(f, dict) and "row" in f and "col" in f:
                formulas_index[(int(f["row"]), int(f["col"]))] = f

        # Data rows
        from app.services.note_template_column_plan import kind_index

        for r_idx, row in enumerate(rows):
            label = row.get("label", "")
            values = row.get("values", [])
            cells_data = row.get("cells", values)
            cell_modes = row.get("_cell_modes") or []

            data_row = table.rows[r_idx + data_start_row]
            apply_gt_row_height(data_row, cm=0.7)

            # First column: label
            cell0 = data_row.cells[0]
            cell0.text = ""
            p0 = cell0.paragraphs[0]
            run0 = p0.add_run(str(label))
            _set_run_font(run0)
            _set_cell_valign_center(cell0)

            # Data columns: amounts right-aligned with Arial Narrow
            # 按 valid_indices[1:] 取数（跳过 label 列），避免 cells_data 索引与显示列错位
            for display_col_idx, original_col_idx in enumerate(valid_indices[1:], start=1):
                # cells_data 通常对齐 headers_raw[1:]（去掉首列 label），按原始索引-1 取
                data_idx = original_col_idx - 1
                if data_idx >= len(cells_data):
                    break
                val = cells_data[data_idx]
                cell = data_row.cells[display_col_idx]
                cell.text = ""
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT

                # Extract value
                if isinstance(val, dict):
                    cell_val = val.get("value", val.get("manual_value", 0))
                else:
                    cell_val = val

                # Task 10.1 / Req 18.1/18.3: 交付导出兜底——附注单元应已由
                # execute_note_formulas 求值为静态值；若仍有 '=' 开头的公式串泄漏，
                # 以其携带的最近计算值降级，并记入导出日志（不把可重算表达式写入产物）。
                if self._delivery_flatten and isinstance(cell_val, str) and cell_val.startswith("="):
                    last_computed = val.get("value") if isinstance(val, dict) else None
                    logger.warning(
                        "附注交付导出悬空/未求值公式：%r（row=%d col=%d），以最近计算值 %r 降级导出",
                        cell_val,
                        r_idx,
                        data_idx,
                        last_computed,
                    )
                    cell_val = last_computed if isinstance(last_computed, (int, float)) else ""

                # Sprint 2 Task 2.2: 使用 fmt_amount_gt（空/零留白）替代 _format_amount（"-"）
                #
                # spec platform-global-display-settings-closure 任务 6C：
                # 按**列语义**决定折算与刻度 —— 只有 `amount` 执行 policy divisor，
                # `ratio` 按 `ratio_scale` 决定 ×100（percent_points）还是原样（fraction），
                # 其余 kind（quantity/count/exchange_rate/unit_price/text）**不折算**。
                # 改造前这里对所有数字一律 `fmt_amount_gt`（金额格式 + 千分位），
                # 比例列会被写成「1,234.50」这种金额形态。
                _pos = kind_index(original_col_idx, len(self._column_kinds or []), len(headers_raw))
                _kind = self._col_kind(data_idx if _pos is None else _pos)
                _formatted_value = _apply_region_policy(
                    cell_val, kind=_kind, region=self._unit_region
                )
                _scale_pos = kind_index(original_col_idx, len(self._column_ratio_scales or []), len(headers_raw))
                formatted = (
                    fmt_amount_gt(_formatted_value)
                    if _kind in ("amount", "quantity", "count", "exchange_rate", "unit_price")
                    else _fmt_ratio(_formatted_value, self._col_ratio_scale(data_idx if _scale_pos is None else _scale_pos))
                )
                run = p.add_run(formatted)
                # 数字走 Arial Narrow + 中文 eastAsia=仿宋
                if _is_amount(cell_val):
                    apply_gt_dual_font(run)
                else:
                    _set_run_font(run)
                _set_cell_valign_center(cell)

                # D1 sidecar 渲染：公式 / 手工标记（默认两者都关）
                if self._annotate_formulas and (r_idx, data_idx) in formulas_index:
                    _set_cell_shading(cell, fill_hex="E6FFE6")
                if self._annotate_manual and data_idx < len(cell_modes) and cell_modes[data_idx] == "manual":
                    _set_cell_gray_borders(cell)

        # Add spacing after table
        doc.add_paragraph()

    def _table_to_html(self, table_data: dict) -> str:
        """Convert table data to HTML for preview."""
        headers = table_data.get("headers", [])
        rows = table_data.get("rows", [])

        if not headers:
            return ""

        html = ['<table style="border-collapse:collapse; width:100%; margin:8px 0; border-top:1px solid #000; border-bottom:1px solid #000;">']
        # Header
        html.append('<tr style="border-bottom:0.5px solid #000;">')
        for h in headers:
            html.append(f'<th style="padding:4px 8px; text-align:center; font-weight:bold;">{h}</th>')
        html.append('</tr>')

        # Rows
        for row in rows:
            html.append('<tr>')
            label = row.get("label", "")
            html.append(f'<td style="padding:4px 8px;">{label}</td>')
            values = row.get("values", [])
            cells_data = row.get("cells", values)
            for val in cells_data:
                if isinstance(val, dict):
                    cell_val = val.get("value", val.get("manual_value", 0))
                else:
                    cell_val = val
                formatted = _format_amount(cell_val)
                html.append(f'<td style="padding:4px 8px; text-align:right; font-family:Arial Narrow;">{formatted}</td>')
            html.append('</tr>')

        html.append('</table>')
        return "\n".join(html)
