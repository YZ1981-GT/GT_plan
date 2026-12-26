"""页面形态明细行的读回和模板行位安放。

从 ``m_detail_sheet_io`` 拆出来，只为行数门。浮动行（没有 ``template_labels``）按文件顺序写，不截断。
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.m_detail_sheet_io import (
    DetailSheetSpec,
    like_prefix,
    normalize_stored_row,
)


async def load_page_rows(
    db: AsyncSession, wp_uuid: uuid.UUID, spec: DetailSheetSpec, warnings: list[str]
) -> list[dict[str, Any]] | None:
    """页面形态的逐行键。没有任何 ``-data`` 时返回 None，交给整表键回退。"""
    result = await db.execute(
        sa.text(
            "SELECT item_id, conclusion, remark FROM checklist_responses "
            "WHERE wp_id = :wp_id AND item_id LIKE :pattern ESCAPE '\\'"
        ),
        {"wp_id": str(wp_uuid), "pattern": like_prefix(spec.row_item_prefix)},
    )
    shape = re.compile(rf"{re.escape(spec.row_item_prefix)}(\d+)-data")
    found: dict[int, Any] = {}
    for item_id, conclusion, remark in result.fetchall():
        match = shape.fullmatch(item_id)
        if match is None:
            continue
        text = remark or conclusion
        if text is None or not str(text).strip():
            continue
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            warnings.append(f"库中「{item_id}」的内容不是有效的 JSON，已跳过")
            continue
        if isinstance(payload, dict):
            found[int(match.group(1))] = payload
    if not found:
        return None
    return [normalize_stored_row(spec, found[position]) for position in sorted(found)]


def place_template_rows(
    spec: DetailSheetSpec, rows: Sequence[Mapping[str, Any]], warnings: list[str]
) -> tuple[list[dict[str, Any]], list[int]]:
    """模板固定行按行名放进行位；没有 ``template_labels`` 的浮动行按文件顺序排，不截断。"""
    labels = spec.template_labels
    if not labels:
        return [dict(row) for row in rows], [spec.row_origin + index for index in range(len(rows))]
    named = {label: index for index, label in enumerate(labels) if label}
    slots: dict[int, dict[str, Any]] = {}
    pending: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        name = str(item.get(spec.key_column.field) or "").strip()
        slot = named.get(name)
        if slot is not None and slot not in slots:
            slots[slot] = item
        else:
            pending.append(item)
    for item in pending:
        free = next((index for index in range(len(labels)) if index not in slots), None)
        if free is None:
            warnings.append(f"「{item.get(spec.key_column.field) or '空行'}」没有对应的模板行位，已跳过")
            continue
        slots[free] = item
    ordered = sorted(slots)
    return [slots[index] for index in ordered], [spec.row_origin + index for index in ordered]
