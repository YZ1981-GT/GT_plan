"""L8 财务费用 — 导入导出三级端点 + 利息测算汇总 + 截止提取

端点：
- GET  /api/l8-financial-expenses/{wp_id}/export-template   多sheet空白模板xlsx
- GET  /api/l8-financial-expenses/{wp_id}/export-data        当前数据xlsx
- POST /api/l8-financial-expenses/{wp_id}/import-data        解析xlsx写入（multipart）
- GET  /api/l8-financial-expenses/{wp_id}/interest-summary   利息测算汇总(L1/L3/L4/L5)
- GET  /api/l8-financial-expenses/{wp_id}/cutoff-extract     截止自动提取(序时账±N天)

科目编码: 6603财务费用（**损益类/借方**）— 本期发生额=借方发生-贷方发生
RFC5987 Content-Disposition header with Chinese filename encoding

Requirements: 4.5, 6.1, 8.8
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

import sqlalchemy as sa

from app.core.database import get_db
from app.deps import authorize_wp_read, get_current_user
from app.models.core import User
from app.services.l8_financial_expenses_service import (
    aggregate_interest_from_l_cycle,
    export_data,
    export_template,
    extract_cutoff_entries,
    import_data,
)
from app.services.project_audit_year import resolve_project_audit_year_for_request
from app.services.voucher_sampling_cutoff_params import PENDING_DOCUMENT_DATE, CutoffParams

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/l8-financial-expenses",
    tags=["L8 财务费用"],
)


# ═══════════════════════════════════════════════════════════════════════════════
# 辅助：从 wp_id 获取 project_id 和 year
# ═══════════════════════════════════════════════════════════════════════════════


async def _get_wp_context(wp_id: str, db: AsyncSession) -> dict[str, Any]:
    """从 wp_id 取关联的 project_id 和 audit_year."""
    result = await db.execute(
        sa.text("""
            SELECT wp.project_id, p.audit_year,
                   COALESCE(p.audit_period_end, MAKE_DATE(p.audit_year, 12, 31)) AS report_date
            FROM working_paper wp
            JOIN projects p ON p.id = wp.project_id
            WHERE wp.id = :wp_id
        """),
        {"wp_id": wp_id},
    )
    row = result.fetchone()
    if not row:
        raise HTTPException(404, f"底稿不存在: {wp_id}")
    year = await resolve_project_audit_year_for_request(db, row.project_id)
    if year is None:
        raise HTTPException(422, "未设置审计年度，请先在项目基本信息中填写")
    return {
        "project_id": row.project_id,
        "year": year,
        "report_date": row.report_date or date(year, 12, 31),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 导出模板
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{wp_id}/export-template")
async def l8_export_template(
    wp_id: str,
    sheet: str | None = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """导出空白xlsx模板（多sheet，按动态行表格分sheet）

    Query params:
        sheet: 可选，指定导出单个sheet（L8-1/L8-2/L8-3/L8-4/L8-5）

    Requirements: 8.8
    """
    buffer = await export_template(wp_id, db, sheet=sheet)
    filename = f"L8财务费用_{sheet or '全部'}_模板.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 导出数据
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{wp_id}/export-data")
async def l8_export_data(
    wp_id: str,
    sheet: str | None = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """导出含当前数据的xlsx（多sheet）

    Query params:
        sheet: 可选，指定导出单个sheet

    Requirements: 8.8
    """
    buffer = await export_data(wp_id, db, sheet=sheet)
    filename = f"L8财务费用_{sheet or '全部'}_数据.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


# ═══════════════════════════════════════════════════════════════════════════════
# 导入数据
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/{wp_id}/import-data")
async def l8_import_data(
    wp_id: str,
    sheet: str | None = None,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """导入xlsx解析写入checklist_responses（支持多sheet）

    Query params:
        sheet: 可选，指定导入目标sheet

    Returns:
        { imported_count: int, warnings: list[str] }

    Requirements: 8.8
    """
    content = await file.read()
    try:
        try:
            result = await import_data(wp_id, content, db, sheet=sheet)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# 利息测算汇总（L1/L3/L4/L5联动）
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{wp_id}/interest-summary")
async def l8_interest_summary(
    wp_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """利息测算汇总 — 从L1/L3/L4/L5底稿取利息值

    汇总L筹资循环各底稿利息测算结果：
    - L1 短期借款利息
    - L3 长期借款利息
    - L4 应付债券利息费用
    - L5 未确认融资费用摊销

    Requirements: 4.5
    """
    ctx = await _get_wp_context(wp_id, db)
    project_id = ctx["project_id"]

    summary = await aggregate_interest_from_l_cycle(db, project_id)
    return summary


# ═══════════════════════════════════════════════════════════════════════════════
# 截止自动提取
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{wp_id}/cutoff-extract")
async def l8_cutoff_extract(
    wp_id: str,
    days: int | None = Query(default=None, ge=1, le=60, description="旧参数：报告日前后同一天数"),
    days_before: int | None = Query(default=None, ge=1, le=60, description="截止日前天数（默认 5）"),
    days_after: int | None = Query(default=None, ge=1, le=60, description="截止日后天数（默认 5）"),
    window_side: Literal["pre", "post", "both"] = Query(default="both", description="窗口取侧"),
    exclude_closing: bool = Query(default=True, description="排除结转损益凭证"),
    report_date: date | None = Query(default=None, description="截止日（缺省项目审计期末）"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """截止自动提取 — 当前账套截止日窗口内的财务费用分录（R4.9）

    要底稿只读权（读的是项目序时账；原先只校验登录）。窗口参数与一键抽凭同一套
    （days_before / days_after / window_side / exclude_closing，兼容旧 days = 前后同天数）；
    跨期判定与截止面板同一判定：序时账没有单据日期，分录一律「待补单据日期」、不判跨期。

    Returns:
        { entries, total_count, cross_period_count, pending_document_count, report_date, days_window,
          days_before, days_after, window_side }

    Requirements: 6.1
    """
    try:
        wp_uuid = UUID(wp_id)
    except ValueError as exc:
        raise HTTPException(404, f"底稿不存在: {wp_id}") from exc
    await authorize_wp_read(db, current_user, wp_uuid)
    ctx = await _get_wp_context(wp_id, db)
    project_id = ctx["project_id"]
    cut = report_date or ctx["report_date"]
    # report_date 可能是 date 或 datetime
    if isinstance(cut, datetime):
        cut = cut.date()
    elif not isinstance(cut, date):
        cut = date(ctx["year"], 12, 31)

    params = CutoffParams(
        cutoff_date=cut,
        days_before=days_before or days or 5,
        days_after=days_after or days or 5,
        exclude_closing=exclude_closing,
    )
    entries = await extract_cutoff_entries(
        db, project_id, cut, year=ctx["year"], params=params, window_side=window_side,
    )

    return {
        "entries": entries,
        "total_count": len(entries),
        "cross_period_count": sum(1 for e in entries if e.get("is_cross_period")),
        "pending_document_count": sum(1 for e in entries if e.get("cutoff_status") == PENDING_DOCUMENT_DATE),
        "report_date": cut.isoformat(),
        "days_window": params.days_before if params.days_before == params.days_after else None,
        "days_before": params.days_before,
        "days_after": params.days_after,
        "window_side": window_side,
    }
