"""H7 生产性生物资产 — 服务层.

Spec: .kiro/specs/h7-biological-assets/ Task 5.3
Requirements: 11.1-11.4, 13.1-13.3

业务逻辑：
- 导出模板/数据
- 导入数据
- 折旧验证（直线法）
- 互转验证（三方向差额为0）
"""
from __future__ import annotations

import io
import logging
from typing import Any
from urllib.parse import quote

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import UploadFile

from app.services.checklist_response_writer import ChecklistResponseWriter

logger = logging.getLogger(__name__)

# ─── Constants ────────────────────────────────────────────────────────────────

ACCOUNT_CODE_1621 = "1621"

# 原有的「行业适用性判断」已删除（spec trim-followup-residual-findings-closure R1.3）：它把质控分类码
# 当行业比对农林牧渔、永不命中，端点也没有调用方；本底稿是否适用看试算表（渲染策略返回 accounts_found）。


# ─── Export Template ──────────────────────────────────────────────────────────

async def export_h7_template(
    wp_id: str,
    sheet: str | None,
    db: AsyncSession,
) -> tuple[io.BytesIO, str]:
    """导出H7空模板.

    TODO: 从 render_schema YAML 生成 xlsx 模板
    """
    buf = io.BytesIO()
    import openpyxl

    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = sheet or "H7-模板"
        ws.append(["编号", "项目", "金额"])
        wb.save(buf)
    finally:
        wb.close()
    buf.seek(0)
    filename = quote(f"H7生产性生物资产_模板_{sheet or 'all'}.xlsx")
    return buf, filename


# ─── Export Data ──────────────────────────────────────────────────────────────

async def export_h7_data(
    wp_id: str,
    sheet: str | None,
    db: AsyncSession,
) -> tuple[io.BytesIO, str]:
    """导出H7已填数据.

    TODO: 从 checklist_responses 提取数据写入 xlsx
    """
    buf = io.BytesIO()
    import openpyxl

    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = sheet or "H7-数据"
        ws.append(["编号", "项目", "金额", "备注"])

        # 读取 checklist_responses 中 H7 前缀的数据
        result = await db.execute(
            sa.text("""
                SELECT item_id, conclusion, remark
                FROM checklist_responses
                WHERE wp_id = :wp_id AND item_id LIKE 'H7-%'
                ORDER BY item_id
            """),
            {"wp_id": wp_id},
        )
        for row in result.fetchall():
            ws.append([row.item_id, "", row.conclusion or "", row.remark or ""])

        wb.save(buf)
    finally:
        wb.close()
    buf.seek(0)
    filename = quote(f"H7生产性生物资产_数据_{sheet or 'all'}.xlsx")
    return buf, filename


# ─── Import Data ──────────────────────────────────────────────────────────────

async def import_h7_data(
    wp_id: str,
    file: UploadFile,
    sheet: str | None,
    db: AsyncSession,
) -> dict[str, Any]:
    """导入H7数据.

    读取上传的 xlsx，解析并写入 checklist_responses。
    """
    content = await file.read()
    imported_count = 0

    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
    try:
        ws = wb.active
        scope = await ChecklistResponseWriter.for_workpaper(db, wp_id)
        for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if not row or not row[0]:
                continue
            item_id = str(row[0])
            if not item_id.startswith("H7-"):
                continue
            conclusion = str(row[2]) if len(row) > 2 and row[2] is not None else None
            remark = str(row[3]) if len(row) > 3 and row[3] is not None else None

            await scope.upsert(item_id, conclusion=conclusion, remark=remark)
            imported_count += 1
    finally:
        wb.close()

    return {"imported_count": imported_count, "sheet": sheet}


# ─── Depreciation Validation ─────────────────────────────────────────────────

def validate_straight_line_depreciation(
    cost: float,
    salvage_rate: float,
    useful_life: float,
    monthly_dep: float,
) -> dict[str, Any]:
    """验证直线法折旧计算正确性.

    Returns:
        {"is_valid": bool, "expected_monthly": float, "diff": float}
    """
    if useful_life <= 0:
        return {"is_valid": False, "expected_monthly": 0, "diff": abs(monthly_dep)}
    annual = cost * (1 - salvage_rate) / useful_life
    expected_monthly = annual / 12
    diff = abs(monthly_dep - expected_monthly)
    return {
        "is_valid": diff < 0.01,
        "expected_monthly": expected_monthly,
        "diff": diff,
    }


# ─── Transfer Validation ─────────────────────────────────────────────────────

def validate_transfer_balance(transfer_out: float, transfer_in: float) -> dict[str, Any]:
    """验证互转差额为0.

    Returns:
        {"is_valid": bool, "diff": float}
    """
    diff = transfer_out - transfer_in
    return {"is_valid": abs(diff) < 0.01, "diff": diff}
