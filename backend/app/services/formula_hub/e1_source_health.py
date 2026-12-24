"""E1 公式值来源健康：当前 checklist 生产重算值与 provenance 精确对账。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

import sqlalchemy as sa

from app.services.formula_hub.e1_bank_identity import BANK_ROWS_ITEM, bank_row_identity_issues

logger = logging.getLogger(__name__)


def _number(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _same(left: Any, right: Any) -> bool:
    a, b = _number(left), _number(right)
    return abs(a - b) <= Decimal("0.000001") if a is not None and b is not None else left == right


def _utc(value: datetime | str | None) -> datetime | None:
    """把驱动/测试夹具返回的 naive 或 ISO 时间统一按 UTC 比较与输出。"""
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise TypeError(f"不支持的时间类型: {type(value).__name__}")
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _source_item_ids(cvs: Any) -> set[str]:
    """所有会影响 E1 provenance 计算的 checklist item；不能从输出前缀反推。"""
    from app.services.formula_hub.e1_adjudication_values import adjudication_input_items

    return {BANK_ROWS_ITEM, *(spec.item for spec in cvs.SPECS["E1"]), *adjudication_input_items()}


def _latest_relevant_update(rows: list[Mapping[str, Any]], item_ids: set[str]) -> datetime | None:
    return max((_utc(row["updated_at"]) for row in rows
                if row.get("updated_at") is not None and str(row.get("item_id")) in item_ids), default=None)


def classify_source_health(
    expected: Mapping[str, Any], actual: Mapping[str, Any], *, invalid_rows: int = 0,
    source_updated_at: datetime | None = None, provenance_updated_at: datetime | None = None,
) -> dict[str, Any]:
    """纯分类器；时间取 actual 中最旧记录，确保整批都不早于源。"""
    source_updated_at = _utc(source_updated_at)
    provenance_updated_at = _utc(provenance_updated_at)
    base = {"expected_count": len(expected), "actual_count": len(actual),
            "invalid_row_count": invalid_rows,
            "source_updated_at": source_updated_at.isoformat() if source_updated_at else None,
            "provenance_updated_at": provenance_updated_at.isoformat() if provenance_updated_at else None}
    if invalid_rows:
        return {**base, "status": "invalid", "text": "E1 银行明细行标识异常",
                "reason": f"有 {invalid_rows} 行缺少或重复 id，逐行值来源无法完整追溯"}
    if not expected and not actual:
        return {**base, "status": "no_source", "text": "E1 暂无可记录的值来源",
                "reason": "对应底稿尚未填写，不生成占位 0"}
    if expected and not actual:
        return {**base, "status": "missing", "text": "E1 值来源尚未生成",
                "reason": f"当前应有 {len(expected)} 条来源，请执行统一刷新"}
    missing = set(expected) - set(actual)
    extra = set(actual) - set(expected)
    changed = [key for key in set(expected) & set(actual) if not _same(expected[key], actual[key])]
    time_stale = bool(source_updated_at and provenance_updated_at and provenance_updated_at < source_updated_at)
    if missing or extra or changed or time_stale:
        details = []
        if missing:
            details.append(f"缺 {len(missing)} 条")
        if extra:
            details.append(f"多 {len(extra)} 条旧记录")
        if changed:
            details.append(f"{len(changed)} 条值不一致")
        if time_stale:
            details.append("来源更新时间早于底稿")
        return {**base, "status": "stale", "text": "E1 值来源待刷新",
                "reason": "；".join(details) + "，请执行统一刷新"}
    return {**base, "status": "fresh", "text": "E1 值来源已同步",
            "reason": f"当前 {len(actual)} 条来源与底稿数据一致"}


async def compute_e1_source_health(db: Any, wp_id: Any, project_id: Any, year: int | None) -> dict[str, Any]:
    """只读核验本底稿全部 E1 checklist 来源；异常返回 unknown，不影响公式列表。"""
    if year is None:
        return {"status": "unknown", "text": "E1 值来源无法核验", "reason": "项目未设置审计年度",
                "expected_count": 0, "actual_count": 0, "invalid_row_count": 0}
    try:
        from app.models.formula_value_models import FormulaValueProvenance as P
        from app.services.formula_hub import checklist_value_sources as cvs

        async with db.begin_nested():
            rows = (await db.execute(sa.text(
                "SELECT item_id, remark, conclusion, updated_at FROM checklist_responses "
                "WHERE wp_id = :wp AND item_id LIKE 'E1-%'"
            ), {"wp": str(wp_id)})).mappings().all()
        responses = {str(row["item_id"]): {"remark": row["remark"], "conclusion": row["conclusion"]}
                     for row in rows}
        bank_raw = (responses.get(BANK_ROWS_ITEM) or {}).get("remark")
        issues = bank_row_identity_issues(bank_raw) if bank_raw not in (None, "") else []
        expected_records = cvs.records(wp_id, responses, "E1")
        expected = {record[0]: record[1] for record in expected_records}
        prefixes = tuple(cvs.prune_prefixes(wp_id, "E1"))
        source_items = _source_item_ids(cvs)
        source_at = _latest_relevant_update(rows, source_items)
        async with db.begin_nested():
            found = (await db.execute(sa.select(P.value_key, P.value, P.updated_at).where(
                P.project_id == project_id, P.year == year, P.domain == "wp",
                P.value_key.startswith(f"wp:{wp_id}:", autoescape=True),
            ))).all()
        scoped = [(key, value, updated) for key, value, updated in found if str(key).startswith(prefixes)]
        actual = {str(key): value for key, value, _updated in scoped}
        # 取最旧记录：整批每一条都不得早于源数据。
        provenance_at = min((_utc(updated) for _key, _value, updated in scoped if updated is not None), default=None)
        return classify_source_health(expected, actual, invalid_rows=len(issues),
                                      source_updated_at=source_at, provenance_updated_at=provenance_at)
    except Exception as exc:  # noqa: BLE001 — 只读健康提示 fail-open
        logger.warning("E1 值来源健康核验失败 wp=%s: %s", wp_id, exc)
        return {"status": "unknown", "text": "E1 值来源无法核验",
                "reason": f"读取失败：{type(exc).__name__}",
                "expected_count": 0, "actual_count": 0, "invalid_row_count": 0}
