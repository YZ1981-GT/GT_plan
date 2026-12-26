"""M6-2 明细行的落库形态。

唯一写入形态与前端 ``useM6Detail`` / ``M6TabDetail`` 相同：条目键 ``M6-2-row-{n}-data``
（n 是页面行序，从 1 起），``remark`` 列存 ``STORED_FIELDS`` 这组 camelCase 键的 JSON。

旧导入形态 ``M6-2-row{n}-{表头}``（每格一个条目、remark 存单元格文本）只读兼容：
按行号归并成一行，表头按下面的映射转成页面字段；同一行序上的页面形态行优先。
下一次页面保存或导入会整体改写成页面形态。

纯函数，不访问数据库。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

ITEM_PREFIX = "M6-2-row-"
_PAGE_ITEM = re.compile(r"M6-2-row-([0-9]+)-data")
_LEGACY_ITEM = re.compile(r"M6-2-row([0-9]+)-(.+)")

#: 页面形态 JSON 的键，顺序与前端 ``M6TabDetail.handleSave`` 写的对象一致。
STORED_FIELDS: tuple[str, ...] = (
    "key", "itemName", "category", "isFormula", "unadjustedAmount", "ajeAmount", "rjeAmount",
    "remark", "refIndex", "source",
)

#: 旧导入形态的表头 → 页面字段。只有能对上页面列的才映射，其余表头（本期/上期拆开的
#: 分配链列）页面没有对应列，导入时忽略并在 warnings 里说明。
HEADER_TO_FIELD: dict[str, str] = {
    "项目": "itemName",
    "未审数": "unadjustedAmount",
    "AJE调整": "ajeAmount",
    "RJE调整": "rjeAmount",
}

#: 页面行类别（与前端 ``M6DetailCategory`` 一致）。导入按项目名称关键字归类，归不上记 adjustment。
_CATEGORY_BY_KEYWORD: tuple[tuple[str, str], ...] = (
    ("上年年末", "retained-beginning"),
    ("期初", "retained-beginning"),
    ("会计政策", "policy-change"),
    ("前期差错", "prior-error"),
    ("本年净利润", "net-profit"),
    ("本期净利润", "net-profit"),
    ("法定盈余", "statutory-surplus"),
    ("任意盈余", "discretionary-surplus"),
    ("应付现金股利", "ordinary-dividend"),
    ("普通股股利", "ordinary-dividend"),
    ("优先股股利", "preferred-dividend"),
    ("转作股本", "preferred-dividend"),
    ("其他", "other-distribution"),
    ("年末余额", "retained-end"),
    ("期末", "retained-end"),
)


def page_item_id(position: int) -> str:
    """第 ``position`` 行（从 1 起）的条目键。"""
    return f"{ITEM_PREFIX}{position}-data"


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


def _category(item_name: str) -> str:
    for keyword, category in _CATEGORY_BY_KEYWORD:
        if keyword in item_name:
            return category
    return "adjustment"


def blank_row(key: str) -> dict[str, Any]:
    """页面一行的初值（与前端 ``initDefaultRows`` 同形）。"""
    return {
        "key": key,
        "itemName": "",
        "category": "adjustment",
        "isFormula": False,
        "unadjustedAmount": 0.0,
        "ajeAmount": 0.0,
        "rjeAmount": 0.0,
        "remark": "",
        "refIndex": "",
        "source": "",
    }


def normalize_row(raw: Any, fallback_key: str) -> dict[str, Any] | None:
    """页面形态的一行 → ``STORED_FIELDS`` 字典。"""
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("itemName"))
    category = _text(raw.get("category")) or _category(name)
    return {
        "key": fallback_key if raw.get("key") is None else str(raw["key"]),
        "itemName": name,
        "category": category,
        "isFormula": bool(raw.get("isFormula")),
        "unadjustedAmount": _num(raw.get("unadjustedAmount")),
        "ajeAmount": _num(raw.get("ajeAmount")),
        "rjeAmount": _num(raw.get("rjeAmount")),
        "remark": _text(raw.get("remark")),
        "refIndex": _text(raw.get("refIndex")),
        "source": _text(raw.get("source")),
    }


def restore_rows(
    items: Iterable[tuple[str, Any]],
    warnings: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """按前端同一规则还原页面行。

    ``items`` 是 ``(item_id, remark)``。旧导入形态按行号归并，页面形态按自身行序覆盖；
    行序按数字排。返回 ``(行, 有内容的明细条目键)``，后者供整体改写时清空旧条目。

    旧宽表里页面没有对应列的表头（期初未分配利润、本年净利润等）会被忽略；
    传入 ``warnings`` 时把被忽略的表头记进去，否则静默跳过。
    """
    legacy: dict[int, dict[str, Any]] = {}
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    ignored_headers: set[str] = set()
    for item_id, remark in items:
        item_id = str(item_id)
        if not remark:
            continue
        page_match = _PAGE_ITEM.fullmatch(item_id)
        legacy_match = None if page_match else _LEGACY_ITEM.fullmatch(item_id)
        if page_match is None and legacy_match is None:
            continue
        present.append(item_id)
        if page_match is not None:
            try:
                payload = json.loads(remark)
            except (TypeError, ValueError):
                continue
            row = normalize_row(payload, f"m6-import-{page_match.group(1)}")
            if row is not None:
                page[int(page_match.group(1))] = row
            continue
        assert legacy_match is not None
        header = legacy_match.group(2)
        field = HEADER_TO_FIELD.get(header)
        if field is None:
            ignored_headers.add(header)
            continue
        row_no = int(legacy_match.group(1))
        row = legacy.setdefault(row_no, blank_row(f"m6-legacy-{row_no}"))
        if field == "itemName":
            row["itemName"] = _text(remark)
            row["category"] = _category(row["itemName"])
        else:
            row[field] = _num(remark)
    if warnings is not None and ignored_headers:
        warnings.append(
            "旧模板的这些列在页面上没有对应列，已忽略：" + "、".join(sorted(ignored_headers))
        )
    positioned = dict(legacy)
    positioned.update(page)
    return [positioned[position] for position in sorted(positioned)], present


def export_cells(row: dict[str, Any]) -> list[Any]:
    """一行页面数据 → 导出文件的列（列序同 ``_M6_2_PAGE_HEADERS``）。"""
    return [
        row["itemName"],
        row["unadjustedAmount"],
        row["ajeAmount"],
        row["rjeAmount"],
        row["refIndex"],
        row["remark"],
        row["source"],
    ]


#: 页面形态的导出列头（与前端明细表列一致，不再用旧的 19 列宽表）。
PAGE_HEADERS: tuple[str, ...] = ("项目", "未审数", "AJE调整", "RJE调整", "索引号", "备注", "来源")

_HEADER_INDEX = {header: index for index, header in enumerate(PAGE_HEADERS)}


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """导入文件的行集合整体替换现有明细；同名项目沿用已有行的 key / category / isFormula。

    ``lines`` 是 ``(Excel 行号, 单元格)``，已剔除空行。同名多行按出现顺序依次配对。
    """
    pool: dict[str, list[dict[str, Any]]] = {}
    for row in existing:
        pool.setdefault(row["itemName"], []).append(row)
    merged: list[dict[str, Any]] = []
    for _line, cells in lines:
        name = _text(cells[0] if cells else None)
        candidates = pool.get(name)
        base = dict(candidates.pop(0)) if candidates else blank_row(f"m6-imp-{len(merged) + 1}")
        base["itemName"] = name
        # 新行（库里没有同名项目）才按名称归类；已有行保持原类别，避免关键字误判改掉用户的分类
        if base["key"].startswith("m6-imp-"):
            base["category"] = _category(name)
        for header, field in (
            ("未审数", "unadjustedAmount"), ("AJE调整", "ajeAmount"), ("RJE调整", "rjeAmount"),
        ):
            index = _HEADER_INDEX[header]
            if index < len(cells):
                base[field] = _num(cells[index])
        for header, field in (("索引号", "refIndex"), ("备注", "remark"), ("来源", "source")):
            index = _HEADER_INDEX[header]
            if index < len(cells) and cells[index] is not None:
                base[field] = _text(cells[index])
        merged.append(base)
    return merged
