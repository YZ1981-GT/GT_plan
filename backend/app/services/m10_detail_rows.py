"""M10-2 明细行的落库形态（spec ``writer-bulk-m10-review-followups`` R4）。

唯一写入形态与前端 ``useM10Detail`` 相同：条目键 ``M10-2-row-{n}-data``（n 是页面行序，从 1 起），
``remark`` 列存 ``STORED_FIELDS`` 这组 camelCase 键的 JSON。旧导入形态 ``M10-2-row-{NNNN}`` +
``conclusion`` + snake_case 只读兼容：按编号依次占第 1..L 行，同一行序上的页面形态行优先；
下一次页面保存或导入会整体改写成页面形态，并清空旧条目。

纯函数，不访问数据库。前端 ``restoreM10DetailRows`` 与本模块 ``restore_rows`` 对同一份样例
``backend/tests/fixtures/m10_detail_rows_cases.json`` 断言结果相同。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any
from uuid import uuid4

ITEM_PREFIX = "M10-2-row-"
_PAGE_ITEM = re.compile(r"M10-2-row-([0-9]+)-data")
_LEGACY_ITEM = re.compile(r"M10-2-row-([0-9]+)")

#: 页面形态 JSON 的键，顺序与前端 ``M10_DETAIL_STORED_FIELDS`` 一致。
STORED_FIELDS: tuple[str, ...] = (
    "key", "instrumentType", "instrumentName", "issueDate", "faceValue", "couponRate",
    "maturityDate", "isRedeemable", "isConvertible", "conversionPrice", "distributionMethod",
    "beginning", "grossIssuance", "issuanceCost", "redemption", "conversion",
    "unadjustedEnd", "ajeAmount", "rjeAmount", "interestDue", "interestPaid",
    "accruedUnpaid", "isDeferrable", "isDeferred", "deferralPeriods", "classification",
    "remark", "distributionRemark",
)

INSTRUMENT_TYPE_LABELS: dict[str, str] = {
    "perpetualBond": "永续债",
    "preferredStock": "优先股",
    "convertible": "转股特征工具",
}
CLASSIFICATION_LABELS: dict[str, str] = {"equity": "权益工具", "liability": "金融负债"}

#: 金额按分比较。
_SAME = 0.005


def page_item_id(position: int) -> str:
    """第 ``position`` 行（从 1 起）的条目键。"""
    return f"{ITEM_PREFIX}{position}-data"


def _num(value: Any) -> float:
    """同前端 ``storedNumber``：去掉 % 与千分位逗号后取数，取不到按 0。"""
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, str):
        value = value.replace("%", "").replace(",", "").strip()
        if not value:
            return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _flag(value: Any) -> bool:
    """同前端 ``storedBoolean``。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value == 1:
        return True
    return str(value).lower() in {"1", "true", "yes", "是"}


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _first(source: dict[str, Any], *keys: str) -> Any:
    """JS ``a ?? b ?? c``：取第一个不是 null / 缺失的值。"""
    for key in keys:
        value = source.get(key)
        if value is not None:
            return value
    return None


def _instrument_type(value: Any) -> str:
    text = _text(value)
    if text == "preferredStock" or "优先股" in text:
        return "preferredStock"
    if text == "convertible" or "转股" in text or "可转换" in text:
        return "convertible"
    return "perpetualBond"


def _classification(value: Any) -> str:
    text = _text(value)
    if text == "equity" or "权益" in text:
        return "equity"
    if text == "liability" or "负债" in text:
        return "liability"
    return ""


def end_balance(row: dict[str, Any]) -> float:
    """页面现算的期末：期初 + (发行总额 − 发行费用) − (赎回 + 转换)。"""
    return row["beginning"] + (row["grossIssuance"] - row["issuanceCost"]) - (
        row["redemption"] + row["conversion"]
    )


def normalize_row(raw: Any, fallback_key: str) -> dict[str, Any] | None:
    """页面形态或旧导入形态的一行 → ``STORED_FIELDS`` 字典（同前端 ``normalizeM10StoredDetailRow``）。"""
    return _normalize(raw, fallback_key) if isinstance(raw, dict) else None


def _normalize(raw: dict[str, Any], fallback_key: str) -> dict[str, Any]:
    instrument_type = _instrument_type(_first(raw, "instrumentType", "instrument_type"))
    beginning = _num(_first(raw, "beginning", "period_begin"))
    gross = _num(_first(raw, "grossIssuance", "issued_this_period"))
    cost = _num(raw.get("issuanceCost"))
    redemption = _num(_first(raw, "redemption", "redeemed_this_period"))
    conversion = _num(raw.get("conversion"))
    imported_end = _first(raw, "endBalance", "period_end")
    end = (
        beginning + (gross - cost) - (redemption + conversion)
        if imported_end is None
        else _num(imported_end)
    )
    unadjusted = _first(raw, "unadjustedEnd", "period_end")
    key = raw.get("key")
    return {
        "key": fallback_key if key is None else str(key),
        "instrumentType": instrument_type,
        "instrumentName": _text(_first(raw, "instrumentName", "instrument_name")),
        "issueDate": _text(_first(raw, "issueDate", "issue_date")),
        "faceValue": _num(_first(raw, "faceValue", "issue_amount")),
        "couponRate": _num(_first(raw, "couponRate", "coupon_rate")),
        "maturityDate": _text(_first(raw, "maturityDate", "maturity")),
        "isRedeemable": _flag(raw.get("isRedeemable")),
        "isConvertible": _flag(raw.get("isConvertible")) or instrument_type == "convertible",
        "conversionPrice": _num(raw.get("conversionPrice")),
        "distributionMethod": _text(raw.get("distributionMethod")),
        "beginning": beginning,
        "grossIssuance": gross,
        "issuanceCost": cost,
        "redemption": redemption,
        "conversion": conversion,
        "unadjustedEnd": end if unadjusted is None else _num(unadjusted),
        "ajeAmount": _num(raw.get("ajeAmount")),
        "rjeAmount": _num(raw.get("rjeAmount")),
        "interestDue": _num(_first(raw, "interestDue", "interest_dividend")),
        "interestPaid": _num(raw.get("interestPaid")),
        "accruedUnpaid": _num(raw.get("accruedUnpaid")),
        "isDeferrable": _flag(raw.get("isDeferrable")),
        "isDeferred": _flag(raw.get("isDeferred")),
        "deferralPeriods": _num(raw.get("deferralPeriods")),
        "classification": _classification(raw.get("classification")),
        "remark": _text(raw.get("remark")),
        "distributionRemark": _text(raw.get("distributionRemark")),
    }


def restore_rows(
    items: Iterable[tuple[str, Any, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """按前端同一规则还原页面行（同 ``restoreM10DetailRows``）。

    ``items`` 是 ``(item_id, remark, conclusion)``。旧导入形态按编号依次占第 1..L 行，
    页面形态按自身行序覆盖或追加；行序按数字排（``row-10`` 在 ``row-2`` 之后）。
    返回 ``(行, 有内容的明细条目键)``，后者供整体改写时清空没有被覆盖的旧条目。
    """
    legacy: list[tuple[int, dict[str, Any]]] = []
    page: dict[int, dict[str, Any]] = {}
    present: list[str] = []
    for item_id, remark, conclusion in items:
        item_id = str(item_id)
        page_match = _PAGE_ITEM.fullmatch(item_id)
        legacy_match = None if page_match else _LEGACY_ITEM.fullmatch(item_id)
        if page_match is None and legacy_match is None:
            continue
        raw = remark or conclusion
        if not raw:
            continue
        present.append(item_id)
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue
        row = normalize_row(payload, f"m10-import-{item_id[len(ITEM_PREFIX):]}")
        if row is None:
            continue
        if page_match is not None:
            page[int(page_match.group(1))] = row
        elif legacy_match is not None:
            legacy.append((int(legacy_match.group(1)), row))
    legacy.sort(key=lambda entry: entry[0])
    positioned = {index: row for index, (_number, row) in enumerate(legacy, start=1)}
    positioned.update(page)
    return [positioned[position] for position in sorted(positioned)], present


def exported_end(row: dict[str, Any]) -> float:
    """导出的「期末余额」：未审期末；它为 0（页面录入的行不填它）时导出页面现算的期末。"""
    return row["unadjustedEnd"] or end_balance(row)


def export_cells(position: int, row: dict[str, Any]) -> list[Any]:
    """一行页面数据 → 导出文件 14 列（列序同服务层 ``_M10_2_HEADERS``）。"""
    return [
        position,
        row["instrumentName"],
        INSTRUMENT_TYPE_LABELS.get(row["instrumentType"], ""),
        row["issueDate"],
        row["maturityDate"],
        row["faceValue"],
        row["couponRate"],
        row["beginning"],
        row["grossIssuance"],
        row["redemption"] + row["conversion"],
        row["interestDue"],
        exported_end(row),
        CLASSIFICATION_LABELS.get(row["classification"], ""),
        row["remark"],
    ]


def cell_text(value: Any) -> str:
    """导入单元格 → 文本；日期单元格转成页面用的 YYYY-MM-DD。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _apply_line(
    line: int,
    cells: Sequence[Any],
    base: dict[str, Any] | None,
    warnings: list[str],
) -> dict[str, Any]:
    """一行导入值叠到配对的已有行上；没有配对时从默认行开始。"""

    def at(index: int) -> Any:
        return cells[index] if index < len(cells) else None

    row = dict(base) if base is not None else _normalize({}, f"m10-imp-{uuid4().hex[:12]}")
    name = cell_text(at(1))
    type_text = cell_text(at(2))
    row["instrumentName"] = name
    if type_text or base is None:
        row["instrumentType"] = _instrument_type(type_text)
    row["isConvertible"] = bool(row["isConvertible"]) or row["instrumentType"] == "convertible"
    row["issueDate"] = cell_text(at(3))
    row["maturityDate"] = cell_text(at(4))
    for field, index in (
        ("faceValue", 5), ("couponRate", 6), ("beginning", 7), ("grossIssuance", 8), ("interestDue", 10),
    ):
        row[field] = _num(at(index))

    # 文件只有「本期赎回/转换」一列：和库里两项之和相同就保留原拆分，不同则转换额尽量保留、其余记为赎回。
    reduction = _num(at(9))
    if base is None or abs(reduction - (base["redemption"] + base["conversion"])) >= _SAME:
        kept = min(base["conversion"], max(reduction, 0.0)) if base is not None else 0.0
        if base is not None and base["conversion"]:
            warnings.append(
                f"第{line}行「{name}」：本期赎回/转换改为 {reduction:,.2f}，"
                f"转换保留 {kept:,.2f}、其余记为赎回，请在页面核对"
            )
        row["redemption"], row["conversion"] = reduction - kept, kept

    # 「期末余额」与导出时的值相同就不动未审期末（页面录入的行未审期末是 0，导出的是现算期末）。
    end = _num(at(11))
    if base is None or abs(end - exported_end(base)) >= _SAME:
        row["unadjustedEnd"] = end
    row["classification"] = _classification(cell_text(at(12)))
    row["remark"] = cell_text(at(13))
    return row


def merge_import(
    lines: Sequence[tuple[int, Sequence[Any]]],
    existing: Sequence[dict[str, Any]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    """导入文件的行集合整体替换现有明细；同名工具沿用已有行的页面专有字段（发行费用、AJE/RJE、递延等）。

    ``lines`` 是 ``(Excel 行号, 单元格)``，已剔除空行与工具名称为空的行。同名多行按出现顺序依次配对。
    """
    pool: dict[str, list[dict[str, Any]]] = {}
    for row in existing:
        pool.setdefault(row["instrumentName"], []).append(row)
    merged: list[dict[str, Any]] = []
    for line, cells in lines:
        candidates = pool.get(cell_text(cells[1] if len(cells) > 1 else None))
        base = candidates.pop(0) if candidates else None
        merged.append(_apply_line(line, cells, base, warnings))
    return merged
