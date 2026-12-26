"""M5-2 明细行的落库形态。

唯一写入形态与前端 ``useM5Detail`` 相同：条目键 ``M5-2-row-{n}-data``（n 从 1 起，
模板固定 4 行），``remark`` 列存 ``STORED_FIELDS`` 的 JSON。公式列（期末、审定各列）
页面现算，不导入导出。

旧导入形态 ``M5-2-row-{n}`` 把整行 JSON 写在 ``conclusion``。能对上的列才映射：
项目名称 → 明细项目，期初 → 期初数，本期计提 → 本期增加金额，转增资本与弥补亏损
合并进本期减少金额（两列都有数时记一条 warning）。期末、变动原因、关联底稿、备注
页面没有对应列，非空则记入 warnings。同一行序上的页面形态优先。超出 4 行的不回显。

纯函数，不访问数据库。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

ITEM_PREFIX = "M5-2-row-"
TEMPLATE_LABELS: tuple[str, ...] = ("法定盈余公积", "任意盈余公积", "利润归还投资", "其他")
MAX_ROWS = len(TEMPLATE_LABELS)
_PAGE_ITEM = re.compile(r"M5-2-row-([0-9]+)-data")
_LEGACY_ITEM = re.compile(r"M5-2-row-([0-9]+)")

PAGE_HEADERS: tuple[str, ...] = (
    "明细项目", "期初数", "本期增加金额", "增加方式", "本期减少金额", "减少方式",
    "期初账项调整", "期初重分类调整",
    "账项调整本期增加", "账项调整本期减少",
    "重分类本期增加", "重分类本期减少",
)
PAGE_FIELDS: tuple[str, ...] = (
    "itemName", "priorOpening", "increaseAmount", "increaseMethod",
    "decreaseAmount", "decreaseMethod",
    "priorAdjAje", "priorAdjRje",
    "currentAjeIncrease", "currentAjeDecrease",
    "currentRjeIncrease", "currentRjeDecrease",
)
STORED_FIELDS: tuple[str, ...] = ("key", *PAGE_FIELDS)
_TEXT_FIELDS = frozenset({"itemName", "increaseMethod", "decreaseMethod"})
_AMOUNT_FIELDS = frozenset(field for field in PAGE_FIELDS if field not in _TEXT_FIELDS)

LEGACY_HEADERS: tuple[str, ...] = (
    "类别", "项目名称", "期初余额", "本期计提(贷方)",
    "本期转增资本(借方)", "本期弥补亏损(借方)", "期末余额",
    "变动原因", "关联底稿", "备注",
)
_LEGACY_FIELDS: tuple[str, ...] = (
    "category", "item_name", "begin", "accrual",
    "capital_transfer", "loss_offset", "end_balance",
    "reason", "linked_wp", "remark",
)
_HEADER_INDEX = {header: index for index, header in enumerate(PAGE_HEADERS)}
_IGNORED_LEGACY = (
    ("end_balance", "期末余额"),
    ("reason", "变动原因"),
    ("linked_wp", "关联底稿"),
    ("remark", "备注"),
)


def page_item_id(position: int) -> str:
    return f"{ITEM_PREFIX}{position}-data"


def header_kind(actual: Sequence[str]) -> str | None:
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


def blank_row(key: str) -> dict[str, Any]:
    row: dict[str, Any] = {"key": key}
    for field in PAGE_FIELDS:
        row[field] = "" if field in _TEXT_FIELDS else 0.0
    return row


def _decrease_from_legacy(raw: dict[str, Any]) -> tuple[float, str, bool]:
    transfer = _num(raw.get("capital_transfer"))
    offset = _num(raw.get("loss_offset"))
    methods: list[str] = []
    if transfer:
        methods.append("转增资本")
    if offset:
        methods.append("弥补亏损")
    return transfer + offset, "、".join(methods), bool(transfer and offset)


def _ignored_legacy(raw: dict[str, Any]) -> list[str]:
    ignored: list[str] = []
    for field, label in _IGNORED_LEGACY:
        value = raw.get(field)
        if field == "end_balance":
            if _num(value):
                ignored.append(label)
        elif _text(value):
            ignored.append(label)
    if _text(raw.get("category")) and _text(raw.get("item_name")) and _text(raw.get("category")) != _text(raw.get("item_name")):
        ignored.append("类别")
    return ignored


def _from_legacy(raw: dict[str, Any], position: int) -> tuple[dict[str, Any], list[str], bool]:
    row = blank_row(f"m5-legacy-{position}")
    row["itemName"] = _text(raw.get("item_name")) or _text(raw.get("category"))
    row["priorOpening"] = _num(raw.get("begin"))
    row["increaseAmount"] = _num(raw.get("accrual"))
    amount, method, combined = _decrease_from_legacy(raw)
    row["decreaseAmount"] = amount
    row["decreaseMethod"] = method
    return row, _ignored_legacy(raw), combined


def normalize_row(raw: Any, fallback_key: str) -> tuple[dict[str, Any], list[str], bool] | None:
    if not isinstance(raw, dict):
        return None
    if "itemName" in raw or "priorOpening" in raw or "increaseAmount" in raw:
        row = blank_row(fallback_key if raw.get("key") is None else str(raw["key"]))
        for field in PAGE_FIELDS:
            if field in _AMOUNT_FIELDS:
                row[field] = _num(raw.get(field))
            else:
                row[field] = _text(raw.get(field))
        return row, [], False
    if any(field in raw for field in ("item_name", "category", "accrual", "begin")):
        return _from_legacy(raw, 0)
    return None


def restore_rows(
    items: Iterable[tuple[str, Any]],
    warnings: list[str] | None = None,
) -> tuple[list[tuple[int, dict[str, Any]]], list[str]]:
    """按数字行序还原。返回 ``((行序, 行), ...)``，行序从 1 起，超过模板 4 行的丢掉。"""
    legacy: dict[int, dict[str, Any]] = {}
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    ignored: set[str] = set()
    combined = False
    overflow = False
    for item_id, text in items:
        item_id = str(item_id)
        page_match = _PAGE_ITEM.fullmatch(item_id)
        legacy_match = None if page_match else _LEGACY_ITEM.fullmatch(item_id)
        if page_match is None and legacy_match is None:
            continue
        if not text:
            continue
        present.append(item_id)
        position = int((page_match or legacy_match).group(1))  # type: ignore[union-attr]
        if position < 1 or position > MAX_ROWS:
            overflow = True
            continue
        try:
            payload = json.loads(text) if isinstance(text, str) else text
        except (TypeError, ValueError):
            continue
        parsed = normalize_row(payload, f"m5-import-{position}")
        if parsed is None:
            continue
        row, dropped, row_combined = parsed
        if str(row.get("key", "")).startswith("m5-legacy-0") or row.get("key") == "m5-legacy-0":
            row["key"] = f"m5-legacy-{position}"
        if page_match is not None:
            page[position] = row
        else:
            legacy[position] = row
            ignored.update(dropped)
            combined = combined or row_combined
    if warnings is not None:
        if ignored:
            warnings.append("旧模板的这些列在页面上没有对应列，已忽略：" + "、".join(sorted(ignored)))
        if combined:
            warnings.append("旧模板的转增资本和弥补亏损已合并进本期减少金额")
        if overflow:
            warnings.append(f"超过模板 {MAX_ROWS} 行的明细没有对应行位，已忽略")
    positioned = dict(legacy)
    positioned.update(page)
    return [(position, positioned[position]) for position in sorted(positioned)], present


def legacy_line_to_page_cells(
    cells: Sequence[Any],
    warnings: list[str],
    line_no: int,
) -> list[Any]:
    padded = list(cells) + [None] * (len(_LEGACY_FIELDS) - len(list(cells)))
    raw = {field: padded[index] for index, field in enumerate(_LEGACY_FIELDS)}
    decrease, method, combined = _decrease_from_legacy(raw)
    page: list[Any] = [None] * len(PAGE_FIELDS)
    page[_HEADER_INDEX["明细项目"]] = _text(raw.get("item_name")) or _text(raw.get("category"))
    page[_HEADER_INDEX["期初数"]] = raw.get("begin")
    page[_HEADER_INDEX["本期增加金额"]] = raw.get("accrual")
    page[_HEADER_INDEX["本期减少金额"]] = decrease
    page[_HEADER_INDEX["减少方式"]] = method
    dropped = _ignored_legacy(raw)
    if dropped:
        warnings.append(f"第{line_no}行旧模板的这些列在页面上没有对应列，已忽略：" + "、".join(dropped))
    if combined:
        warnings.append(f"第{line_no}行旧模板的转增资本和弥补亏损已合并进本期减少金额")
    return page


def export_cells(row: dict[str, Any]) -> list[Any]:
    return [row.get(field, "" if field in _TEXT_FIELDS else 0) for field in PAGE_FIELDS]


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[tuple[int, dict[str, Any]]],
    warnings: list[str],
) -> list[tuple[int, dict[str, Any]]]:
    """按模板行名对位，对不上的按空位顺序放入。超过 4 行的跳过。"""
    by_pos = {position: row for position, row in existing}
    used: set[int] = set()
    placed: list[tuple[int, dict[str, Any]]] = []
    for line_no, cells in lines:
        name = _text(cells[0] if cells else None)
        position: int | None = None
        if name in TEMPLATE_LABELS:
            candidate = TEMPLATE_LABELS.index(name) + 1
            if candidate not in used:
                position = candidate
        if position is None:
            position = next((candidate for candidate in range(1, MAX_ROWS + 1) if candidate not in used), None)
        if position is None:
            warnings.append(f"第{line_no}行超出模板的 {MAX_ROWS} 行，已跳过")
            continue
        used.add(position)
        base = dict(by_pos[position]) if position in by_pos else blank_row(f"m5-fixed-{position - 1}")
        base["itemName"] = name
        for header, field in (
            ("期初数", "priorOpening"), ("本期增加金额", "increaseAmount"), ("本期减少金额", "decreaseAmount"),
            ("期初账项调整", "priorAdjAje"), ("期初重分类调整", "priorAdjRje"),
            ("账项调整本期增加", "currentAjeIncrease"), ("账项调整本期减少", "currentAjeDecrease"),
            ("重分类本期增加", "currentRjeIncrease"), ("重分类本期减少", "currentRjeDecrease"),
        ):
            index = _HEADER_INDEX[header]
            if index < len(cells):
                base[field] = _num(cells[index])
        for header, field in (("增加方式", "increaseMethod"), ("减少方式", "decreaseMethod")):
            index = _HEADER_INDEX[header]
            if index < len(cells) and cells[index] is not None:
                base[field] = _text(cells[index])
        placed.append((position, base))
    placed.sort(key=lambda item: item[0])
    return placed
