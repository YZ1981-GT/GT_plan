"""D4-2 主营业务收入明细跟随序时账（spec d3-d4-formula-hub-linkage §4.2）：统一刷新时按 6001 序时账贷方「产品 × 月」重建月份列。

合并规则见通用件 :mod:`detail_seed`；四表列 = 1~12 月（取数与 D4-2「从序时账导入」同一 resolver
``d4_ledger_monthly_by_product``：6001 叶子科目名为产品、贷方发生额按月汇总），种子记录 ``D4-2-seed-meta`` =
``{产品: [12 个月]}``。人工列（本期审计调整 / 上期 / 备注 / 价格异常）不动；上期不取（上年序时账不在本年数据集）。
🔴 原「从序时账导入」整批追加、不去重，导两次就是两倍；跟随按产品名逐行合并。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import detail_seed as core
from app.services.formula_hub.d4_adjudication import MAIN_ITEM

SEED_META_ITEM = "D4-2-seed-meta"
MONTHS = 12


def empty_row(name: str) -> dict[str, Any]:
    """前端 ``useD4RevenueDetail.addRow`` 的形状（存储格式不含派生列）。"""
    return {"rowId": f"rv-seed-{uuid.uuid4().hex[:12]}", "product": name, "months": [0] * MONTHS,
            "auditAdjustment": 0, "priorUnadjusted": 0, "priorAdjustment": 0, "remark": "序时账跟随"}


def _read(row: Mapping[str, Any]) -> list[Any]:
    months = row.get("months")
    months = list(months) if isinstance(months, list) else []
    return (months + [0] * MONTHS)[:MONTHS]


def _write(row: dict[str, Any], values: Sequence[float]) -> None:
    row["months"] = [round(float(v), 2) for v in values]


SPEC = core.SeedSpec(
    detail_item=MAIN_ITEM, meta_item=SEED_META_ITEM, name_field="product",
    read_four=_read, write_four=_write,
    entry_four=lambda e: list(e["months"])[:MONTHS], entry_name=lambda e: e["product"],
    empty_row=lambda _seq, name: empty_row(name), recalc=lambda r: r,
    detail_label="D4-2 ", source_label=" 6001 序时账贷方（产品 × 月）", unit="个产品",
    refollow_hint="要让这些行重新跟随序时账：把该产品的月份清成与序时账一致（或删行后统一刷新）",
)


def report_text(report: Mapping[str, Any], total: int) -> str:
    return core.report_text(SPEC, report, total)


async def seed_detail(db, project_id: uuid.UUID, year: int,
                      remarks: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any] | None]:
    """跟随序时账：``(要写的条目, 报告或 None（没开）)``。门控同 D1 / D2 / D3。"""
    from app.services.auto_data_resolvers._d4_revenue import _resolve_d4_ledger_monthly_by_product

    if not core.enabled():
        return {}, None
    try:
        result = await core.side_session_call(db, lambda s: _resolve_d4_ledger_monthly_by_product(s, project_id, year))
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("D4-2 跟随序时账读取失败: %s", exc)
        return {}, {"skipped": "读取 6001 序时账失败（已记日志），D4-2 本次不跟随", "entries": 0}
    entries = [r for r in (result or {}).get("rows") or [] if str(r.get("product") or "").strip()]
    if not entries:
        return {}, {"skipped": "序时账没有 6001 贷方发生额，D4-2 不跟随", "entries": 0}
    writes, report = core.writes_for(SPEC, remarks, entries, MONTHS)
    report["entries"] = len(entries)
    report["closing"] = round(sum(float(r.get("annual") or 0) for r in entries), 2)
    return writes, report
