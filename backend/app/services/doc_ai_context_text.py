"""文档级 AI 对话上下文的文本整理（从 doc_ai_context_builder 拆出，守行数门）。"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------


#: 报表宿主单次纳入的最大行次数（超出由 token 预算再裁剪）。
_REPORT_ROW_LIMIT = 200

#: 附注 table_data 单表纳入的最大行数。
_NOTE_TABLE_ROW_LIMIT = 60


def _fmt_amount(value: Decimal | float | None) -> str:
    """报表金额的上下文文本形态（缺失用 ``-``，不伪造 0）。"""
    if value is None:
        return "-"
    return f"{value:,.2f}"


def _extract_text_from_note_table(table_data: Any) -> str:
    """从附注 ``table_data`` 提取可读文本。

    附注子表的规范形态是 ``{key: [{label, values...}]}`` 或
    ``{rows: [{label, values}]}``（见 memory §sub_table_data）。此处只做**读取**，
    不重新实现投影逻辑，也不假设固定列数。
    """
    if not isinstance(table_data, dict):
        return ""

    def _rows_text(rows: Any) -> list[str]:
        out: list[str] = []
        if not isinstance(rows, list):
            return out
        for row in rows[:_NOTE_TABLE_ROW_LIMIT]:
            if isinstance(row, dict):
                label = row.get("label") or row.get("name") or ""
                values = row.get("values")
                if isinstance(values, list):
                    cells = " | ".join("" if v is None else str(v) for v in values)
                else:
                    cells = " | ".join(
                        f"{k}={v}" for k, v in row.items() if k not in ("label", "name")
                    )
                line = f"{label} | {cells}".strip(" |")
                if line:
                    out.append(line)
            elif isinstance(row, list):
                line = " | ".join("" if c is None else str(c) for c in row)
                if line.strip(" |"):
                    out.append(line)
        return out

    parts: list[str] = []
    if isinstance(table_data.get("rows"), list):
        lines = _rows_text(table_data["rows"])
        if lines:
            parts.append("\n".join(lines))
    for key, value in table_data.items():
        if key in ("rows", "_column_groups", "_cell_meta", "_cell_modes"):
            continue
        lines = _rows_text(value)
        if lines:
            parts.append(f"【{key}】\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _strip_html_tags(html: str) -> str:
    """简单去除 HTML 标签（不引入额外依赖）"""
    import re
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_cell_texts(sheet_cells: Any) -> str:
    """从 cells 结构提取文本"""
    if isinstance(sheet_cells, list):
        texts: list[str] = []
        for row in sheet_cells:
            if isinstance(row, list):
                row_texts = [str(c) for c in row if c is not None and str(c).strip()]
                if row_texts:
                    texts.append(" | ".join(row_texts))
            elif isinstance(row, dict):
                val = row.get("v") or row.get("value") or ""
                if val:
                    texts.append(str(val))
        return "\n".join(texts[:50])  # 限制行数
    elif isinstance(sheet_cells, dict):
        texts = []
        for cell_ref, cell_data in list(sheet_cells.items())[:100]:
            if isinstance(cell_data, dict):
                val = cell_data.get("v") or cell_data.get("value") or ""
            else:
                val = cell_data
            if val is not None and str(val).strip():
                texts.append(f"{cell_ref}: {val}")
        return "\n".join(texts[:50])
    return ""
