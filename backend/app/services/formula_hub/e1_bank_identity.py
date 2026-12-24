"""E1-3 银行明细行身份校验（前端负责修复，后端写边界与 health 共用）。"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

BANK_ROWS_ITEM = "E1-bank-detail-rows"


def parse_bank_rows(raw: Any) -> list[Any] | None:
    """解析银行行 JSON；缺值 / 非数组 / 无法解析返回 None，空数组是合法数组。"""
    if raw is None or raw == "":
        return None
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, list) else None


def bank_row_identity_issues(raw: Any) -> list[dict[str, Any]]:
    """返回稳定问题清单；合法行为空列表，不静默生成或改写 id。"""
    rows = parse_bank_rows(raw)
    if rows is None:
        return [{"code": "invalid_payload", "index": None, "message": "银行明细必须是 JSON 行数组"}]
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(rows):
        if not isinstance(item, Mapping):
            issues.append({"code": "invalid_payload", "index": index, "message": f"第 {index + 1} 行不是对象"})
            continue
        row_id = str(item.get("id") or "").strip()
        if not row_id:
            issues.append({"code": "missing_id", "index": index, "message": f"第 {index + 1} 行缺少稳定 id"})
        elif row_id in seen:
            issues.append({"code": "duplicate_id", "index": index, "id": row_id,
                           "message": f"第 {index + 1} 行 id 与前面重复：{row_id}"})
        else:
            seen.add(row_id)
    return issues
