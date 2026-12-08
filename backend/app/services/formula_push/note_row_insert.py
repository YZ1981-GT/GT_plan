"""公式推送：附注表里找不到行时按行标题库补行，推送后去掉全空行（spec disclosure-dynamic-rows-from-workpaper R9）。

附注表格按实际内容出行（``note_dynamic_rows``）后，没有数的模板行不在附注里。推送原先「表中没有该行 ⇒ 跳过（不新建行）」，
之后这一行有了数也永远写不进去。现在：取数行有非零值、且行标题库（``note_row_title_library``）证明这张表的模板里有这一行
⇒ 按模板顺序把行插回原位再写数。只对底稿投影表（``sub_table_data`` 里的平铺行）做；模板格式表（行带 ``values`` 列表）不动。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_push import note_writer
from app.services.formula_push.js_compat import read_number
from app.services.note_row_title_library import insert_row_by_title, match_title, table_titles


def _projection_key(table_data: Any, table: note_writer.NoteTable) -> str | None:
    """``table.rows`` 是 ``sub_table_data`` 里哪张表的行列表（同一对象）；不是投影表返回 None。"""
    sub = table_data.get("sub_table_data") if isinstance(table_data, Mapping) else None
    if not isinstance(sub, Mapping):
        return None
    for key, rows in sub.items():
        if rows is table.rows:
            if any(isinstance(r, Mapping) and isinstance(r.get("values"), list) for r in rows):
                return None
            return str(key)
    return None


def _has_value(row: Mapping[str, Any], fields: Sequence[str]) -> bool:
    for field in fields:
        value_key = note_writer.NOTE_FIELDS.get(field, ("", ""))[0]
        if value_key and row.get(f"{value_key}_resolved") and read_number(row.get(value_key)) not in (None, 0):
            return True
    return False


def insert_missing_rows(
    table: note_writer.NoteTable, *, table_data: Any, table_name: str, template_type: str | None, section: str,
    data_rows: Sequence[Mapping[str, Any]], fields: Sequence[str],
) -> list[str]:
    """把有值、模板里有、附注里没有的取数行按模板顺序插回；返回插入的行标题。"""
    if _projection_key(table_data, table) is None:
        return []
    titles = table_titles(template_type, section, table_name)
    added: list[str] = []
    for r in data_rows:
        if r.get("match_total") or not _has_value(r, fields):
            continue
        labels = [r.get("note_label"), r.get("label")]
        if note_writer.find_row(table.rows, [str(x) for x in labels if x]) is not None:
            continue
        if r.get("dynamic_row") and r.get("note_label"):
            # 底稿里按实际内容增减的行（如 D1 主表的票据种类「信用证」）：模板里没有也插，放在第一个合计行之前。
            # 不插的话合计按附注已有行重算会漏掉这一行，离屏同步带上该行后，推送写定的合计格又把错数写回去。
            at = next((i for i, row in enumerate(table.rows) if isinstance(row, Mapping) and row.get("is_total")),
                      len(table.rows))
            table.rows.insert(at, {"label": str(r["note_label"])})
            added.append(str(r["note_label"]))
            continue
        if not titles:
            continue
        title = match_title(titles, labels)
        if title is None or note_writer.find_row(table.rows, [title]) is not None:
            continue
        insert_row_by_title(table.rows, titles, title, [])
        added.append(title)
    return added


def prune_after_push(table_data: Any, table: note_writer.NoteTable) -> int:
    """推送写完后，按实际内容出行去掉这张投影表里金额全空 / 全零的行；返回去掉的行数。"""
    key = _projection_key(table_data, table)
    if key is None:
        return 0
    from app.services.note_dynamic_rows import prune_empty_rows

    cols = (table_data.get("_sub_table_columns") or {}).get(key)
    rows = table_data["sub_table_data"][key]
    pruned = prune_empty_rows(rows, cols if isinstance(cols, list) else None)
    removed = len(rows) - len(pruned)
    if removed:
        rows[:] = pruned  # 就地改：table.rows 与投影是同一列表
    return removed
