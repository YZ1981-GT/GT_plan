"""底稿同步进附注的表格按实际内容出行（spec disclosure-dynamic-rows-from-workpaper R8）。

底稿披露表为方便录入预置了模板默认行（账龄档、坏账计提方法、存货类别、费用性质、税种……），推给附注后这些行若没有任何数，
只是一排空行。``sync_from_workpaper`` 在合并、重放公式推送格之后调本模块：分类表里金额全空 / 全零的行不进附注；
所有底稿（含 Tab 手动同步与附注页离屏刷新）同一处生效。

不动的：
* 变动表 / 余额调节表（行名是 期初 / 本期增加 / 计提 / 转回 / 期末……）—— 结构行即使为零也要保留（判据 ``is_movement_table``）；
* 合计 / 小计行；有任何内容（非零数、非空文字）的行；下面还留有内容行的段标题（「一、…」「…：」）；
* 公式推送写进来的格先于本步骤回填，有值的行自然保留。
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

#: 变动表行名：去掉序号 / 「加：」「减：」前缀后以期间词开头（期初余额、本期计提、上年年末余额、本年摊销……）。
#: 只认开头：「购入摊销年限大于税法规定的资产」这种类别名里的「摊销」不算（【测试】安徽 八、31 实测误判）
_ROW_PREFIX_RE = re.compile(r"^[\s(（]*(?:[一二三四五六七八九十\d]+\s*[、.．)）]\s*)?(?:[（(]\s*\d+\s*[)）]\s*)?(?:加|减|其中)?\s*[:：]?\s*")
_MOVEMENT_RE = re.compile(r"^(?:期初|期末|年初|年末|上年年末|上年末|上期期末|本期|本年|当期|余额)")
#: 段标题：「一、…」「（一）…」或以冒号结尾
_HEADER_RE = re.compile(r"^\s*(?:[一二三四五六七八九十]+\s*[、.．]|[（(][一二三四五六七八九十]+[)）])|[:：]\s*$")
_LABEL_KEYS = frozenset({
    "label", "project", "item", "name", "category", "row_type", "is_total", "isTotal", "indent", "level",
    "key", "rowKey", "id", "seq", "row_id",
})
_EMPTY_TEXT = frozenset({"", "-", "—", "--", "——", "/", "无"})


def _label(row: Mapping[str, Any]) -> str:
    for key in ("label", "project", "item", "name", "category"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _is_total(row: Mapping[str, Any]) -> bool:
    if row.get("is_total") is True or row.get("isTotal") is True:
        return True
    if str(row.get("row_type") or "") in ("total", "subtotal"):
        return True
    return _label(row).replace(" ", "") in ("合计", "总计", "小计")


_AMOUNT_FORMATS = frozenset({"amount", "number", "percent", "ratio", "integer", "money"})
#: 结构标记行（可扩位「……」、动态区锚点）：不是数据行，原样保留
_MARKER_ROW_TYPES = frozenset({"expandable", "dynamic_anchor", "dynamic_marker_end"})


def _has_amount_column(columns: Sequence[Mapping[str, Any]] | None) -> bool:
    return any(isinstance(c, Mapping) and str(c.get("format") or "") in _AMOUNT_FORMATS for c in (columns or []))


def _is_subtotal(row: Mapping[str, Any]) -> bool:
    """段内小计（不是整表最终合计）。"""
    if str(row.get("row_type") or "") == "subtotal":
        return True
    return "小计" in _label(row).replace(" ", "")


def _label_keys(columns: Sequence[Mapping[str, Any]] | None) -> set[str]:
    keys = set(_LABEL_KEYS)
    for idx, col in enumerate(columns or []):
        if not isinstance(col, Mapping):
            continue
        key = col.get("key")
        if isinstance(key, str) and (col.get("is_label") or (idx == 0 and col.get("format") not in ("amount", "number"))):
            keys.add(key)
    return keys


def _is_empty_value(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str):
        text = value.replace(",", "").strip()
        if text in _EMPTY_TEXT:
            return True
        try:
            return float(text) == 0
        except ValueError:
            return False
    if isinstance(value, (list, tuple)):
        return all(_is_empty_value(v) for v in value)
    if isinstance(value, Mapping):
        return all(_is_empty_value(v) for v in value.values())
    return False


def row_has_content(row: Mapping[str, Any], label_keys: Iterable[str] = _LABEL_KEYS) -> bool:
    """行里除行名 / 标识 / 下划线元数据之外，有没有非零数或非空文字。"""
    skip = set(label_keys)
    return any(not _is_empty_value(v) for k, v in row.items() if k not in skip and not str(k).startswith("_"))


def _is_movement_label(label: str) -> bool:
    return bool(_MOVEMENT_RE.match(_ROW_PREFIX_RE.sub("", label, count=1)))


def is_movement_table(rows: Sequence[Any]) -> bool:
    return any(isinstance(r, Mapping) and not _is_total(r) and _is_movement_label(_label(r)) for r in rows)


def _is_header(row: Mapping[str, Any]) -> bool:
    if str(row.get("row_type") or "") in ("header", "section", "header_label"):
        return True
    return bool(_HEADER_RE.search(_label(row)))


def prune_empty_rows(rows: Sequence[Any], columns: Sequence[Mapping[str, Any]] | None = None) -> list[Any]:
    """分类表去掉金额全空 / 全零的行；变动表、没有金额列声明的表原样返回（不改入参）。

    只处理列定义里声明了金额列（``format`` 为 amount / number / percent）的表：纯文字表（名单、说明表）的行只有行名
    也是内容，不能按「没有数」去掉。
    """
    if not isinstance(rows, list) or not rows or is_movement_table(rows) or not _has_amount_column(columns):
        return list(rows) if isinstance(rows, list) else rows  # type: ignore[return-value]
    label_keys = _label_keys(columns)
    keep = [False] * len(rows)
    headers: list[int] = []
    markers: list[int] = []
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping):
            keep[i] = True
        elif str(row.get("row_type") or "") in _MARKER_ROW_TYPES:
            markers.append(i)  # 结构标记行原样保留，但不算「本段有内容」
        elif _is_total(row) or row_has_content(row, label_keys):
            keep[i] = True
        elif _is_header(row):
            headers.append(i)
    # 段内小计：自身全空、且本段（上一个标题 / 小计之后）没有留下内容行 ⇒ 去掉（否则留下孤零零的「小计」）
    seg_has_kept = False
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping):
            continue
        if _is_header(row):
            seg_has_kept = False
        elif _is_subtotal(row):
            if not row_has_content(row, label_keys) and not seg_has_kept:
                keep[i] = False
            seg_has_kept = False
        elif keep[i] and not _is_total(row):
            seg_has_kept = True
    # 段标题：到下一个标题 / 合计之前还留有内容行才保留
    for h in headers:
        for j in range(h + 1, len(rows)):
            row = rows[j]
            if isinstance(row, Mapping) and (_is_header(row) or _is_total(row)):
                break
            if keep[j]:
                keep[h] = True
                break
    for m in markers:
        keep[m] = True
    return [row for row, k in zip(rows, keep) if k]


def prune_synced_tables(
    sub_table_data: dict[str, Any],
    tables: Iterable[str],
    columns: Mapping[str, Any] | None = None,
    *,
    skip: Iterable[str] = (),
) -> dict[str, int]:
    """就地修剪 ``sub_table_data`` 里本次推送的表；返回 ``{表名: 去掉的行数}``。"""
    skipped = set(skip)
    removed: dict[str, int] = {}
    for name in tables:
        if name in skipped or name.startswith("_"):
            continue
        rows = sub_table_data.get(name)
        if not isinstance(rows, list):
            continue
        cols = (columns or {}).get(name) if isinstance(columns, Mapping) else None
        pruned = prune_empty_rows(rows, cols if isinstance(cols, list) else None)
        if len(pruned) != len(rows):
            removed[name] = len(rows) - len(pruned)
            sub_table_data[name] = pruned
    return removed


def prune_note_table_data(table_data: dict[str, Any], tables: Iterable[str], skip: Iterable[str] = ()) -> dict[str, int]:
    """``sync_from_workpaper`` 用：按 ``table_data`` 里的 ``sub_table_data`` / ``_sub_table_columns`` 修剪本次推送的表。"""
    sub = table_data.get("sub_table_data")
    if not isinstance(sub, dict):
        return {}
    cols = table_data.get("_sub_table_columns")
    return prune_synced_tables(sub, tables, cols if isinstance(cols, Mapping) else None, skip=skip)
