"""附注模板模式表格外观（spec ``deliverable-trio-generation-accuracy`` §2.4；由 ``note_template_block_fill`` 拆出）。

``NoteWordExporter._render_table`` 产出的表套模板样例表外观：表属性、列宽（金额列按最长数值放宽）、字号（样例表
字号 / 宽表 9 磅 / 放不下 8 磅）、最小行高、表头行重复、合计行加粗。只在模板模式用，程序化导出（R5.2 口径）不动。
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from app.services.note_template_docx_base import (
    _raw_text,
    _text,
    _W_P,
)

__all__ = [
    "apply_template_table_look",
    "plan_row_prototypes",
    "render_cloned_table",
    "sample_leaf_columns",
    "lib_leaf_columns",
]

_TOTAL_RE = re.compile(r"^(?:合\s*计|小\s*计|总\s*计)")
#: 模板正文宽度（twip）：A4 21cm − 左 3cm − 右 3.18cm ≈ 14.8cm；无样例表时按此分配列宽
_TEXT_WIDTH_TWIPS = 8400
_TCPR_AFTER_BORDERS = ("w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign",
                       "w:hideMark", "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge", "w:tcPrChange")


def _border(tag: str, val: str, sz: int) -> Any:
    el = OxmlElement(tag)
    el.set(qn("w:val"), val)
    el.set(qn("w:color"), "auto")
    el.set(qn("w:sz"), str(sz))
    el.set(qn("w:space"), "0")
    return el


def _default_tblpr() -> Any:
    """无样例表时的模板外观：通栏、居中、上下 1 磅、无竖线（同模板样例表）。"""
    tblpr = OxmlElement("w:tblPr")
    w = OxmlElement("w:tblW")
    w.set(qn("w:w"), "5000")
    w.set(qn("w:type"), "pct")
    tblpr.append(w)
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    tblpr.append(jc)
    borders = OxmlElement("w:tblBorders")
    for tag, val, sz in (("w:top", "single", 8), ("w:left", "none", 0), ("w:bottom", "single", 8),
                         ("w:right", "none", 0), ("w:insideH", "none", 0), ("w:insideV", "none", 0)):
        borders.append(_border(tag, val, sz))
    tblpr.append(borders)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "autofit")
    tblpr.append(layout)
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", 0), ("left", 108), ("bottom", 0), ("right", 108)):
        m = OxmlElement(f"w:{side}")
        m.set(qn("w:w"), str(val))
        m.set(qn("w:type"), "dxa")
        mar.append(m)
    tblpr.append(mar)
    return tblpr


def _grid_widths(tbl, sample) -> list[int]:
    cols = tbl.find(qn("w:tblGrid"))
    n = len(cols.findall(qn("w:gridCol"))) if cols is not None else 0
    if n <= 0:
        return []
    if sample is not None:
        sg = sample.find(qn("w:tblGrid"))
        widths = [int(g.get(qn("w:w")) or 0) for g in (sg.findall(qn("w:gridCol")) if sg is not None else [])]
        if len(widths) == n and all(w > 0 for w in widths):
            return widths
    weights = [2] + [1] * (n - 1) if n >= 3 else ([3, 2] if n == 2 else [1])
    total = sum(weights)
    return [round(_TEXT_WIDTH_TWIPS * w / total) for w in weights]


def _text_units(text: str) -> float:
    """显示宽度（em）：全角字 1、半角字约 0.46（Arial Narrow 数字宽）。"""
    return sum(1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.46 for ch in text)


def _fit_widths(tbl, widths: list[int], header_rows: int, half_pts: int) -> tuple[list[int], int]:
    """数据列宽不小于该列最长内容（从首列匀出，首列不少于 1300 twip ≈ 2.3cm）；放不下时字号降到 8 磅。

    返回 ``(列宽, 字号半磅)``。只处理 3 列及以上的表（两列表首列本就够宽）。
    """
    if len(widths) < 3:
        return widths, half_pts
    need_units = [0.0] * len(widths)
    for tr in tbl.findall(qn("w:tr"))[header_rows:]:
        for col, span, tc in _row_cells(tr):
            if span != 1 or col == 0 or col >= len(widths):
                continue
            for p in tc.iter(_W_P):
                need_units[col] = max(need_units[col], _text_units(_raw_text(p).strip()))
    total = sum(widths)
    out: list[int] = list(widths)
    for size in (half_pts, 16) if half_pts > 16 else (half_pts,):
        em = size / 2 * 20  # 1 em 的 twip 数
        out = list(widths)
        for c in range(1, len(out)):
            need = round(need_units[c] * em) + 230 if need_units[c] else 0  # 230 ≈ 左右单元格边距 + 余量
            if need > out[c]:
                out[0] -= need - out[c]
                out[c] = need
        if out[0] >= 1300:
            return out, size
    # 8 磅仍放不下：首列保底，其余按比例压缩到原总宽
    out[0] = max(out[0], 1300)
    rest = sum(out[1:])
    if rest > total - out[0] > 0:
        factor = (total - out[0]) / rest
        out[1:] = [max(1, int(w * factor)) for w in out[1:]]
    return out, 16 if half_pts > 16 else half_pts


def _tc_set_borders(tc, bottom_sz: int | None) -> None:
    tcpr = tc.get_or_add_tcPr()
    for old in tcpr.findall(qn("w:tcBorders")):
        tcpr.remove(old)
    if bottom_sz is None:
        return
    borders = OxmlElement("w:tcBorders")
    borders.append(_border("w:bottom", "single", bottom_sz))
    tcpr.insert_element_before(borders, *_TCPR_AFTER_BORDERS)


def _row_cells(tr) -> list[tuple[int, int, Any]]:
    """行内单元格 → ``[(起始网格列, 跨列数, tc)]``。"""
    out = []
    col = 0
    for tc in tr.findall(qn("w:tc")):
        tcpr = tc.find(qn("w:tcPr"))
        span_el = tcpr.find(qn("w:gridSpan")) if tcpr is not None else None
        span = int(span_el.get(qn("w:val")) or 1) if span_el is not None else 1
        out.append((col, span, tc))
        col += span
    return out


# ── 克隆路径（design §2.4） ───────────────────────────────────────────────────
#
# 参考表（模板样例表）叶子列数 = 库内表列数时，不走回退路径（``_render_table`` 结构 + 样例表外观），
# 而是深拷贝样例表、保留表头（含合并单元格），按行标签选原型行逐行克隆写值 —— 列宽 / 边框 / 字体 /
# 表头合并完全保留模板版式。列数不一致时返回 ``None``，调用方回退。


def sample_leaf_columns(sample) -> int:
    """模板样例表的叶子列数（``w:tblGrid/w:gridCol`` 个数）；无网格时按首行单元格跨列累加。"""
    if sample is None:
        return 0
    grid = sample.find(qn("w:tblGrid"))
    if grid is not None:
        cols = grid.findall(qn("w:gridCol"))
        if cols:
            return len(cols)
    rows = sample.findall(qn("w:tr"))
    if not rows:
        return 0
    return sum(span for _c, span, _tc in _row_cells(rows[0]))


def _valid_indices(table_data: dict) -> list[int]:
    """与 ``NoteWordExporter._render_table`` 同口径的有效列下标：多级表头保留全部列，扁平表裁空标题列。"""
    headers_raw = table_data.get("headers", []) or []
    column_groups = table_data.get("_column_groups")
    multi = (isinstance(column_groups, list) and len(column_groups) > 0) or (
        isinstance(table_data.get("multi_header"), list) and len(table_data.get("multi_header", [])) > 0
    ) or bool(table_data.get("_header_paths"))  # 期间层合成 / 加层的表（note_period_layout）
    if multi:
        return list(range(len(headers_raw)))
    return [i for i, h in enumerate(headers_raw) if h and str(h).strip()]


def lib_leaf_columns(table_data: dict) -> int:
    """库内表的叶子列数（与 ``_render_table`` 一致：首列 label + 各数值列）。"""
    return len(_valid_indices(table_data))


def _cell_display_value(val) -> Any:
    """与 ``_render_table`` 同口径取单元格值（dict 取 value / manual_value）。"""
    if isinstance(val, dict):
        return val.get("value", val.get("manual_value", 0))
    return val


def _row_values(row: dict, valid_indices: list[int]) -> list[Any]:
    """库内行 → 数值列的显示值列表（对齐 ``valid_indices[1:]``，缺值补空）。"""
    values = row.get("values", [])
    cells_data = row.get("cells", values)
    out: list[Any] = []
    for original_col_idx in valid_indices[1:]:
        data_idx = original_col_idx - 1
        out.append(_cell_display_value(cells_data[data_idx]) if 0 <= data_idx < len(cells_data) else "")
    return out


def _header_row_count(sample, table_data: dict) -> int:
    """样例表里标了 ``w:tblHeader`` 的前导行数；没标时按库内表（多级表头两行 / 否则一行），至少 1、不超过总行数。"""
    rows = sample.findall(qn("w:tr"))
    if not rows:
        return 0
    marked = 0
    for tr in rows:
        trpr = tr.find(qn("w:trPr"))
        if trpr is not None and trpr.find(qn("w:tblHeader")) is not None:
            marked += 1
        else:
            break
    if marked:
        return min(marked, len(rows))
    return min(max(1, _header_rows(table_data)), len(rows))


def _norm_label(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


#: 交付件表格文字的西文 / 中文字体（与回退路径 ``apply_template_table_look`` 同口径，致同规范：
#: 数字 / 拉丁字符走 w:ascii / w:hAnsi / w:cs，中文走 w:eastAsia）。
_ASCII_FONT = "Arial Narrow"
_EAST_ASIA_FONT = "仿宋_GB2312"


def _normalize_run_fonts(rpr) -> None:
    """把 rPr 的字体族统一为交付口径；字号 / 加粗等其余属性不动。

    原型 run 的 rPr 可能带模板里不一致的西文字体（实测真实模板数据行原型有 28 处 宋体 / 仿宋），
    直接继承会让交付件里数字与拉丁字符用错字体。
    """
    fonts = rpr.get_or_add_rFonts()
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        fonts.set(qn(attr), _ASCII_FONT)
    fonts.set(qn("w:eastAsia"), _EAST_ASIA_FONT)


def _set_cell_text(tc, text: str, *, right: bool) -> None:
    """把单元格正文换成 ``text``（保留首个 run 的字号 / 加粗等属性），对齐按 ``right``；多余段落 / run 清掉。

    西文字体统一 Arial Narrow、中文 eastAsia 仿宋_GB2312（``_normalize_run_fonts``）；表头行不经本
    函数，保留模板版式（不在本修复范围）。
    """
    from docx.oxml.ns import qn as _qn

    paras = tc.findall(_qn("w:p"))
    if not paras:
        p = OxmlElement("w:p")
        tc.append(p)
        paras = [p]
    first, rest = paras[0], paras[1:]
    for extra in rest:
        tc.remove(extra)
    # 保留首个 run 的 rPr 作模板（字体 / 字号 / 加粗），其余 run 删掉
    runs = first.findall(_qn("w:r"))
    proto_rpr = None
    for r in runs:
        rpr = r.find(_qn("w:rPr"))
        if rpr is not None and proto_rpr is None:
            proto_rpr = copy.deepcopy(rpr)
        first.remove(r)
    ppr = first.find(_qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        first.insert(0, ppr)
    for old in ppr.findall(_qn("w:jc")):
        ppr.remove(old)
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "right" if right else "left")
    ppr.append(jc)
    run = OxmlElement("w:r")
    if proto_rpr is not None:
        run.append(proto_rpr)
    _normalize_run_fonts(run.get_or_add_rPr())
    _strip_annotation(run.get_or_add_rPr())
    t = OxmlElement("w:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    run.append(t)
    first.append(run)


def _strip_annotation(rpr) -> None:
    """样例表用蓝 / 红字、突出显示写示例数与提示（合计行的「--」是蓝色）；交付件数据行一律不带。"""
    for tag in ("w:color", "w:highlight"):
        for el in rpr.findall(qn(tag)):
            rpr.remove(el)


# ── 数据行样板（spec note-word-template-fidelity R1） ─────────────────────────


@dataclass(frozen=True)
class RowChoice:
    """库内一行用哪条样例行克隆，以及克隆后要去掉的单元格上 / 下框线与加粗。"""

    tr: Any
    strip_top: bool = False
    strip_bottom: bool = False
    debold: bool = False


def _is_total(label: str) -> bool:
    return bool(_TOTAL_RE.match(label or ""))


def _has_rule(tr, side: str) -> bool:
    """行内有单元格画了该侧框线（``w:tcBorders/w:top|w:bottom``，不是 nil / none）。"""
    for tc in tr.findall(qn("w:tc")):
        el = tc.find(f"{qn('w:tcPr')}/{qn('w:tcBorders')}/{qn('w:' + side)}")
        if el is not None and (el.get(qn("w:val")) or "") not in ("nil", "none"):
            return True
    return False


def _is_bold(tr) -> bool:
    """行内文字 run 加粗（段落标记的 rPr 不显示文字，不算）。"""
    for r in tr.iter(qn("w:r")):
        b = r.find(f"{qn('w:rPr')}/{qn('w:b')}")
        if b is not None and (b.get(qn("w:val")) or "true") not in ("0", "false"):
            return True
    return False


def plan_row_prototypes(data_proto: list[Any], labels: list[str]) -> list[RowChoice]:
    """为库内各行选样例行（整张表一次规划）。

    - 同名行：从上次对上的位置往后找（同名行在分组表里出现多次时依次对位）；往后没有就当普通行，
      不再从头对（多出来的同名行不占用前面分组的样板）；
    - 合计 / 小计 / 总计且无同名行：同类合计行优先，否则第一条合计类行；
    - 其余为「普通行」，按相邻成段：段首用第一条非合计样例行、段末用最后一条、中间用无上下框线且不加粗的那条；
      只有表内第一行保留上框线，只有紧挨合计行（或表尾）的段末保留下框线（样例表每行都画框线时照样例保留）；
    - 样例表没有非合计行：照首条数据行克隆并去掉加粗。
    原先对不上行名就用合计行 ⇒ 前五名、坏账准备变动等表每行加粗、上下框线、金额蓝色。
    """
    tpl = []
    for tr in data_proto:
        cells = _row_cells(tr)
        tpl.append((tr, _norm_label(_text(cells[0][2])) if cells else ""))
    totals = [j for j, (_tr, lab) in enumerate(tpl) if _is_total(lab)]
    plain = [j for j, (_tr, lab) in enumerate(tpl) if not _is_total(lab)]
    neutral = next((j for j in plain if not _has_rule(tpl[j][0], "top") and not _has_rule(tpl[j][0], "bottom")
                    and not _is_bold(tpl[j][0])), None)
    grid = {side: len(plain) >= 2 and all(_has_rule(tpl[j][0], side) for j in plain) for side in ("top", "bottom")}
    keys = [_norm_label(x) for x in labels]
    kinds: list[tuple[str, int]] = []
    cursor = 0
    for key in keys:
        hit = None
        if key:
            hit = next((j for j in range(cursor, len(tpl)) if tpl[j][1] == key), None)
            if hit is not None:
                cursor = hit + 1
        if hit is not None:
            kinds.append(("same", hit))
        elif _is_total(key) and totals:
            kinds.append(("total", next((j for j in totals if tpl[j][1][:1] == key[:1]), totals[0])))
        else:
            kinds.append(("plain", -1))
    out: list[RowChoice] = []
    i = 0
    while i < len(keys):
        kind, j = kinds[i]
        if kind != "plain":
            out.append(RowChoice(tpl[j][0]))
            i += 1
            continue
        end = i
        while end + 1 < len(keys) and kinds[end + 1][0] == "plain":
            end += 1
        before_total = end + 1 >= len(keys) or _is_total(keys[end + 1])
        for k in range(i, end + 1):
            if plain:
                pick = plain[0] if k == i else plain[-1] if k == end else (neutral if neutral is not None else plain[0])
            else:
                pick = 0
            out.append(RowChoice(
                tpl[pick][0],
                strip_top=k != 0 and not grid["top"],
                strip_bottom=not (k == end and before_total) and not grid["bottom"],
                debold=not plain,
            ))
        i = end + 1
    return out


def _row_covers(tr, grid: int) -> bool:
    """这一行是不是一格对一列。合并单元格写到跨列处就停，后面的列会丢掉。"""
    cells = _row_cells(tr)
    return len(cells) == grid and all(span == 1 for _col, span, _tc in cells)


def _apply_row_choice(tr, choice: RowChoice) -> None:
    """克隆出的行按规划去掉单元格上 / 下框线与加粗（写值之后调用，加粗随样板 run 属性复制过来）。"""
    if choice.strip_top or choice.strip_bottom:
        for tc in tr.findall(qn("w:tc")):
            borders = tc.find(f"{qn('w:tcPr')}/{qn('w:tcBorders')}")
            if borders is None:
                continue
            for side, flag in (("w:top", choice.strip_top), ("w:bottom", choice.strip_bottom)):
                if flag:
                    for el in borders.findall(qn(side)):
                        borders.remove(el)
            if len(borders) == 0:
                borders.getparent().remove(borders)
    if choice.debold:
        for tag in ("w:b", "w:bCs"):
            for el in list(tr.iter(qn(tag))):
                el.getparent().remove(el)


def render_cloned_table(
    sample,
    table_data: dict,
    *,
    header_rows: int = 1,
    unit_region=None,
    column_kinds: list[str] | None = None,
    column_ratio_scales: list[str | None] | None = None,
    plan=None,
):
    """克隆路径（design §2.4）：深拷贝样例表、保留表头合并、按行标签选原型行逐行克隆写值。

    返回填好值的新 ``w:tbl`` 元素；样例表缺失 / 无表头 / 无数据行、或库内列对不上样例表时返回 ``None``
    （调用方回退到 ``_render_table`` + ``apply_template_table_look``）。

    取列顺序按 ``plan``（``note_template_column_plan.plan_columns``；不传时现算，spec note-word-template-fidelity R3）：
    列数相同且含义一一对上时按含义重排，列数不同时库内有数的列都对上才克隆（模板独有列留空）；数据行样板见
    ``plan_row_prototypes``。

    - 保留表头行（``w:tblHeader`` 标记的前导行，含表头合并单元格 ``gridSpan`` / ``vMerge``），只读不改；
    - 数据行按库内行数克隆原型行，首列写 label、其余列按 ``fmt_amount_gt`` 右对齐千分位（0 与空留白）；
    - 列宽、边框、字体字号、单元格边距全部继承样例表模板。

    spec platform-global-display-settings-closure 任务 6C：新增三个**全可选**参数
    `unit_region` / `column_kinds` / `column_ratio_scales`，与 `NoteWordExporter._render_table`
    **共用同一套** `_apply_region_policy` / `_fmt_ratio` 判据 —— 两条路径（普通 Word 与 clone Word）
    结果必须一致，否则同一张表走不同路径会差 100 倍或差 1 万倍。
    不传 = 保持改造前行为（所有数字按金额格式）。
    """
    from app.services.note_template_column_plan import kind_index
    from app.services.note_word_exporter import (
        _apply_region_policy,
        _fmt_ratio,
        _is_amount,
        fmt_amount_gt,
    )

    if sample is None:
        return None
    rows = table_data.get("rows") if isinstance(table_data, dict) else None
    if not rows:
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        return None
    valid = _valid_indices(table_data)
    if not valid:
        return None
    if plan is None:
        from app.services.note_template_column_plan import plan_columns

        plan = plan_columns(sample, table_data)
    grid = sample_leaf_columns(sample)
    if not plan.usable or len(plan.order) != grid:
        return None

    def _kind_at(idx: int) -> str:
        if not column_kinds:
            return "amount"
        return (column_kinds[idx] if 0 <= idx < len(column_kinds) else None) or "amount"

    def _scale_at(idx: int) -> str | None:
        if not column_ratio_scales:
            return None
        return column_ratio_scales[idx] if 0 <= idx < len(column_ratio_scales) else None

    tbl = copy.deepcopy(sample)
    all_tr = tbl.findall(qn("w:tr"))
    hdr = _header_row_count(sample, table_data)
    hdr = min(max(hdr, header_rows if header_rows > 0 else hdr), len(all_tr))
    header_tr = all_tr[:hdr]
    data_proto = all_tr[hdr:]
    if not header_tr or not data_proto:
        return None

    # 组装：表头原样，数据行逐行克隆规划好的样例行；写完删掉所有原型数据行
    anchor = header_tr[-1]
    produced: list[Any] = []
    labels = [str(row.get("label", "") or "") for row in rows]
    choices = plan_row_prototypes(data_proto, labels)
    # 合并过的样例行写不下后面的列：改用一格对一列的行；一行都没有就整张改按平台表结构
    covering = [tr for tr in data_proto if _row_covers(tr, grid)]
    if any(not _row_covers(c.tr, grid) for c in choices):
        if not covering:
            return None
        choices = [
            c if _row_covers(c.tr, grid) else RowChoice(covering[0], strip_top=c.strip_top,
                                                        strip_bottom=c.strip_bottom, debold=c.debold)
            for c in choices
        ]
    for row, label, choice in zip(rows, labels, choices):
        clone = copy.deepcopy(choice.tr)
        cells = _row_cells(clone)
        if cells:
            _set_cell_text(cells[0][2], label, right=False)
        values = _row_values(row, valid)
        for display_col, (_col, _span, tc) in enumerate(cells[1:]):
            src = plan.order[display_col + 1] if display_col + 1 < len(plan.order) else None
            if src is None:  # 模板有、库内没有的列留空
                _set_cell_text(tc, "", right=True)
                continue
            data_idx = src - 1
            val = values[data_idx] if 0 <= data_idx < len(values) else ""
            # 目录数组含标签列、与表头等长；只含数据列的旧调用比表头少 1
            header_index = valid[src] if 0 <= src < len(valid) else 0
            pos = kind_index(header_index, len(column_kinds or []), len(table_data.get("headers") or []))
            kind_at = data_idx if pos is None else pos
            kind = _kind_at(kind_at)
            converted = _apply_region_policy(val, kind=kind, region=unit_region)
            if kind == "ratio":
                text = _fmt_ratio(converted, _scale_at(kind_at))
            else:
                text = (
                    fmt_amount_gt(converted)
                    if _is_amount(converted) or converted in (None, "", 0)
                    else str(converted)
                )
            _set_cell_text(tc, text, right=True)
        _apply_row_choice(clone, choice)
        anchor.addnext(clone)
        anchor = clone
        produced.append(clone)
    for tr in data_proto:
        tbl.remove(tr)
    return tbl


def apply_template_table_look(tbl, sample=None, *, header_rows: int = 1) -> None:
    """``_render_table`` 产出的表套模板样例表外观（只在模板模式用，程序化导出的 R5.2 口径不动）。

    - 表属性整体换成样例表的 ``tblPr``（表样式、通栏宽度、居中、上下 1 磅、单元格边距）；无样例表用同款默认；
    - 列宽：列数与样例表一致时沿用样例表网格，否则首列加宽、其余等分；单元格宽度按百分比写；
    - 行：最小行高 340（与模板一致，不再固定 0.7cm 截断换行）、不跨页断行、表头行跨页重复；
    - 表头：末行（及跨列分组格）下边框 1/2 磅；单元格垂直居中；
    - 字体：Arial Narrow / 仿宋_GB2312，去掉固定字号（继承模板正文字号，与样例表一致）；合计 / 小计 / 总计行加粗。
    """
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
    from docx.shared import Pt
    from docx.table import _Cell
    from docx.text.run import Run

    old = tbl.find(qn("w:tblPr"))
    sample_pr = sample.find(qn("w:tblPr")) if sample is not None else None
    new = copy.deepcopy(sample_pr) if sample_pr is not None else _default_tblpr()
    if old is not None:
        tbl.replace(old, new)
    else:
        tbl.insert(0, new)

    rows = tbl.findall(qn("w:tr"))
    header_rows = max(0, min(header_rows, len(rows)))
    widths = _grid_widths(tbl, sample)
    # 字号：样例表单元格写了字号（宽表多为 9 磅）就照用；没写的继承模板正文（五号），6 列及以上的宽表用 9 磅防数字折行
    size_half_pts = _sample_font_size(sample) or (18 if len(widths) >= 6 else None)
    if widths:
        # 金额列按最长数值放宽（模板样例表列宽是按空表设计的，真实金额放不下会折成两行）
        widths, fitted = _fit_widths(tbl, widths, header_rows, size_half_pts or 21)
        if fitted != (size_half_pts or 21):
            size_half_pts = fitted
    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None and widths:
        for g, w in zip(grid.findall(qn("w:gridCol")), widths):
            g.set(qn("w:w"), str(w))
    total = sum(widths) or 1
    for i, tr in enumerate(rows):
        trpr = tr.get_or_add_trPr()
        for tag in ("w:trHeight", "w:cantSplit", "w:tblHeader"):
            for el in trpr.findall(qn(tag)):
                trpr.remove(el)
        trpr.append(OxmlElement("w:cantSplit"))
        h = OxmlElement("w:trHeight")
        h.set(qn("w:val"), "340")
        h.set(qn("w:hRule"), "atLeast")
        trpr.append(h)
        if i < header_rows:
            trpr.append(OxmlElement("w:tblHeader"))
        label = ""
        for k, (col, span, tc) in enumerate(_row_cells(tr)):
            if widths:
                tcw = tc.get_or_add_tcPr().get_or_add_tcW()
                tcw.set(qn("w:w"), str(round(5000 * sum(widths[col: col + span]) / total)))
                tcw.set(qn("w:type"), "pct")
            bottom = 4 if i < header_rows and (i == header_rows - 1 or span > 1) else None
            _tc_set_borders(tc, bottom)
            _Cell(tc, None).vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if k == 0:
                label = re.sub(r"\s+", "", _text(tc))
            for r in tc.iter(qn("w:r")):
                rpr = r.get_or_add_rPr()
                for tag in ("w:sz", "w:szCs"):
                    for el in rpr.findall(qn(tag)):
                        rpr.remove(el)
                if size_half_pts:
                    Run(r, None).font.size = Pt(size_half_pts / 2)
                fonts = rpr.get_or_add_rFonts()
                for attr in ("w:ascii", "w:hAnsi", "w:cs"):
                    fonts.set(qn(attr), "Arial Narrow")
                fonts.set(qn("w:eastAsia"), "仿宋_GB2312")
        if i >= header_rows and _TOTAL_RE.match(label):
            for r in tr.iter(qn("w:r")):
                Run(r, None).bold = True


def _sample_font_size(sample) -> int | None:
    """样例表单元格 run 里最常见的字号（半磅）；没写字号返回 None。"""
    if sample is None:
        return None
    counts: dict[int, int] = {}
    for sz in sample.iter(qn("w:sz")):
        parent = sz.getparent()
        if parent is None or parent.tag != qn("w:rPr") or parent.getparent() is None or parent.getparent().tag != qn("w:r"):
            continue
        try:
            v = int(sz.get(qn("w:val")) or 0)
        except ValueError:
            continue
        if v > 0:
            counts[v] = counts.get(v, 0) + 1
    return max(counts, key=counts.get) if counts else None


def _header_rows(table: dict) -> int:
    """``_render_table`` 的表头行数：≥ 3 层 / 期间层按 N 行（``export_header_defs``），有分组表头两行，否则一行。"""
    from app.services.note_period_layout import export_header_defs

    defs = export_header_defs(table)
    if defs:
        return len(defs)
    groups = table.get("_column_groups")
    return 2 if isinstance(groups, list) and groups else 1
