"""行身份对齐与浮动行上卷，供合并附注子树重算使用。"""
from collections import Counter
from decimal import Decimal
from typing import Any

from app.services.consol_note_detail_source_service import _row_type
from app.services.consol_note_formula_service import _row_to_list
from app.services.consol_note_row_identity import note_row_key
from app.services.consol_note_table_totals import TOTAL_ROW_TYPES, to_decimal


def row_cells(row: Any) -> list[str]:
    if isinstance(row, (list, tuple)):
        width = len(row)
    elif isinstance(row, dict):
        vals = row.get("values") or row.get("cells") or {}
        if isinstance(vals, dict):
            width = max((int(k) for k in vals if str(k).isdigit()), default=0) + 1
        else:
            width = len(vals) if isinstance(vals, (list, tuple)) else 0
    else:
        return []
    return _row_to_list(row, width)


def accumulate_child_rows(rows, index, skeleton, amounts, unplaced, child, amount_cols=None) -> tuple[bool, int]:
    """按规范化行名及同名序号对齐。仅合计有值时视为无明细。"""
    added, width = False, 0
    seen: Counter = Counter()
    for row in rows:
        cells = row_cells(row)
        if not cells:
            continue
        width = max(width, len(cells))
        name = str(cells[0] or "").strip()
        key = note_row_key(name)
        idx = index.get((key, seen[key]))
        seen[key] += 1
        if idx is not None and skeleton[idx][1] == "header":
            continue
        values = {c: v for c in range(1, len(cells)) if (amount_cols is None or c in amount_cols)
                  and (v := to_decimal(cells[c])) is not None}
        if idx is None:
            if values and _row_type([name]) not in TOTAL_ROW_TYPES:
                unplaced.append({"node_key": child.node_key, "label": name or "（空行名）"})
            continue
        is_total = skeleton[idx][1] in TOTAL_ROW_TYPES
        bucket = amounts.setdefault(idx, {})
        for col, value in values.items():
            bucket[col] = bucket.get(col, Decimal("0")) + value
            added = added or not is_total
    return added, width


def merge_child_region(floating, option, table, width):
    from app.services.consol_note_agg_apply import merge_floating_rows, requires_subject_code
    from app.services.consol_note_confirmed_agg import validate_merge
    from app.services.note_formula_tables import amount_columns

    headers = table.get("headers") or []
    index = validate_merge(option, headers) if floating else None
    if index is None:
        return floating
    return merge_floating_rows(floating, merge_column_index=index, width=width,
                               amount_cols={c + 1 for c in amount_columns(table)},
                               require_subject_code=requires_subject_code(headers[index]))


def section_skeleton(run, sid, table):
    """沿用绑定版本或合并模板的行类型与内嵌表头。"""
    from app.services.consol_note_formula_service import _first_cell, _is_embedded_header_row
    from app.services.consol_note_detail_suggest import is_placeholder_label

    if sid in run.skeletons:
        return run.skeletons[sid], {}, run.placeholders.get(sid, [])
    headers = table.get('headers') or []
    skeleton, verbatim = [], {}
    for i, row in enumerate(table.get('rows') or []):
        embedded = i <= 2 and i == len(verbatim) and _is_embedded_header_row(row, headers)
        skeleton.append((_first_cell(row).strip(), 'header' if embedded else _row_type(row)))
        if embedded:
            verbatim[i] = [str(value) if value is not None else '' for value in row]
    placeholders = [i for i, (name, _) in enumerate(skeleton) if i not in verbatim and is_placeholder_label(name)]
    return skeleton, verbatim, placeholders
