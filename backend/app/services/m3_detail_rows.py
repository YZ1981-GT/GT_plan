"""M3-2 明细行的落库形态。

唯一写入形态与前端 ``useM3Detail`` 相同：条目键 ``M3-M3-2-row-{n}-data``（n 从 1 起，
模板固定 10 行），``remark`` 存 ``STORED_FIELDS`` 的 JSON。公式列（期末、审定各列）
页面现算，不导入导出。

旧的「回购批次」导入写 ``M3-2-row-{n}`` 的 conclusion，列和这张表对不上，不映射、不回显。
打开旧文件会提示列头不匹配，不把批次行写进模板行。

纯函数，不访问数据库。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

ITEM_PREFIX = "M3-M3-2-row-"
TEMPLATE_LABELS: tuple[str, ...] = (
    "减资回购股份", "奖励员工回购股份", "对合并、分立决议有异议回购股份", "母子公司交叉持股",
    "", "", "", "", "", "",
)
MAX_ROWS = len(TEMPLATE_LABELS)
_PAGE_ITEM = re.compile(r"M3-M3-2-row-([0-9]+)-data")

PAGE_HEADERS: tuple[str, ...] = (
    "库存股类别", "期初数", "本期增加", "转让", "注销",
    "期初账项调整", "期初重分类调整",
    "账项调整本期增加", "账项调整本期减少",
    "重分类本期增加", "重分类本期减少",
    "相关决议索引号", "相关会计处理是否正确", "备注",
)
PAGE_FIELDS: tuple[str, ...] = (
    "category", "priorOpening", "currentIncrease", "decreaseTransfer", "decreaseCancel",
    "priorAdjAje", "priorAdjRje",
    "currentAjeIncrease", "currentAjeDecrease",
    "currentRjeIncrease", "currentRjeDecrease",
    "resolutionRef", "accountingCorrect", "remark",
)
STORED_FIELDS: tuple[str, ...] = ("key", *PAGE_FIELDS)
_TEXT_FIELDS = frozenset({"category", "resolutionRef", "accountingCorrect", "remark"})
_AMOUNT_FIELDS = frozenset(field for field in PAGE_FIELDS if field not in _TEXT_FIELDS)
_HEADER_INDEX = {header: index for index, header in enumerate(PAGE_HEADERS)}
_NAMED_LABELS = {label: index + 1 for index, label in enumerate(TEMPLATE_LABELS) if label}


def page_item_id(position: int) -> str:
    return f"{ITEM_PREFIX}{position}-data"


def header_kind(actual: Sequence[str]) -> str | None:
    matched = sum(1 for got, want in zip(actual, PAGE_HEADERS) if got == want)
    if PAGE_HEADERS and matched / len(PAGE_HEADERS) >= 0.6:
        return "page"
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


def normalize_row(raw: Any, fallback_key: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if not any(field in raw for field in ("category", "priorOpening", "currentIncrease")):
        return None
    row = blank_row(fallback_key if raw.get("key") is None else str(raw["key"]))
    for field in PAGE_FIELDS:
        row[field] = _text(raw.get(field)) if field in _TEXT_FIELDS else _num(raw.get(field))
    return row


def restore_rows(
    items: Iterable[tuple[str, Any]],
    warnings: list[str] | None = None,
) -> tuple[list[tuple[int, dict[str, Any]]], list[str]]:
    """按数字行序还原。超过 10 行的模板没有行位，丢掉。"""
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    overflow = False
    for item_id, text in items:
        match = _PAGE_ITEM.fullmatch(str(item_id))
        if match is None or not text:
            continue
        present.append(str(item_id))
        position = int(match.group(1))
        if position < 1 or position > MAX_ROWS:
            overflow = True
            continue
        try:
            payload = json.loads(text) if isinstance(text, str) else text
        except (TypeError, ValueError):
            continue
        row = normalize_row(payload, f"m3-import-{position}")
        if row is not None:
            page[position] = row
    if warnings is not None and overflow:
        warnings.append(f"超过模板 {MAX_ROWS} 行的明细没有对应行位，已忽略")
    return [(position, page[position]) for position in sorted(page)], present


def export_cells(row: dict[str, Any]) -> list[Any]:
    return [row.get(field, "" if field in _TEXT_FIELDS else 0) for field in PAGE_FIELDS]


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[tuple[int, dict[str, Any]]],
    warnings: list[str],
) -> list[tuple[int, dict[str, Any]]]:
    """模板行名对位；对不上的按空位顺序放入。留白行的空名称不算行名。"""
    by_pos = {position: row for position, row in existing}
    used: set[int] = set()
    named: list[tuple[int, Sequence[Any], int]] = []
    others: list[tuple[int, Sequence[Any]]] = []
    for line_no, cells in lines:
        name = _text(cells[0] if cells else None)
        slot = _NAMED_LABELS.get(name)
        if slot is not None and slot not in {item[2] for item in named}:
            named.append((line_no, cells, slot))
        else:
            others.append((line_no, cells))
    placed: list[tuple[int, dict[str, Any]]] = []

    def _put(line_no: int, cells: Sequence[Any], position: int | None) -> None:
        if position is None:
            warnings.append(f"第{line_no}行超出模板的 {MAX_ROWS} 行，已跳过")
            return
        used.add(position)
        name = _text(cells[0] if cells else None)
        base = dict(by_pos[position]) if position in by_pos else blank_row(f"m3-fixed-{position - 1}")
        base["category"] = name
        for header, field in (
            ("期初数", "priorOpening"), ("本期增加", "currentIncrease"),
            ("转让", "decreaseTransfer"), ("注销", "decreaseCancel"),
            ("期初账项调整", "priorAdjAje"), ("期初重分类调整", "priorAdjRje"),
            ("账项调整本期增加", "currentAjeIncrease"), ("账项调整本期减少", "currentAjeDecrease"),
            ("重分类本期增加", "currentRjeIncrease"), ("重分类本期减少", "currentRjeDecrease"),
        ):
            index = _HEADER_INDEX[header]
            if index < len(cells):
                base[field] = _num(cells[index])
        for header, field in (
            ("相关决议索引号", "resolutionRef"),
            ("相关会计处理是否正确", "accountingCorrect"),
            ("备注", "remark"),
        ):
            index = _HEADER_INDEX[header]
            if index < len(cells) and cells[index] is not None:
                base[field] = _text(cells[index])
        placed.append((position, base))

    for line_no, cells, position in named:
        _put(line_no, cells, position)
    for line_no, cells in others:
        position = next((candidate for candidate in range(1, MAX_ROWS + 1) if candidate not in used), None)
        _put(line_no, cells, position)
    placed.sort(key=lambda item: item[0])
    return placed
