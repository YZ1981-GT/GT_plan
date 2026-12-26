"""M8-2 明细行的落库形态。

唯一写入形态与前端 ``useM8Detail`` 相同：条目键 ``M8-2-row-{i}-data``（i 是页面行下标，
**从 0 起**），``remark`` 列存 ``STORED_FIELDS`` 这组 camelCase 键的 JSON。

旧导入形态用同一条目键但 JSON 是 snake_case（``name`` / ``unadj_begin`` …）且行号从 1 起：
读回时按字段映射转成页面形态，行号减 1 对齐页面下标；同一下标上的页面形态行优先。

纯函数，不访问数据库。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

ITEM_PREFIX = "M8-2-row-"
_ROW_ITEM = re.compile(r"M8-2-row-([0-9]+)-data")

#: 页面形态 JSON 的键，顺序与前端 ``useM8Detail._triggerSave`` 写的对象一致。
STORED_FIELDS: tuple[str, ...] = (
    "key", "itemName", "beginning", "increase", "decrease",
    "beginAje", "beginRje", "increaseAje", "decreaseAje", "increaseRje", "decreaseRje",
    "docReference", "refIndex", "remark",
)

#: 旧导入形态的 snake_case 字段 → 页面字段。旧形态多出的计算列（unadj_end、audited_*）
#: 页面现算，不落库。
LEGACY_FIELD_MAP: dict[str, str] = {
    "name": "itemName",
    "unadj_begin": "beginning",
    "unadj_increase": "increase",
    "unadj_decrease": "decrease",
    "adj_begin_aje": "beginAje",
    "adj_begin_rje": "beginRje",
    "aje_increase": "increaseAje",
    "aje_decrease": "decreaseAje",
    "rje_increase": "increaseRje",
    "rje_decrease": "decreaseRje",
    "ref_index": "refIndex",
    "remark": "remark",
}

_AMOUNT_FIELDS = frozenset({
    "beginning", "increase", "decrease", "beginAje", "beginRje",
    "increaseAje", "decreaseAje", "increaseRje", "decreaseRje",
})


def page_item_id(index: int) -> str:
    """第 ``index`` 行（从 0 起，与页面 ``rowIndex`` 一致）的条目键。"""
    return f"{ITEM_PREFIX}{index}-data"


def _num(value: Any) -> float:
    if value is None or value == "":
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
    for field in STORED_FIELDS:
        if field == "key":
            continue
        row[field] = 0.0 if field in _AMOUNT_FIELDS else ""
    return row


def _is_legacy(raw: dict[str, Any]) -> bool:
    """旧导入形态用 ``name`` / ``unadj_*``，页面形态用 ``itemName`` / ``beginning``。"""
    return "itemName" not in raw and any(key in raw for key in LEGACY_FIELD_MAP)


def normalize_row(raw: Any, fallback_key: str) -> dict[str, Any] | None:
    """页面形态或旧导入形态的一行 → ``STORED_FIELDS`` 字典。"""
    if not isinstance(raw, dict):
        return None
    source = raw
    if _is_legacy(raw):
        source = {field: raw.get(legacy) for legacy, field in LEGACY_FIELD_MAP.items()}
    row = blank_row(fallback_key if raw.get("key") is None else str(raw["key"]))
    for field in STORED_FIELDS:
        if field == "key" or field not in source or source[field] is None:
            continue
        row[field] = _num(source[field]) if field in _AMOUNT_FIELDS else _text(source[field])
    return row


def restore_rows(
    items: Iterable[tuple[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """还原页面行（下标从 0 起）。

    旧导入形态的行号从 1 起，减 1 后与页面下标对齐；同一下标上的页面形态行优先。
    返回 ``(行, 有内容的明细条目键)``。
    """
    legacy: dict[int, dict[str, Any]] = {}
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    for item_id, remark in items:
        item_id = str(item_id)
        match = _ROW_ITEM.fullmatch(item_id)
        if match is None or not remark:
            continue
        present.append(item_id)
        try:
            payload = json.loads(remark)
        except (TypeError, ValueError):
            continue
        index = int(match.group(1))
        row = normalize_row(payload, f"m8-import-{index}")
        if row is None:
            continue
        if _is_legacy(payload):
            legacy[max(index - 1, 0)] = row
        else:
            page[index] = row
    positioned = dict(legacy)
    positioned.update(page)
    return [positioned[index] for index in sorted(positioned)], present


def export_cells(row: dict[str, Any]) -> list[Any]:
    """一行页面数据 → 导出文件的列（列序同 ``PAGE_HEADERS``）。"""
    return [row[field] for field in STORED_FIELDS if field != "key"]


#: 页面形态的导出列头（与前端明细表的录入列一致；公式列页面现算，不导出）。
PAGE_HEADERS: tuple[str, ...] = (
    "项目", "期初数", "本期增加", "本期减少",
    "期初账项调整", "期初重分类调整", "本期增加账项调整", "本期减少账项调整",
    "本期增加重分类调整", "本期减少重分类调整", "文件依据", "索引号", "备注",
)


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """导入文件的行集合整体替换现有明细；同名项目沿用已有行的 key。

    项目名为空的行跳过（空行不该变成一条空白明细）。
    """
    pool: dict[str, list[dict[str, Any]]] = {}
    for row in existing:
        pool.setdefault(row["itemName"], []).append(row)
    value_fields = [field for field in STORED_FIELDS if field != "key"]
    merged: list[dict[str, Any]] = []
    for _line, cells in lines:
        name = _text(cells[0] if cells else None)
        if not name:
            continue
        candidates = pool.get(name)
        base = dict(candidates.pop(0)) if candidates else blank_row(f"m8-imp-{len(merged)}")
        base["itemName"] = name
        for offset, field in enumerate(value_fields[1:], start=1):
            if offset >= len(cells) or cells[offset] is None:
                continue
            base[field] = _num(cells[offset]) if field in _AMOUNT_FIELDS else _text(cells[offset])
        merged.append(base)
    return merged
