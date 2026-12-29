"""合并报表正式视图取数（spec consol-five-feature-closure R1 / R2）。

从 ``consol_report_run_service`` 拆出（宿主行数门），宿主末尾 re-export，调用方仍从宿主导入：

- 过期运行仍返回行（只读查看），另给过期状态；导出、签字、就绪度等仍走严格口径（不传 ``allow_stale``）。
- ``node_key`` 取中间层节点运行；该节点从没有正式运行给「该节点还没有正式结果」。

宿主依赖一律在函数内导入：宿主导入本模块时自身尚未加载完，模块级 ``from 宿主 import`` 会循环失败。
"""

from __future__ import annotations

import copy
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

NODE_RUN_MISSING_MESSAGE = "该节点还没有正式结果，请点「更新合并结果」生成"


def _stale_reason(operation: Any, run: Any) -> str:
    """过期原因的中文说明：运行或 operation 记下的原因，取不到用通用提示。"""
    from app.services.consol_report_run_service import STALE_RUN_MESSAGE

    if run.error and isinstance(run.error, str):
        return run.error
    if operation.status == "stale":
        for item in reversed(list(operation.errors or [])):
            if isinstance(item, dict) and item.get("message"):
                return f"运行期间输入已变化：{item['message']}"
    return STALE_RUN_MESSAGE


async def published_report_payload(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    report_type: str,
    *,
    operation_id: UUID | None = None,
    report_run_id: UUID | None = None,
    node_key: str | None = None,
) -> tuple[Any, list[dict[str, Any]], dict[str, Any]]:
    """正式视图取数：过期运行仍返回行（只读查看），第三个返回值是过期状态。

    ``{"stale": bool, "stale_reason": str | None, "stale_at": str | None, "download_allowed": bool}``；
    过期 ⇒ ``download_allowed=False``，导出预约另行按严格口径拒绝。
    """
    from app.services.consol_report_run_service import (
        STALE_RUN_MESSAGE,
        ReportRunError,
        latest_run_is_stale,
        report_row_digest,
        resolve_published_operation_run,
    )

    resolved = await resolve_published_operation_run(
        db,
        project_id,
        year,
        operation_id=operation_id,
        report_run_id=report_run_id,
        node_key=node_key,
        allow_stale=True,
    )
    if resolved is None:
        if node_key is not None and not await latest_run_is_stale(db, project_id, year, node_key=node_key):
            message = NODE_RUN_MISSING_MESSAGE
        else:
            message = (
                STALE_RUN_MESSAGE if await latest_run_is_stale(db, project_id, year, node_key=node_key)
                else "当前项目年度没有已发布的合并报表，请先完成“更新合并结果”"
            )
        raise ReportRunError("PUBLISHED_REPORT_NOT_FOUND", message, status_code=409)
    operation, run = resolved
    stale = run.status == "stale" or operation.status == "stale"
    state = {
        "stale": stale,
        "stale_reason": _stale_reason(operation, run) if stale else None,
        "stale_at": (run.updated_at.isoformat() if stale and run.updated_at else None),
        "download_allowed": not stale,
    }
    rows = copy.deepcopy((run.rows_json or {}).get(report_type) or [])
    if not rows:
        raise ReportRunError(
            "REPORT_TYPE_NOT_IN_RUN",
            f"正式运行中没有报表类型 {report_type}",
            status_code=404,
        )
    if report_row_digest(copy.deepcopy(run.rows_json or {})) != run.row_digest:
        raise ReportRunError("REPORT_RUN_DIGEST_MISMATCH", "正式报表运行行摘要校验失败")
    return run, rows, state
