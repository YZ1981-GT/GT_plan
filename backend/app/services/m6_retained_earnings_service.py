"""M6 未分配利润 — 服务层（导入导出 + 分配结转 + 联动核对）

科目：4104利润分配-未分配利润（贷方/权益类）
核心公式链：期末未分配利润=期初+本年净利润-提取盈余公积-分配股利

Requirements: 6.6, 3.2, 4.5
"""

from __future__ import annotations

import io
import json
import logging
from typing import Any

from openpyxl import Workbook, load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

import sqlalchemy as sa

from app.services.checklist_response_writer import ChecklistResponseWriter
from app.services.m6_detail_rows import (
    PAGE_HEADERS,
    export_cells,
    merge_import,
    page_item_id,
    restore_rows,
)
from app.services.project_audit_year import resolve_project_audit_year_for_request

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# 常量：sheet配置
# ═══════════════════════════════════════════════════════════════════════════════

_SHEET_CONFIGS: dict[str, dict[str, Any]] = {
    "M6-2": {
        "title": "M6-2 明细表",
        # 列与页面一致（useM6Detail 的行字段）：项目是一行，未审/AJE/RJE 是这一行的三列。
        # 旧的 19 列宽表（期初未分配利润、本年净利润…各占一列）与页面行模型对不上，已废弃。
        "headers": list(PAGE_HEADERS),
    },
    "M6-1": {
        "title": "M6-1 审定表",
        "headers": [
            "项目", "期初余额", "贷方发生额", "借方发生额",
            "期末余额", "未审数", "AJE调整", "RJE调整",
            "审定数", "差异", "备注",
        ],
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════════════════════


def _parse_num(v: Any) -> float:
    """安全解析数值，无效值返回0.0"""
    if v is None:
        return 0.0
    try:
        return float(v)
    except (ValueError, TypeError):
        return 0.0


async def _get_wp_context(wp_id: str, db: AsyncSession) -> dict[str, Any]:
    """从 wp_id 取关联的 project_id 和 audit_year."""
    result = await db.execute(
        sa.text("""
            SELECT wp.project_id, p.audit_year
            FROM working_paper wp
            JOIN projects p ON p.id = wp.project_id
            WHERE wp.id = :wp_id
        """),
        {"wp_id": wp_id},
    )
    row = result.fetchone()
    if not row:
        raise ValueError(f"底稿不存在: {wp_id}")
    year = await resolve_project_audit_year_for_request(db, row.project_id)
    if year is None:
        raise ValueError("未设置审计年度，请先在项目基本信息中填写")
    return {
        "project_id": row.project_id,
        "year": year,
    }


def _create_sheet_with_headers(wb: Workbook, config: dict[str, Any]) -> None:
    """创建sheet并写入表头"""
    ws = wb.create_sheet(title=config["title"])
    ws.append(config["headers"])


async def _load_responses(wp_id: str, db: AsyncSession) -> dict[str, dict[str, Any]]:
    """加载M6底稿的checklist_responses数据"""
    result = await db.execute(
        sa.text("""
            SELECT item_id, remark AS value
            FROM checklist_responses
            WHERE wp_id = :wp_id
              AND item_id LIKE 'M6-%'
        """),
        {"wp_id": wp_id},
    )
    rows = result.fetchall()
    return {r.item_id: {"value": r.value} for r in rows}


# ═══════════════════════════════════════════════════════════════════════════════
# 导出模板
# ═══════════════════════════════════════════════════════════════════════════════


async def export_template(
    wp_id: str,
    db: AsyncSession,
    *,
    sheet: str | None = None,
) -> io.BytesIO:
    """导出空白xlsx模板（M6-2明细表 + M6-1审定表）

    Requirements: 6.6
    """
    wb = Workbook()
    # 移除默认sheet
    if wb.active:
        wb.remove(wb.active)

    configs_to_export = _SHEET_CONFIGS
    if sheet and sheet in _SHEET_CONFIGS:
        configs_to_export = {sheet: _SHEET_CONFIGS[sheet]}

    for _key, config in configs_to_export.items():
        _create_sheet_with_headers(wb, config)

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
    """导出含当前数据的xlsx（M6-2明细表 + M6-1审定表）

    Requirements: 6.6
    """
    responses = await _load_responses(wp_id, db)

    wb = Workbook()
    if wb.active:
        wb.remove(wb.active)

    configs_to_export = _SHEET_CONFIGS
    if sheet and sheet in _SHEET_CONFIGS:
        configs_to_export = {sheet: _SHEET_CONFIGS[sheet]}

    for key, config in configs_to_export.items():
        ws = wb.create_sheet(title=config["title"])
        ws.append(config["headers"])

        if key == "M6-2":
            # 页面形态（M6-2-row-{n}-data）与旧导入形态（M6-2-row{n}-{表头}）统一还原后按页面列导出
            rows, _present = restore_rows(
                (item_id, resp.get("value")) for item_id, resp in responses.items()
            )
            for row in rows:
                ws.append(export_cells(row))
            continue

        # M6-1 审定表仍按旧的逐格条目形态（M6-1-row{n}-{表头}）
        prefix = f"M6-{key.split('-')[1]}-" if "-" in key else "M6-"
        row_data: dict[int, list[Any]] = {}
        for item_id, resp in responses.items():
            if item_id.startswith(prefix):
                # 解析 item_id 格式: M6-{sheet}-row{n}-{field}
                parts = item_id.split("-")
                if len(parts) >= 4:
                    try:
                        row_idx = int(parts[2].replace("row", ""))
                        if row_idx not in row_data:
                            row_data[row_idx] = [""] * len(config["headers"])
                        # 尝试匹配字段到列
                        field = "-".join(parts[3:])
                        for col_idx, header in enumerate(config["headers"]):
                            if field == header:
                                row_data[row_idx][col_idx] = resp.get("value", "")
                                break
                    except (ValueError, IndexError):
                        pass

        # 按行号排序写入
        for _row_idx in sorted(row_data.keys()):
            ws.append(row_data[_row_idx])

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
    """导入xlsx解析写入checklist_responses（仅M6-2明细表动态行）

    Requirements: 6.6
    """
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True)
    except Exception as e:
        raise ValueError(f"无法解析xlsx文件: {e}")

    target_sheet = sheet or "M6-2"
    config = _SHEET_CONFIGS.get(target_sheet)
    if not config:
        raise ValueError(f"不支持导入的sheet: {target_sheet}")

    # 查找目标sheet
    target_ws = None
    for ws_name in wb.sheetnames:
        if target_sheet in ws_name or config["title"] in ws_name:
            target_ws = wb[ws_name]
            break

    if target_ws is None:
        raise ValueError(f"xlsx中未找到sheet: {target_sheet} 或 {config['title']}")

    # 解析表头行
    headers = [cell.value for cell in target_ws[1]]
    if not headers or not any(headers):
        raise ValueError("xlsx第一行（表头）为空")

    imported_count = 0
    warnings: list[str] = []
    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)

    if target_sheet == "M6-2":
        # 页面形态：一行一个 JSON 条目（M6-2-row-{n}-data），与 useM6Detail 同一契约。
        # 旧的逐格形态（M6-2-row{n}-{表头}）只读兼容，导入时整体改写成页面形态并清空。
        lines: list[tuple[int, tuple[Any, ...]]] = []
        for line, row in enumerate(target_ws.iter_rows(min_row=2, values_only=True), start=2):
            if not any(value is not None and str(value).strip() for value in row):
                continue
            if not (row and str(row[0] or "").strip()):
                warnings.append(f"第{line}行: 项目为空，已跳过")
                continue
            lines.append((line, row))
        if not lines:
            warnings.append("文件里没有可导入的明细行，已有明细未改动")
            return {"imported_count": 0, "warnings": warnings}
        existing, present = restore_rows(
            ((item_id, value.get("value")) for item_id, value in (await _load_responses(wp_id, db)).items()),
            warnings,
        )
        rows = merge_import(lines, existing)
        written: set[str] = set()
        for position, row_data in enumerate(rows, start=1):
            item_id = page_item_id(position)
            await writer.upsert(item_id, remark=json.dumps(row_data, ensure_ascii=False))
            written.add(item_id)
            imported_count += 1
        for item_id in present:
            if item_id not in written:
                await writer.upsert(item_id, remark=None)
        return {"imported_count": imported_count, "warnings": warnings}

    # M6-1 审定表保持逐格形态
    for row_idx, row in enumerate(target_ws.iter_rows(min_row=2, values_only=True), start=1):
        if not any(v is not None and str(v).strip() for v in row):
            continue  # 跳过空行

        for col_idx, value in enumerate(row):
            if col_idx >= len(headers) or value is None:
                continue
            header = headers[col_idx]
            if not header:
                continue

            item_id = f"M6-{target_sheet.split('-')[1]}-row{row_idx}-{header}"
            await writer.upsert(item_id, remark=str(value))
            imported_count += 1

    return {"imported_count": imported_count, "warnings": warnings}


# ═══════════════════════════════════════════════════════════════════════════════
# 利润分配结转汇总
# ═══════════════════════════════════════════════════════════════════════════════


async def get_distribution_summary(
    wp_id: str,
    db: AsyncSession,
    project_id: str,
) -> dict[str, Any]:
    """获取利润分配结转汇总（用于M5/M1联动核对）

    核心公式链：期末=期初+本年净利润-提取盈余公积-分配股利

    Requirements: 6.6, 3.2, 4.5
    """
    responses = await _load_responses(wp_id, db)

    # 从checklist_responses提取分配结转数据
    def _get_val(field: str) -> float:
        """从responses中查找包含field关键字的值"""
        for item_id, resp in responses.items():
            if field in item_id:
                return _parse_num(resp.get("value"))
        return 0.0

    begin = _get_val("opening_retained_earnings")
    net_profit = _get_val("net_income")
    prior_adjustment = _get_val("prior_adjustment")
    statutory_surplus = _get_val("statutory_surplus_reserve")
    discretionary_surplus = _get_val("discretionary_surplus_reserve")
    surplus_accrual = statutory_surplus + discretionary_surplus
    dividend = _get_val("dividend_distribution")

    # 如果checklist_responses没有数据，尝试从TB取
    if begin == 0.0 and net_profit == 0.0:
        tb_result = await db.execute(
            sa.text("""
                SELECT
                    COALESCE(tb.unadjusted_amount, 0) as unadj,
                    COALESCE(tb.aje_adjustment, 0) as aje,
                    COALESCE(tb.rje_adjustment, 0) as rje,
                    COALESCE(tb.audited_amount, 0) as audited
                FROM trial_balance tb
                WHERE tb.project_id = :project_id
                  AND tb.standard_account_code = '4104'
                LIMIT 1
            """),
            {"project_id": project_id},
        )
        tb_row = tb_result.fetchone()
        if tb_row:
            # 审定额作为参考
            begin = float(tb_row.unadj or 0)

    # 计算
    distributable = begin + net_profit + prior_adjustment
    retained_end = distributable - surplus_accrual - dividend

    # 公式链校验
    expected_end = begin + net_profit + prior_adjustment - surplus_accrual - dividend
    formula_diff = round(retained_end - expected_end, 2)
    formula_check = abs(formula_diff) < 1.0

    return {
        "begin": round(begin, 2),
        "net_profit": round(net_profit, 2),
        "distributable": round(distributable, 2),
        "surplus_accrual": round(surplus_accrual, 2),
        "dividend": round(dividend, 2),
        "retained_end": round(retained_end, 2),
        "prior_adjustment": round(prior_adjustment, 2),
        "formula_check": formula_check,
        "formula_diff": formula_diff,
    }
