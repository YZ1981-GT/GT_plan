"""M4-2 明细行的落库形态。

唯一写入形态与前端 ``useM4Detail`` / ``M4TabDetail`` 相同：条目键 ``M4-2-row-{n}-data``
（n 从 1 起），``remark`` 列存 ``STORED_FIELDS`` 这组键的 JSON。``segment`` 只取
``premium``（资本溢价）或 ``other``（其他资本公积）。

旧导入形态 ``M4-2-row-{n}`` 把整行 JSON 写在 ``conclusion``、字段是 snake_case，只读兼容：
``category`` 含「其他」归 other，其余归 premium；``source/begin`` 映射到来源项目和期初；
期末余额、核对状态页面现算或没有这一列，读到非空值时记入 warnings。同一行序上的页面形态优先。

纯函数，不访问数据库。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

ITEM_PREFIX = "M4-2-row-"
_PAGE_ITEM = re.compile(r"M4-2-row-([0-9]+)-data")
_LEGACY_ITEM = re.compile(r"M4-2-row-([0-9]+)")

PAGE_HEADERS: tuple[str, ...] = (
    "来源项目", "区段", "期初余额", "本期增加", "本期减少", "变动原因",
    "未审期初", "未审增加", "未审减少",
    "账项调整期初", "账项调整增加", "账项调整减少",
    "重分类期初", "重分类增加", "重分类减少",
    "索引号", "备注",
)
PAGE_FIELDS: tuple[str, ...] = (
    "sourceName", "segment", "beginning", "increase", "decrease", "reason",
    "unadjBeginning", "unadjIncrease", "unadjDecrease",
    "ajeBeginning", "ajeIncrease", "ajeDecrease",
    "rjeBeginning", "rjeIncrease", "rjeDecrease",
    "refIndex", "remark",
)
STORED_FIELDS: tuple[str, ...] = ("key", *PAGE_FIELDS)

LEGACY_HEADERS: tuple[str, ...] = (
    "类别", "来源项目", "期初余额", "本期增加(贷方)",
    "本期减少(借方)", "期末余额", "变动原因", "关联底稿",
    "核对状态", "备注",
)
_LEGACY_FIELDS: tuple[str, ...] = (
    "category", "source", "begin", "increase",
    "decrease", "end_balance", "reason", "linked_wp",
    "check_status", "remark",
)
_AMOUNT_FIELDS = frozenset(field for field in PAGE_FIELDS if field not in {"sourceName", "segment", "reason", "refIndex", "remark"})
_HEADER_INDEX = {header: index for index, header in enumerate(PAGE_HEADERS)}
_IGNORED_LEGACY = (("end_balance", "期末余额"), ("check_status", "核对状态"))


def page_item_id(position: int) -> str:
    """第 ``position`` 行（从 1 起）的条目键。"""
    return f"{ITEM_PREFIX}{position}-data"


def header_kind(actual: Sequence[str]) -> str | None:
    """文件表头是页面列还是旧模板列。对得上不足六成返回 None。"""
    def ratio(expected: Sequence[str]) -> float:
        matched = sum(1 for got, want in zip(actual, expected) if got == want)
        return matched / len(expected)

    if ratio(PAGE_HEADERS) >= 0.6:
        return "page"
    if ratio(LEGACY_HEADERS) >= 0.6:
        return "legacy"
    return None


def _num(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, str):
        value = value.replace(",", "").strip()
        if not value:
            return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def segment_of(value: Any) -> str:
    """区段：含「其他」或显式 other 归其他资本公积，其余归资本溢价。"""
    text = _text(value)
    if text == "other" or "其他" in text:
        return "other"
    return "premium"


def segment_label(segment: str) -> str:
    return "其他资本公积" if segment == "other" else "资本溢价"


def blank_row(key: str) -> dict[str, Any]:
    row: dict[str, Any] = {"key": key, "segment": "premium"}
    for field in PAGE_FIELDS:
        if field == "segment":
            continue
        row[field] = 0.0 if field in _AMOUNT_FIELDS else ""
    return row


def _ignored_legacy(raw: dict[str, Any]) -> list[str]:
    ignored: list[str] = []
    for field, label in _IGNORED_LEGACY:
        value = raw.get(field)
        if field == "end_balance":
            if _num(value):
                ignored.append(label)
        elif _text(value):
            ignored.append(label)
    return ignored


def _from_legacy(raw: dict[str, Any], position: int) -> tuple[dict[str, Any], list[str]]:
    row = blank_row(f"m4-legacy-{position}")
    row["segment"] = segment_of(raw.get("category"))
    row["sourceName"] = _text(raw.get("source"))
    row["beginning"] = _num(raw.get("begin"))
    row["increase"] = _num(raw.get("increase"))
    row["decrease"] = _num(raw.get("decrease"))
    row["reason"] = _text(raw.get("reason"))
    row["refIndex"] = _text(raw.get("linked_wp"))
    row["remark"] = _text(raw.get("remark"))
    return row, _ignored_legacy(raw)


def normalize_row(raw: Any, fallback_key: str) -> tuple[dict[str, Any], list[str]] | None:
    """一行 JSON → 页面字段。认得出旧字段就映射，认不出返回 None。"""
    if not isinstance(raw, dict):
        return None
    if "sourceName" in raw or "segment" in raw:
        row = blank_row(fallback_key if raw.get("key") is None else str(raw["key"]))
        row["sourceName"] = _text(raw.get("sourceName"))
        if _text(raw.get("segment")):
            row["segment"] = segment_of(raw.get("segment"))
        for field in PAGE_FIELDS:
            if field in {"sourceName", "segment"}:
                continue
            if field in _AMOUNT_FIELDS:
                row[field] = _num(raw.get(field))
            else:
                row[field] = _text(raw.get(field))
        return row, []
    if "source" in raw or "category" in raw or "begin" in raw:
        return _from_legacy(raw, 0)
    return None


def restore_rows(
    items: Iterable[tuple[str, Any]],
    warnings: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """按数字行序还原页面行。``items`` 是 ``(item_id, 该条目的正文)``。

    正文由调用方按形态挑选：页面条目取 remark，旧条目取 conclusion。
    返回 ``(行, 有内容的明细条目键)``，后者供整体改写时清空。
    """
    legacy: dict[int, dict[str, Any]] = {}
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    ignored: set[str] = set()
    for item_id, text in items:
        item_id = str(item_id)
        page_match = _PAGE_ITEM.fullmatch(item_id)
        legacy_match = None if page_match else _LEGACY_ITEM.fullmatch(item_id)
        if page_match is None and legacy_match is None:
            continue
        if not text:
            continue
        present.append(item_id)
        try:
            payload = json.loads(text) if isinstance(text, str) else text
        except (TypeError, ValueError):
            continue
        position = int((page_match or legacy_match).group(1))  # type: ignore[union-attr]
        if page_match is not None:
            parsed = normalize_row(payload, f"m4-import-{position}")
            if parsed is not None:
                page[position] = parsed[0]
            continue
        parsed = normalize_row(payload, f"m4-legacy-{position}")
        if parsed is None:
            continue
        row, dropped = parsed
        if row["key"] == "m4-legacy-0":
            row["key"] = f"m4-legacy-{position}"
        legacy[position] = row
        ignored.update(dropped)
    if warnings is not None and ignored:
        warnings.append("旧模板的这些列在页面上没有对应列，已忽略：" + "、".join(sorted(ignored)))
    positioned = dict(legacy)
    positioned.update(page)
    return [positioned[position] for position in sorted(positioned)], present


def legacy_line_to_page_cells(
    cells: Sequence[Any],
    warnings: list[str],
    line_no: int,
) -> list[Any]:
    """旧模板的一行单元格 → 页面列顺序。对不上的列记入 warnings。"""
    padded = list(cells) + [None] * (len(_LEGACY_FIELDS) - len(list(cells)))
    raw = {field: padded[index] for index, field in enumerate(_LEGACY_FIELDS)}
    page: list[Any] = [None] * len(PAGE_FIELDS)
    page[_HEADER_INDEX["来源项目"]] = raw.get("source")
    page[_HEADER_INDEX["区段"]] = raw.get("category")
    page[_HEADER_INDEX["期初余额"]] = raw.get("begin")
    page[_HEADER_INDEX["本期增加"]] = raw.get("increase")
    page[_HEADER_INDEX["本期减少"]] = raw.get("decrease")
    page[_HEADER_INDEX["变动原因"]] = raw.get("reason")
    page[_HEADER_INDEX["索引号"]] = raw.get("linked_wp")
    page[_HEADER_INDEX["备注"]] = raw.get("remark")
    dropped = _ignored_legacy(raw)
    if dropped:
        warnings.append(f"第{line_no}行旧模板的这些列在页面上没有对应列，已忽略：" + "、".join(dropped))
    return page


def export_cells(row: dict[str, Any]) -> list[Any]:
    """一行页面数据 → 导出列。区段写成中文。"""
    values: list[Any] = []
    for field in PAGE_FIELDS:
        if field == "segment":
            values.append(segment_label(str(row.get("segment") or "premium")))
        else:
            values.append(row.get(field, "" if field not in _AMOUNT_FIELDS else 0))
    return values


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """导入文件整体替换现有明细。同名来源项目沿用已有行的 key，区段空着时也沿用。"""
    pool: dict[str, list[dict[str, Any]]] = {}
    for row in existing:
        pool.setdefault(row["sourceName"], []).append(row)
    merged: list[dict[str, Any]] = []
    for _line, cells in lines:
        name = _text(cells[0] if cells else None)
        candidates = pool.get(name)
        base = dict(candidates.pop(0)) if candidates else blank_row(f"m4-imp-{len(merged) + 1}")
        base["sourceName"] = name
        segment_cell = cells[1] if len(cells) > 1 else None
        if _text(segment_cell):
            base["segment"] = segment_of(segment_cell)
        for header, field in (
            ("期初余额", "beginning"), ("本期增加", "increase"), ("本期减少", "decrease"),
            ("未审期初", "unadjBeginning"), ("未审增加", "unadjIncrease"), ("未审减少", "unadjDecrease"),
            ("账项调整期初", "ajeBeginning"), ("账项调整增加", "ajeIncrease"), ("账项调整减少", "ajeDecrease"),
            ("重分类期初", "rjeBeginning"), ("重分类增加", "rjeIncrease"), ("重分类减少", "rjeDecrease"),
        ):
            index = _HEADER_INDEX[header]
            if index < len(cells):
                base[field] = _num(cells[index])
        for header, field in (("变动原因", "reason"), ("索引号", "refIndex"), ("备注", "remark")):
            index = _HEADER_INDEX[header]
            if index < len(cells) and cells[index] is not None:
                base[field] = _text(cells[index])
        merged.append(base)
    return merged


def movement_entry(row: dict[str, Any]) -> dict[str, Any]:
    """变动汇总用的一行。期末按权益类现算：期初 + 增加 - 减少。"""
    begin = _num(row.get("beginning"))
    increase = _num(row.get("increase"))
    decrease = _num(row.get("decrease"))
    return {
        "source": row.get("sourceName") or "",
        "begin": begin,
        "increase": increase,
        "decrease": decrease,
        "end": round(begin + increase - decrease, 2),
        "reason": row.get("reason") or "",
    }


def split_segments(rows: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """拆成资本溢价、其他资本公积两组。"""
    premium: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    for row in rows:
        (other if row.get("segment") == "other" else premium).append(movement_entry(row))
    return premium, other
