"""M3 库存股 — 业务逻辑服务

提供功能：
- 导出模板 / 导出数据 / 导入数据（xlsx三级）
- 外币折算批量计算
- 回购注销核对
- TB取数（科目4201）

科目4201库存股（**借方/权益备抵类！**）：期末=期初+借方-贷方
回购在借方增加，注销/再售在贷方减少，与M2/M4/M5/M6方向相反！

Requirements: 5.2, 5.4, 7.7
"""

from __future__ import annotations

from app.core.import_limits import IMPORT_ROW_LIMIT
import io
import json
import logging
from typing import Any

import sqlalchemy as sa
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TbBalance
from app.services.checklist_response_writer import ChecklistResponseWriter
from app.services.m3_detail_rows import (
    PAGE_HEADERS as M3_2_PAGE_HEADERS,
    export_cells as m3_export_cells,
    header_kind as m3_header_kind,
    merge_import as m3_merge_import,
    page_item_id as m3_page_item_id,
    restore_rows as m3_restore_rows,
)
from app.services.dataset_query import get_active_filter
from app.services.four_table.m_cycle_specs import fallback_code_of

logger = logging.getLogger(__name__)

#: 4201 库存股（客户科目表实证）。🔴 2026-10-24 前写 4002 —— 客户科目表里是「资本公积」，
#: tb-seed 取到的是资本公积余额（spec formula-fetch-followup-defect-closure R1.4）。
_M3_ACCOUNT_CODE = fallback_code_of("M3")
_ROW_LIMIT = IMPORT_ROW_LIMIT  # 不截断（app.core.import_limits）


# ═══════════════════════════════════════════════════════════════════════════════
# 导入导出配置
# ═══════════════════════════════════════════════════════════════════════════════

_SHEET_CONFIGS: dict[str, dict[str, Any]] = {
    "M3-2": {
        "title": "M3-2 明细表（回购批次）",
        # 列与页面一致（useM3Detail 的录入字段）。公式列页面现算，不导入导出。
        "headers": list(M3_2_PAGE_HEADERS),
        "fields": [
            "category", "priorOpening", "currentIncrease", "decreaseTransfer", "decreaseCancel",
            "priorAdjAje", "priorAdjRje",
            "currentAjeIncrease", "currentAjeDecrease",
            "currentRjeIncrease", "currentRjeDecrease",
            "resolutionRef", "accountingCorrect", "remark",
        ],
    },
    "M3-4": {
        "title": "M3-4 外币投资汇率测算表",
        "headers": [
            "回购批次", "原币回购额", "币种", "回购日汇率",
            "折算本位币", "账面本位币", "折算差异", "备注",
        ],
        "fields": [
            "batchName", "foreignAmount", "currency", "exchangeRate",
            "convertedAmount", "bookedAmount", "fxDiff", "remark",
        ],
    },
    "M3-5": {
        "title": "M3-5 库存股检查表（回购/注销核对）",
        "headers": [
            "批次", "回购决议", "回购股数", "回购单价", "回购总额",
            "回购核对结果", "注销股数", "注销金额",
            "冲减实收资本(M2)", "冲减资本公积(M4)", "冲减差额", "差额处理", "备注",
        ],
        "fields": [
            "batchName", "resolution", "repurchaseShares", "repurchasePrice",
            "repurchaseTotal", "repurchaseCheckResult",
            "cancelShares", "cancelAmount", "deductCapital", "deductReserve",
            "cancelDiff", "diffTreatment", "remark",
        ],
    },
}

_HEADER_FONT = Font(bold=True, size=11)
_HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
_HEADER_FONT_WHITE = Font(bold=True, size=11, color="FFFFFF")
_HEADER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)


# ═══════════════════════════════════════════════════════════════════════════════
# 导出模板
# ═══════════════════════════════════════════════════════════════════════════════


async def export_template(
    wp_id: str,
    db: AsyncSession,
    *,
    sheet: str | None = None,
) -> io.BytesIO:
    """导出空白xlsx模板

    Args:
        wp_id: 底稿ID
        db: 数据库会话
        sheet: 可选，指定导出单个sheet（M3-2/M3-4/M3-5）

    Requirements: 7.7
    """
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]

    sheets_to_export = [sheet] if sheet and sheet in _SHEET_CONFIGS else list(_SHEET_CONFIGS.keys())

    for sheet_key in sheets_to_export:
        cfg = _SHEET_CONFIGS[sheet_key]
        ws = wb.create_sheet(title=cfg["title"])

        # 写入表头
        for col_idx, header in enumerate(cfg["headers"], start=1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = _HEADER_FONT_WHITE
            cell.fill = _HEADER_FILL
            cell.alignment = _HEADER_ALIGN

        # 设置列宽
        for col_idx in range(1, len(cfg["headers"]) + 1):
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = 15

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


# ═══════════════════════════════════════════════════════════════════════════════
# 导出数据
# ═══════════════════════════════════════════════════════════════════════════════


async def export_data(
    wp_id: str,
    db: AsyncSession,
    *,
    sheet: str | None = None,
) -> io.BytesIO:
    """导出含当前数据的xlsx

    Args:
        wp_id: 底稿ID
        db: 数据库会话
        sheet: 可选，指定导出单个sheet

    Requirements: 7.7
    """
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]

    sheets_to_export = [sheet] if sheet and sheet in _SHEET_CONFIGS else list(_SHEET_CONFIGS.keys())

    for sheet_key in sheets_to_export:
        cfg = _SHEET_CONFIGS[sheet_key]
        ws = wb.create_sheet(title=cfg["title"])

        # 写入表头
        for col_idx, header in enumerate(cfg["headers"], start=1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = _HEADER_FONT_WHITE
            cell.fill = _HEADER_FILL
            cell.alignment = _HEADER_ALIGN

        if sheet_key == "M3-2":
            try:
                result = await db.execute(
                    sa.text(
                        "SELECT item_id, remark "
                        "FROM checklist_responses WHERE wp_id = :wp_id "
                        "AND item_id LIKE 'M3-M3-2-row-%' "
                        "LIMIT :lim"
                    ),
                    {"wp_id": wp_id, "lim": _ROW_LIMIT},
                )
                rows, _present = m3_restore_rows((row.item_id, row.remark) for row in result.fetchall())
                for offset, (_position, row_data) in enumerate(rows):
                    for col_idx, val in enumerate(m3_export_cells(row_data), start=1):
                        ws.cell(row=2 + offset, column=col_idx, value=val)
            except Exception as e:  # noqa: BLE001
                logger.warning("M3 export_data: 查询失败 wp_id=%s sheet=%s: %s", wp_id, sheet_key, e)
            for col_idx in range(1, len(cfg["headers"]) + 1):
                ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = 15
            continue

        # 从 checklist_responses 取数据
        prefix = f"M3-{sheet_key.split('-')[1]}-" if "-" in sheet_key else f"{sheet_key}-"
        try:
            result = await db.execute(
                sa.text(
                    "SELECT item_id, conclusion, remark "
                    "FROM checklist_responses WHERE wp_id = :wp_id "
                    "AND item_id LIKE :prefix "
                    "ORDER BY item_id "
                    "LIMIT :lim"
                ),
                {"wp_id": wp_id, "prefix": f"{prefix}%", "lim": _ROW_LIMIT},
            )
            row_idx = 2
            for db_row in result.fetchall():
                raw = db_row.conclusion or ""
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw) if raw.startswith("{") else {}
                except (json.JSONDecodeError, TypeError):
                    parsed = {}
                if not isinstance(parsed, dict):
                    continue
                for col_idx, field in enumerate(cfg["fields"], start=1):
                    val = parsed.get(field, "")
                    ws.cell(row=row_idx, column=col_idx, value=val)
                row_idx += 1
        except Exception as e:  # noqa: BLE001
            logger.warning("M3 export_data: 查询失败 wp_id=%s sheet=%s: %s", wp_id, sheet_key, e)

        # 设置列宽
        for col_idx in range(1, len(cfg["headers"]) + 1):
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = 15

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


# ═══════════════════════════════════════════════════════════════════════════════
# 导入数据
# ═══════════════════════════════════════════════════════════════════════════════


async def import_data(
    wp_id: str,
    content: bytes,
    db: AsyncSession,
    *,
    sheet: str | None = None,
) -> dict[str, Any]:
    """导入xlsx解析写入checklist_responses

    Args:
        wp_id: 底稿ID
        content: xlsx文件内容
        db: 数据库会话
        sheet: 可选，指定导入目标sheet

    Returns:
        { imported_count: int, warnings: list[str] }

    Requirements: 7.7
    """
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        raise ValueError(f"无法解析xlsx文件: {e}") from e

    imported_count = 0
    warnings: list[str] = []
    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)

    sheets_to_import = [sheet] if sheet and sheet in _SHEET_CONFIGS else list(_SHEET_CONFIGS.keys())

    for sheet_key in sheets_to_import:
        cfg = _SHEET_CONFIGS[sheet_key]
        # 尝试匹配工作簿中的sheet
        ws = None
        for ws_name in wb.sheetnames:
            if sheet_key in ws_name or cfg["title"] in ws_name:
                ws = wb[ws_name]
                break

        if ws is None:
            if sheet:  # 指定了单sheet但找不到
                warnings.append(f"未找到sheet: {sheet_key}")
            continue

        if sheet_key == "M3-2":
            imported_count += await _import_m3_detail(ws, writer, wp_id, db, warnings)
            continue

        # 解析数据行（跳过表头）
        fields = cfg["fields"]
        prefix = f"M3-{sheet_key.split('-')[1]}-" if "-" in sheet_key else f"{sheet_key}-"

        for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=1):
            if row_idx > _ROW_LIMIT:
                warnings.append(f"{sheet_key}: 超过{_ROW_LIMIT}行限制，截断")
                break

            # 跳过全空行
            if not any(cell is not None and str(cell).strip() for cell in row):
                continue

            row_data: dict[str, Any] = {}
            for col_idx, field in enumerate(fields):
                if col_idx < len(row):
                    val = row[col_idx]
                    row_data[field] = val if val is not None else ""
                else:
                    row_data[field] = ""

            item_id = f"{prefix}row-{row_idx}"
            conclusion_json = json.dumps(row_data, ensure_ascii=False)
            await writer.upsert(item_id, conclusion=conclusion_json)
            imported_count += 1

    wb.close()
    return {"imported_count": imported_count, "warnings": warnings}


async def _import_m3_detail(ws: Any, writer: Any, wp_id: str, db: AsyncSession, warnings: list[str]) -> int:
    """M3-2 按页面形态整表替换。旧的回购批次列对不上，不写入。"""
    all_rows = list(ws.iter_rows(values_only=True))
    header_row = all_rows[0] if all_rows else ()
    actual = [str(value or "").strip() for value in header_row]
    if m3_header_kind(actual) is None:
        warnings.append(
            f"Sheet M3-2 列头不匹配: 期望 {list(M3_2_PAGE_HEADERS[:3])}..., 实际 {actual[:3]}..."
            "。旧的回购批次模板不能导入这张表。"
        )
        return 0
    lines: list[tuple[int, tuple[Any, ...]]] = []
    for row_idx, row in enumerate(all_rows[1:], start=2):
        if row_idx > _ROW_LIMIT:
            warnings.append(f"M3-2: 超过{_ROW_LIMIT}行限制，截断")
            break
        if not any(value is not None and str(value).strip() for value in row):
            continue
        if not str(row[0] or "").strip():
            warnings.append(f"第{row_idx}行库存股类别为空，已跳过")
            continue
        lines.append((row_idx, row))
    if not lines:
        warnings.append("M3-2 文件里没有可导入的明细行，已有明细未改动")
        return 0
    existing_rows = (await db.execute(
        sa.text(
            "SELECT item_id, remark FROM checklist_responses "
            "WHERE wp_id = :wp_id AND item_id LIKE 'M3-M3-2-row-%'"
        ),
        {"wp_id": wp_id},
    )).fetchall()
    existing, present = m3_restore_rows(
        ((row.item_id, row.remark) for row in existing_rows),
        warnings,
    )
    placed = m3_merge_import(lines, existing, warnings)
    written: set[str] = set()
    for position, row_data in placed:
        item_id = m3_page_item_id(position)
        await writer.upsert(item_id, remark=json.dumps(row_data, ensure_ascii=False), conclusion=None)
        written.add(item_id)
    for item_id in present:
        if item_id not in written:
            await writer.upsert(item_id, remark=None, conclusion=None)
    return len(placed)


# ═══════════════════════════════════════════════════════════════════════════════
# TB 取数（科目4201库存股）
# ═══════════════════════════════════════════════════════════════════════════════


async def get_tb_seed(wp_id: str, db: AsyncSession) -> dict[str, Any]:
    """获取TB科目4201库存股的种子数据

    查 tb_balance 科目4201（库存股），返回借方/贷方发生额和当前净额。
    库存股为权益备抵借方科目：current_amount = debit - credit（借方净额）

    Requirements: 7.7
    """
    # 先获取底稿对应的 project_id 和 year
    try:
        wp_row = (
            await db.execute(
                sa.text(
                    "SELECT w.project_id, p.audit_year "
                    "FROM working_paper w "
                    "JOIN projects p ON w.project_id = p.id "
                    "WHERE w.id = :wp_id"
                ),
                {"wp_id": wp_id},
            )
        ).fetchone()
    except Exception as e:  # noqa: BLE001
        logger.warning("M3 tb_seed: 查询 working_paper 失败 wp_id=%s: %s", wp_id, e)
        return _empty_tb_result()

    if not wp_row:
        return _empty_tb_result()

    project_id = str(wp_row.project_id)
    year = str(wp_row.audit_year) if wp_row.audit_year else ""

    # 查 tb_balance 科目 4201
    try:
        active_filter = await get_active_filter(
            db, TbBalance.__table__, project_id, year
        )
        result = await db.execute(
            sa.select(
                TbBalance.account_code,
                TbBalance.debit_amount,
                TbBalance.credit_amount,
            ).where(
                active_filter,
                sa.or_(
                    TbBalance.account_code == _M3_ACCOUNT_CODE,
                    TbBalance.account_code.startswith(_M3_ACCOUNT_CODE),
                ),
            )
        )
        total_debit = 0.0
        total_credit = 0.0
        matched = False
        for row in result.fetchall():
            total_debit += float(row.debit_amount or 0)
            total_credit += float(row.credit_amount or 0)
            matched = True

        if matched:
            return {
                "account_code": _M3_ACCOUNT_CODE,
                "debit_amount": round(total_debit, 2),
                "credit_amount": round(total_credit, 2),
                "current_amount": round(total_debit - total_credit, 2),
                "direction": "debit",
            }
    except Exception as e:  # noqa: BLE001
        logger.warning("M3 tb_seed: TB查询失败 project=%s year=%s: %s", project_id, year, e)

    return _empty_tb_result()


def _empty_tb_result() -> dict[str, Any]:
    """返回空的TB结果（科目4201未找到）。"""
    return {
        "account_code": _M3_ACCOUNT_CODE,
        "debit_amount": 0.0,
        "credit_amount": 0.0,
        "current_amount": 0.0,
        "direction": "debit",
    }
