"""B 循环批量导入导出适配器（spec b60-bulk-package-b-cycle）。

B 循环只有 B60-1 工时表有导出导入（形态 B 路由 ``/api/b60-hour-budget/{wp_id}/…``）。通用工厂
``_kfgh_cycle_adapters._endpoint_for`` 按 ``/{api_prefix}/{suffix}`` 认端点，形态 B 中间夹着 ``{wp_id}``
认不出；路由的导入还会自己提交，违反批量层「只 flush、由 worker 提交」⇒ 手写适配器，直接调服务层。

目标底稿由批量清单给出：``resolve_instance`` 按页签编码找到 B60-1 自己，整册登记 ``PER_SHEET_BUNDLES``
不换成 B60 主底稿；服务层再核对底稿编码是 B60-1，不是就失败、不写库。
"""
from __future__ import annotations

import logging
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.bulk_tab.single_tab_adapter import AdapterSpec, TabImportResult, register_adapter

logger = logging.getLogger(__name__)

#: 目录 ``import_export.api_prefix``（``b_cycle_ie_manifest.yaml``）
B601_API_PREFIX = "b60-hour-budget"


async def _b601_export(db: AsyncSession, wp_id: str, sheet_code: str, mode: Literal["template", "data"]) -> bytes:
    from app.services import b60_hour_budget_io as svc

    return await (svc.export_template if mode == "template" else svc.export_data)(db, wp_id)


async def _b601_import(
    db: AsyncSession, wp_id: str, sheet_code: str, xlsx_bytes: bytes, strategy: str
) -> TabImportResult:
    from app.services import b60_hour_budget_io as svc
    from app.services.bulk_tab.conflict_resolver import ConflictRejected

    try:
        stats = await svc.import_data(db, wp_id, xlsx_bytes, strategy=strategy)
    except ConflictRejected:
        return TabImportResult(
            status="failed",
            errors=["B60-1 工时表已有数据，按「遇已有数据拒绝」未写入；要更新请改选「覆盖」或「只填空位」"],
        )
    except (svc.B601NotFound, ValueError) as exc:  # 结构不对 / 不是 B60-1 / 现存行坏 ⇒ 该表失败，不写库
        logger.warning("b60-1 bulk import failed: wp=%s sheet=%s: %s", wp_id, sheet_code, exc)
        return TabImportResult(status="failed", errors=[str(exc)])
    return TabImportResult(status="success", rows_imported=stats.updated + stats.added, warnings=list(stats.warnings))


def register_b_cycle_adapters() -> None:
    register_adapter(B601_API_PREFIX, AdapterSpec(export_fn=_b601_export, import_fn=_b601_import))


# 模块导入即注册（与 D / K F G H 两组同法）
register_b_cycle_adapters()
