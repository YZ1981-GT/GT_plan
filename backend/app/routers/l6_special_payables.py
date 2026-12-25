"""L6 专项应付款 — 导入导出三级端点

3个端点：
- GET  /api/l6-special-payables/{wp_id}/export-template   多sheet空白模板xlsx
- GET  /api/l6-special-payables/{wp_id}/export-data        当前数据xlsx
- POST /api/l6-special-payables/{wp_id}/import-data        解析xlsx写入（multipart）

科目编码: 2601专项应付款（贷方/负债类）
RFC5987 Content-Disposition header with Chinese filename encoding

Sheet支持: L6-2 明细表（动态行）

Requirements: 6.5
"""

from __future__ import annotations

from app.core.import_limits import IMPORT_ROW_LIMIT
from app.services.checklist_response_writer import ChecklistResponseWriter
import io
import json
import logging
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user
from app.models.core import User

from app.routers.wp_render_strategies._x3_adjustment_import_export import (
    X3_SHEET_SPECS,
    attach_shape_a_routes,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/l6-special-payables",
    tags=["L6 专项应付款"],
)


# ═══════════════════════════════════════════════════════════════════════════════
# 导入导出配置
# ═══════════════════════════════════════════════════════════════════════════════

_ROW_LIMIT = IMPORT_ROW_LIMIT  # 不截断（app.core.import_limits）

# L6 各sheet导出配置（动态行表格）
_SHEET_CONFIGS: dict[str, dict[str, Any]] = {
    "L6-2": {
        "title": "L6-2 明细表",
        "headers": [
            "专项项目", "拨款来源", "批文号", "用途", "拨款日期",
            "期初余额", "本期拨入", "本期使用", "本期结转", "期末余额",
            "合同编号", "对方单位", "币种", "合同金额",
            "使用进度", "结余处理方式", "是否专款专用", "核查结论",
            "实际用途", "用途偏差说明", "附件", "备注",
        ],
        "fields": [
            "projectName", "fundSource", "approvalNo", "purpose", "grantDate",
            "beginBalance", "periodGranted", "periodUsed", "periodCarryover", "endBalance",
            "contractNo", "counterparty", "currency", "contractAmount",
            "usageProgress", "surplusHandling", "isEarmarked", "checkConclusion",
            "actualUsage", "deviationNote", "attachment", "remark",
        ],
    },
}

#: 本模块的短前缀 = catalog `import_export.api_prefix`，单份 UI 与批量两条通路共用它。
_IE_API_PREFIX = "l6"

#: 本前缀的 X-3 sheet 码 —— 从 `X3_SHEET_SPECS`（Key_Ledger 单一真源）按短前缀**反查**。
#: 🔴 本模块内不写 X-3 字面量：写死一份即成后端第二真源，前端改键时不会打红。
#: 反查为空 ⇒ 下面 `attach_shape_a_routes` 立即抛 `X3ContractError`（fail-loud，不静默少端点）。
_X3_CODES: frozenset[str] = frozenset(
    code for code, spec in X3_SHEET_SPECS.items() if spec.api_prefix == _IE_API_PREFIX
)

#: 本前缀 sheet 白名单的**唯一真源**（R4.4）= 形态 B（长前缀）可构建的 sheet + 形态 A 的 X-3。
#:
#: 🔴 本前缀的白名单载体是 **dict**（`_SHEET_CONFIGS`，键 = sheet 码、值 = 该 sheet 的
#:    列头/字段配置），既有校验表达式 `sheet in _SHEET_CONFIGS` 与其后的 `_SHEET_CONFIGS[sheet]`
#:    取配置是**同一次查表**，不是一个纯白名单。故这里的派生方向只能是
#:    `_SHEET_CONFIGS.keys() → IE_SHEETS`（sheet 码仍只写一次、漂移结构上不可能），
#:    **不能**把既有表达式改指 `IE_SHEETS`：那样 `sheet=L6-3` 会越过 400 走到
#:    `_SHEET_CONFIGS[sheet]` 抛 KeyError（500），或落到「不传 sheet 就导出全部 config」那条
#:    分支静默导出全部 sheet —— 两者都是既有行为变更且更糟。X-3 只由形态 A 端点服务。
IE_SHEETS: frozenset[str] = frozenset(_SHEET_CONFIGS) | _X3_CODES

attach_shape_a_routes(router, api_prefix=_IE_API_PREFIX, sheets=_X3_CODES)

_NUMERIC_FIELDS: set[str] = {
    "beginBalance", "periodGranted", "periodUsed", "periodCarryover", "endBalance",
    "contractAmount",
}


# ═══════════════════════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════════════════════


def _style_header_row(ws: Any) -> None:
    """给表头行设置样式"""
    header_font = Font(bold=True, size=11)
    header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        ws.column_dimensions[cell.column_letter].width = max(
            len(str(cell.value or "")) * 2 + 4, 12
        )
    ws.freeze_panes = "A2"


def _safe_float(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


# ═══════════════════════════════════════════════════════════════════════════════
# 端点
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{wp_id}/export-template")
async def l6_export_template(
    wp_id: str,
    sheet: str | None = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """导出空白xlsx模板（多sheet，按动态行表格分sheet）

    Query params:
        sheet: 可选，指定导出单个sheet（L6-2）

    Requirements: 6.5
    """
    wb = Workbook()
    wb.remove(wb.active)

    configs_to_export = _SHEET_CONFIGS
    if sheet and sheet in _SHEET_CONFIGS:
        configs_to_export = {sheet: _SHEET_CONFIGS[sheet]}
    elif sheet and sheet not in _SHEET_CONFIGS:
        raise HTTPException(400, f"不支持的sheet: {sheet}，可选: {list(_SHEET_CONFIGS.keys())}")

    for _sheet_key, config in configs_to_export.items():
        ws = wb.create_sheet(title=config["title"][:31])
        for col_idx, header in enumerate(config["headers"], 1):
            ws.cell(row=1, column=col_idx, value=header)
        _style_header_row(ws)

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    filename = f"L6专项应付款_{sheet or '全部'}_模板.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/{wp_id}/export-data")
async def l6_export_data(
    wp_id: str,
    sheet: str | None = None,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """导出含当前数据的xlsx（多sheet）

    从 checklist_responses 读取已保存的数据并填入xlsx。

    Query params:
        sheet: 可选，指定导出单个sheet

    Requirements: 6.5
    """
    import sqlalchemy as sa

    wb = Workbook()
    wb.remove(wb.active)

    configs_to_export = _SHEET_CONFIGS
    if sheet and sheet in _SHEET_CONFIGS:
        configs_to_export = {sheet: _SHEET_CONFIGS[sheet]}
    elif sheet and sheet not in _SHEET_CONFIGS:
        raise HTTPException(400, f"不支持的sheet: {sheet}，可选: {list(_SHEET_CONFIGS.keys())}")

    for sheet_key, config in configs_to_export.items():
        ws = wb.create_sheet(title=config["title"][:31])
        for col_idx, header in enumerate(config["headers"], 1):
            ws.cell(row=1, column=col_idx, value=header)
        _style_header_row(ws)

        # 读取对应数据
        item_id = f"L6-{sheet_key}-rows"
        result = await db.execute(
            sa.text(
                "SELECT remark FROM checklist_responses "
                "WHERE wp_id = :wp_id AND item_id = :item_id LIMIT 1"
            ),
            {"wp_id": wp_id, "item_id": item_id},
        )
        row = result.fetchone()
        data_rows: list[dict] = []
        if row and row.remark:
            try:
                data_rows = json.loads(row.remark)
            except (json.JSONDecodeError, TypeError):
                pass

        for data_row in data_rows:
            row_values = []
            for field in config["fields"]:
                val = data_row.get(field, "")
                row_values.append(val if val is not None else "")
            ws.append(row_values)

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    filename = f"L6专项应付款_{sheet or '全部'}_数据.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/{wp_id}/import-data")
async def l6_import_data(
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
        { imported_count: int, field_count: int, warnings: list[str] }

    Requirements: 6.5
    """
    content = await file.read()

    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "文件大小超过 10MB 限制")

    try:
        wbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(400, "无法解析xlsx文件")

    imported_counts: dict[str, int] = {}
    pending_writes: list[tuple[str, str]] = []
    field_count = 0
    warnings: list[str] = []

    for ws in wbook.worksheets:
        ws_title = ws.title.strip()

        # 尝试匹配到配置
        matched_config: dict[str, Any] | None = None
        matched_key: str | None = None

        for sheet_key, config in _SHEET_CONFIGS.items():
            if config["title"][:31] == ws_title or sheet_key in ws_title:
                matched_config = config
                matched_key = sheet_key
                break

        if not matched_config or not matched_key:
            continue

        # 若指定了sheet，跳过不匹配的
        if sheet and matched_key != sheet:
            continue

        # 读取表头
        actual_headers: list[str] = []
        for cell in next(ws.iter_rows(min_row=1, max_row=1)):
            if cell.value is not None:
                actual_headers.append(str(cell.value).strip())

        # 校验表头结构
        expected_headers = matched_config["headers"]
        if actual_headers and actual_headers[:3] != expected_headers[:3]:
            warnings.append(f"Sheet '{ws_title}' 表头结构不匹配，尝试按位置解析")

        # 解析数据行
        parsed_rows: list[dict] = []
        for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if row_idx > _ROW_LIMIT + 1:
                warnings.append(f"Sheet '{ws_title}' 超过 {_ROW_LIMIT} 行限制，已截断")
                break
            if all(cell is None or str(cell).strip() == "" for cell in row):
                continue

            row_data: dict[str, Any] = {"rowId": str(uuid4())}
            fields = matched_config["fields"]
            headers = matched_config["headers"]

            for i, (header, field) in enumerate(zip(headers, fields)):
                try:
                    header_idx = actual_headers.index(header)
                    raw_val = row[header_idx] if header_idx < len(row) else None
                except (ValueError, IndexError):
                    raw_val = row[i] if i < len(row) else None

                if field in _NUMERIC_FIELDS:
                    row_data[field] = _safe_float(raw_val)
                else:
                    row_data[field] = _safe_str(raw_val)

            parsed_rows.append(row_data)
            field_count += len(fields)

        imported_counts[matched_key] = len(parsed_rows)

        # 延后到 workbook 全部解析完成后统一写入，避免后续 sheet 解析失败留下半批事务。
        pending_writes.append(
            (
                f"L6-{matched_key}-rows",
                json.dumps(parsed_rows, ensure_ascii=False),
            )
        )

    try:
        if pending_writes:
            writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)
            for item_id, remark in pending_writes:
                await writer.upsert(item_id, remark=remark)
        await db.flush()
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    result: dict[str, Any] = {
        "imported_count": sum(imported_counts.values()),
        "field_count": field_count,
    }
    if warnings:
        result["warnings"] = warnings

    return result
