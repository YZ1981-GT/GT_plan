"""模板导出读表：底稿子表投影不要盖掉带金额的原表，也不要把别的表的行留在错的子表里。

底稿来源章节导出时 ``project_sub_tables`` 会用 ``sub_table_data`` 换掉 ``_tables``。陕西华氏上这会丢掉
「货币资金」「固定资产」这些带审定数的原表，并把银行存款写进「受限制的货币资金明细」。本模块只在导出读路径
合并，不写库。
"""

from __future__ import annotations

import copy
from typing import Any

_SOURCES = ("workpaper", "workpaper_html")
_TOTALS = {"合计", "小计", "总计"}
_PLACEHOLDERS = {"……", "...", "…"}


def merge_export_tables(raw: Any, projected: list[dict]) -> list[dict]:
    """投影表为主；原表里有数、投影没有（或投影同名表没有数）的补回来。错放进别的表的行去掉，合计重算。"""
    if not isinstance(raw, dict) or raw.get("_source") not in _SOURCES:
        return list(projected)
    stored = [t for t in raw.get("_tables") or [] if isinstance(t, dict) and _has_number(t)]
    if not stored:
        return list(projected)
    by_name = {_name(t): t for t in stored}
    kept_names: set[str] = set()
    out: list[dict] = []
    for table in projected:
        if not isinstance(table, dict):
            continue
        name = _name(table)
        stored_same = by_name.get(name)
        chosen = table
        if (
            stored_same is not None and _one_label(table) and len(_data_labels(stored_same)) > 1
            and (not _has_number(table) or _same_numbers(table, stored_same))
        ):
            chosen = copy.deepcopy(stored_same)
        elif stored_same is not None and not _has_number(table):
            chosen = copy.deepcopy(stored_same)
        else:
            foreign = set().union(*(_data_labels(t) for t in stored if _name(t) != name))
            if foreign:
                chosen = _drop_foreign_rows(table, foreign)
        if chosen is None or not (chosen.get("rows") or []):
            continue
        chosen = _move_placeholder_amount(chosen)
        out.append(chosen)
        kept_names.add(_name(chosen))
    for table in stored:
        if _name(table) not in kept_names:
            out.append(copy.deepcopy(table))
    return out


def _name(table: dict) -> str:
    return str(table.get("name") or "").strip()


def _norm(label: Any) -> str:
    return "".join(str(label or "").split())


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _has_number(table: dict) -> bool:
    for row in table.get("rows") or []:
        if isinstance(row, dict) and any(_number(v) for v in row.get("values") or []):
            return True
    return False


def _same_numbers(projected: dict, stored: dict) -> bool:
    """投影里的非零金额在原表里也有，才用原表的行结构替换（避免用账面总额盖掉受限金额）。"""
    wanted = {_values_key(r) for r in projected.get("rows") or [] if isinstance(r, dict)}
    wanted.discard(None)
    wanted = {key for key in wanted if any(v for v in key)}
    if not wanted:
        return False
    have = {_values_key(r) for r in stored.get("rows") or [] if isinstance(r, dict)}
    return bool(wanted & have)


def _one_label(table: dict) -> bool:
    """投影把整张表收成同一个行名（两行都叫「租赁负债净额」）。"""
    labels = _data_labels(table)
    return len(labels) == 1


def _data_labels(table: dict) -> set[str]:
    labels: set[str] = set()
    for row in table.get("rows") or []:
        if not isinstance(row, dict) or row.get("is_total"):
            continue
        label = _norm(row.get("label"))
        if label and label not in _TOTALS:
            labels.add(label)
    return labels


def _drop_foreign_rows(table: dict, foreign: set[str]) -> dict | None:
    rows = [r for r in table.get("rows") or [] if isinstance(r, dict)]
    kept = [r for r in rows if r.get("is_total") or _norm(r.get("label")) not in foreign]
    if len(kept) == len(rows):
        return table
    data = [r for r in kept if not r.get("is_total") and _norm(r.get("label")) not in _TOTALS]
    if not data:
        return None
    copied = copy.deepcopy(table)
    copied["rows"] = [copy.deepcopy(r) for r in kept]
    _recompute_totals(copied["rows"])
    return copied


def _recompute_totals(rows: list[dict]) -> None:
    data = [r for r in rows if not r.get("is_total") and _norm(r.get("label")) not in _TOTALS]
    width = max((len(r.get("values") or []) for r in data), default=0)
    for row in rows:
        if not row.get("is_total"):
            continue
        values = list(row.get("values") or [])
        if len(values) < width:
            values.extend([None] * (width - len(values)))
        for index in range(width):
            nums: list[float] = []
            blocked = False
            for src in data:
                vals = src.get("values") or []
                if index >= len(vals) or vals[index] is None or vals[index] == "":
                    continue
                if not _number(vals[index]):
                    blocked = True
                    break
                nums.append(vals[index])
            if nums and not blocked:
                values[index] = sum(nums)
        row["values"] = values


def _move_placeholder_amount(table: dict) -> dict:
    """占位行「……」上的金额：净额行还没数就挪过去；两边一样就清掉占位行，避免净额出现两次。"""
    rows = [r for r in table.get("rows") or [] if isinstance(r, dict)]
    holders = [r for r in rows if _norm(r.get("label")) in _PLACEHOLDERS and _values_key(r)]
    if len(holders) != 1:
        return table
    holder = holders[0]
    key = _values_key(holder)
    same = [r for r in rows if r is not holder and _values_key(r) == key]
    targets = [r for r in rows if _norm(r.get("label")).endswith("净额") and not _values_key(r)]
    if not same and len(targets) != 1:
        return table
    copied = copy.deepcopy(table)
    c_rows = [r for r in copied.get("rows") or [] if isinstance(r, dict)]
    src = next(r for r in c_rows if _norm(r.get("label")) in _PLACEHOLDERS and _values_key(r) == key)
    if same:
        src["values"] = [None] * len(src.get("values") or [])
        return copied
    dst = next(r for r in c_rows if _norm(r.get("label")).endswith("净额") and not _values_key(r))
    dst["values"] = list(src.get("values") or [])
    src["values"] = [None] * len(dst["values"])
    return copied


def _values_key(row: dict) -> tuple | None:
    nums = tuple(v for v in row.get("values") or [] if _number(v))
    return nums or None
