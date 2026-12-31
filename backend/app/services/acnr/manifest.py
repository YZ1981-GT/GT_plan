"""ACNR manifest — bulk I/E manifest 生成服务层

提供 `list_import_export(db, project_id, cycle?)` 方法，从 catalog 读取
启用 import_export 的 sheet 条目，通过 resolve_instance 解析项目内 wp_id，
返回可直接用于 bulk ZIP 导入导出的 manifest 清单。

核心铁律（R18.6 / R-ROUTE）：
  I/E 路由只认 catalog 的 api_prefix + item_id。
  不从 d*_import_export.py 动态提取，只从 catalog 的 import_export 段读取。

Requirements: 18.6
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.acnr.catalog import list_sheets
from app.services.acnr.resolver import resolve_instance

logger = logging.getLogger(__name__)


async def _host_wp_id(db: AsyncSession, wp_id: UUID, resolved: str) -> str:
    """页签目标落科目主底稿（spec trim-review-residual-fixes R3.1）。

    D2-6、H1-3 等同组件子底稿按页签编码会解析到子底稿自己的 id：导出读子底稿（空包）、导入写子底稿（页面打开转
    主底稿后看不到，还让子底稿判为分叉、不再转）。查不到主底稿或查询失败按原 id（旧行为），只记日志。
    """
    from app.services.wp_account_host import host_workpaper_id

    try:
        host = await host_workpaper_id(db, wp_id)
    except Exception:  # noqa: BLE001 —— 解析主底稿失败不挡整个清单
        logger.warning("manifest host_workpaper_id failed: wp=%s", wp_id, exc_info=True)
        return resolved
    return str(host) if host else resolved


async def list_import_export(
    db: AsyncSession,
    project_id: UUID,
    cycle: str | None = None,
) -> list[dict[str, Any]]:
    """List I/E manifest entries from catalog, resolved with project wp_ids.

    Each entry: {sheet_code, api_prefix, item_id, storage_field, import_order,
                 depends_on_sheets, wp_id, jump_route}

    I/E routes only recognize catalog's api_prefix + item_id (R18.6/R-ROUTE).

    Logic:
      1. Call catalog.list_sheets(cycle=cycle, import_export_only=True) to get
         sheets with I/E enabled.
      2. For each sheet, extract import_export segment (api_prefix, item_id, etc.)
      3. Call resolve_instance(db, project_id, parent_wp_code, sheet_code) to get wp_id.
      4. Return sorted by import_order.

    Args:
        db: Async database session for resolve_instance queries.
        project_id: Project UUID — required for wp_id resolution.
        cycle: Optional cycle filter (e.g. "D"). If None, returns all cycles.

    Returns:
        List of manifest entry dicts sorted by import_order, each containing:
        - sheet_code: Tab encoding (e.g. "D2-2")
        - api_prefix: I/E endpoint prefix (e.g. "d2")
        - item_id: checklist_responses item_id (str or list[str])
        - storage_field: Storage column (e.g. "remark")
        - import_order: Numeric ordering for bulk import sequence
        - depends_on_sheets: List of sheet_codes this sheet depends on
        - wp_id: Resolved WorkingPaper UUID (None if not resolved)
        - jump_route: Resolved jump route (None if wp_id not resolved)
        - parent_wp_code: Parent workpaper code (e.g. "D2")
        - addr_id: Sheet-level addr_id from catalog
    """
    # Step 1: Get sheets with import_export enabled from catalog
    ie_sheets = list_sheets(cycle=cycle, import_export_only=True)

    if not ie_sheets:
        return []

    # Step 2 & 3: Build manifest entries with resolved wp_ids
    manifest_entries: list[dict[str, Any]] = []

    for sheet in ie_sheets:
        ie_segment = sheet.get("import_export", {})
        if not ie_segment or not ie_segment.get("enabled"):
            continue

        parent_wp_code = sheet.get("parent_wp_code", "")
        sheet_code = sheet.get("sheet_code", "")

        # Resolve wp_id via resolve_instance (唯一 wp_id 出口, R13.1)
        wp_id: str | None = None
        jump_route: str | None = None

        resolved_wp_id: str | None = None
        try:
            result = await resolve_instance(
                db=db,
                project_id=project_id,
                parent_wp_code=parent_wp_code,
                sheet_code=sheet_code,
            )
            if result.found and result.wp_id:
                resolved_wp_id = str(result.wp_id)
                wp_id = await _host_wp_id(db, result.wp_id, resolved_wp_id)
                jump_route = result.jump_route
        except Exception as e:
            # resolve_instance failure should not block the entire manifest
            # Log and continue — entry will have wp_id=None
            logger.warning(
                "manifest resolve_instance failed: project=%s sheet=%s error=%s",
                project_id,
                sheet_code,
                e,
            )

        entry: dict[str, Any] = {
            "sheet_code": sheet_code,
            "api_prefix": ie_segment.get("api_prefix", ""),
            "item_id": ie_segment.get("item_id", ""),
            "storage_field": ie_segment.get("storage_field", "remark"),
            "import_order": ie_segment.get("import_order", 999),
            "depends_on_sheets": ie_segment.get("depends_on_sheets", []),
            "wp_id": wp_id,
            # 页签编码解析到的底稿 id（同组件子底稿时与 wp_id 不同）；旧导出包里记的是它，导入核对时认
            "resolved_wp_id": resolved_wp_id,
            "jump_route": jump_route,
            "parent_wp_code": parent_wp_code,
            "addr_id": sheet.get("addr_id", ""),
        }
        manifest_entries.append(entry)

    # Step 4: Sort by import_order
    manifest_entries.sort(key=lambda e: e["import_order"])

    return manifest_entries
