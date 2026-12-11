"""报表展示顺序：按 report_config 行次排，去掉版式别名行（spec formula-hub-data-chain-closure §12）。

库内编码以库为准、不连续（致同版新增行编码排在最后），展示 / 导出 / 快照一律按行次排，不按编码排；
版式别名行（``formula_source = layout_alias``，值 = ROW(留下的行)）只给按编码取数的地方用，不展示。
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_models import FinancialReportType, ReportConfig
from app.services.report_layout_conversion import LAYOUT_ALIAS_SOURCE

logger = logging.getLogger(__name__)
_UNKNOWN = 10 ** 6


@dataclass
class LayoutInfo:
    positions: dict[str, int] = field(default_factory=dict)
    aliases: set[str] = field(default_factory=set)

    def key(self, code: str) -> tuple[int, str]:
        return (self.positions.get(code, _UNKNOWN), code)


def _rt(report_type: Any) -> str:
    return report_type.value if hasattr(report_type, "value") else str(report_type)


def _code(row: Any, attr: str) -> str:
    return str((row.get(attr) if isinstance(row, dict) else getattr(row, attr, None)) or "")


async def layout_info(db: AsyncSession, standard: str, report_types: Iterable[Any] | None = None
                      ) -> dict[str, LayoutInfo]:
    """{报表类型: LayoutInfo}；``report_types`` 为空取该准则全部报表。"""
    q = sa.select(ReportConfig.report_type, ReportConfig.row_code, ReportConfig.row_number,
                  ReportConfig.formula_source).where(
        ReportConfig.applicable_standard == standard, ReportConfig.is_deleted == sa.false())
    wanted = [FinancialReportType(_rt(r)) for r in (report_types or [])]
    if wanted:
        q = q.where(ReportConfig.report_type.in_(wanted))
    out: dict[str, LayoutInfo] = {}
    for rt, code, number, source in (await db.execute(q)).all():
        info = out.setdefault(_rt(rt), LayoutInfo())
        if source == LAYOUT_ALIAS_SOURCE:
            info.aliases.add(code)
        else:
            info.positions[code] = int(number or 0)
    return out


async def project_standard(db: AsyncSession, project_id: UUID) -> str:
    from app.services.report_config_service import ReportConfigService
    return await ReportConfigService.resolve_applicable_standard(db, project_id)


def order_rows(rows: Sequence[Any], infos: dict[str, LayoutInfo], *, code_attr: str = "row_code",
               type_attr: str = "report_type", report_type: Any = None, drop_aliases: bool = True) -> list[Any]:
    """按（报表类型原顺序，行次）排，默认去掉别名行（``drop_aliases=False`` 时别名行排在最后，给按编码查值的快照用）。
    ``report_type`` 给定时所有行按这一张表排。"""
    type_order: dict[str, int] = {}
    keyed = []
    for i, r in enumerate(rows):
        rt = _rt(report_type) if report_type is not None else _rt(
            r.get(type_attr) if isinstance(r, dict) else getattr(r, type_attr, ""))
        info = infos.get(rt) or LayoutInfo()
        code = _code(r, code_attr)
        if code in info.aliases and drop_aliases:
            continue
        type_order.setdefault(rt, len(type_order))
        keyed.append(((type_order[rt], *info.key(code), i), r))
    return [r for _, r in sorted(keyed, key=lambda x: x[0])]


async def order_report_rows(db: AsyncSession, project_id: UUID, rows: Sequence[Any], *,
                            report_type: Any = None, standard: str | None = None,
                            code_attr: str = "row_code", type_attr: str = "report_type",
                            drop_aliases: bool = True) -> list[Any]:
    """读出的报表行（ORM / dict）→ 展示顺序（默认去别名行）。"""
    if not rows:
        return list(rows)
    types = [report_type] if report_type is not None else None
    try:
        async with db.begin_nested():  # 读不到版式（缺表 / 只读替身）时按原顺序返回，不连带调用方事务
            std = standard or await project_standard(db, project_id)
            infos = await layout_info(db, std, types)
    except Exception as exc:  # noqa: BLE001
        logger.warning("报表版式顺序读取失败，按原顺序返回：%s", exc)
        return list(rows)
    return order_rows(rows, infos, code_attr=code_attr, type_attr=type_attr, report_type=report_type,
                      drop_aliases=drop_aliases)
