"""M10 其他权益工具 — 服务层

科目4401其他权益工具（贷方/权益类）
- 导入导出：M10-2明细表（永续债/优先股动态行）
- CAS37负债权益区分：逐项金融工具判定分类
- 金额守恒：权益部分+负债部分=工具总额

Requirements: 6.6, 4.2-4.3, 6.1-6.3
"""

from __future__ import annotations

import io
import json
import logging
from typing import Any

import sqlalchemy as sa
from openpyxl import Workbook, load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.checklist_response_writer import ChecklistResponseWriter
from app.services.m10_detail_rows import (
    cell_text,
    export_cells,
    merge_import,
    page_item_id,
    restore_rows,
)

logger = logging.getLogger(__name__)

# ─── M10-2 明细表列头定义 ────────────────────────────────────────────────────

_M10_2_HEADERS = [
    "序号",
    "工具名称",
    "工具类型",
    "发行日期",
    "到期日/永续",
    "发行金额",
    "票面利率/股息率",
    "期初余额",
    "本期发行",
    "本期赎回/转换",
    "本期利息/股息",
    "期末余额",
    "CAS37分类",
    "备注",
]

_CLASSIFICATION_ITEM_PREFIX = "M10-4-item-"

TOLERANCE = 0.01


def _parse_num(v: Any) -> float:
    """安全解析数值."""
    if v is None or v == "":
        return 0.0
    try:
        f = float(v)
        return 0.0 if f != f else f
    except (ValueError, TypeError):
        return 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# 导出模板
# ═══════════════════════════════════════════════════════════════════════════════


async def export_template(
    wp_id: str, db: AsyncSession, *, sheet: str | None = None
) -> io.BytesIO:
    """生成M10空白模板xlsx."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet or "M10-2"

    # 写入列头
    for col_idx, header in enumerate(_M10_2_HEADERS, 1):
        ws.cell(row=1, column=col_idx, value=header)

    # 冻结首行
    ws.freeze_panes = "A2"

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


# ═══════════════════════════════════════════════════════════════════════════════
# 导出数据
# ═══════════════════════════════════════════════════════════════════════════════


async def _load_detail_items(db: AsyncSession, wp_id: str) -> list[tuple[str, Any, Any]]:
    """该底稿全部 M10-2 明细条目 ``(item_id, remark, conclusion)``（页面形态与旧导入形态都在内）。"""
    rows = (
        await db.execute(
            sa.text(
                "SELECT item_id, remark, conclusion "
                "FROM checklist_responses "
                "WHERE wp_id = :wid AND item_id LIKE 'M10-2-row-%' "
                "ORDER BY item_id"
            ),
            {"wid": wp_id},
        )
    ).fetchall()
    return [(r.item_id, r.remark, r.conclusion) for r in rows]


async def export_data(
    wp_id: str, db: AsyncSession, *, sheet: str | None = None
) -> io.BytesIO:
    """导出当前M10-2明细数据到xlsx（与页面同一套还原规则，行序即页面行序）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet or "M10-2"

    # 写入列头
    for col_idx, header in enumerate(_M10_2_HEADERS, 1):
        ws.cell(row=1, column=col_idx, value=header)

    rows, _present = restore_rows(await _load_detail_items(db, wp_id))
    for position, row in enumerate(rows, start=1):
        for col_idx, value in enumerate(export_cells(position, row), start=1):
            ws.cell(row=position + 1, column=col_idx, value=value)

    ws.freeze_panes = "A2"
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer


# ═══════════════════════════════════════════════════════════════════════════════
# 导入数据
# ═══════════════════════════════════════════════════════════════════════════════


async def import_data(
    wp_id: str, content: bytes, db: AsyncSession, *, sheet: str | None = None
) -> dict[str, Any]:
    """解析xlsx，整体替换 M10-2 明细（页面形态 ``M10-2-row-{n}-data``）。

    同名工具沿用页面专有字段；文件里没有明细行时不改动已有数据。
    """
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    target_sheet = sheet or "M10-2"

    # 尝试匹配sheet名
    ws = None
    for name in wb.sheetnames:
        if target_sheet in name:
            ws = wb[name]
            break
    if ws is None:
        ws = wb.active

    if ws is None:
        raise ValueError(f"无法找到工作表 '{target_sheet}'")

    # 解析列头（第1行）
    header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
    if not header_row:
        raise ValueError("模板无列头行")

    warnings: list[str] = []
    lines: list[tuple[int, tuple[Any, ...]]] = []
    for line, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        # 跳过全空行
        if not any(cell is not None and str(cell).strip() for cell in row):
            continue
        if not cell_text(row[1] if len(row) > 1 else None):
            warnings.append(f"第{line}行: 工具名称为空，已跳过")
            continue
        lines.append((line, row))

    writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)
    if not lines:
        warnings.append("文件里没有可导入的明细行，已有明细未改动")
        return {"imported_count": 0, "warnings": warnings}

    existing, present = restore_rows(await _load_detail_items(db, wp_id))
    rows = merge_import(lines, existing, warnings)
    written: set[str] = set()
    for position, row_data in enumerate(rows, start=1):
        item_id = page_item_id(position)
        await writer.upsert(item_id, remark=json.dumps(row_data, ensure_ascii=False), conclusion=None)
        written.add(item_id)
    # 被替换掉的条目（多出的页面行、旧导入形态）清空而不删行：writer 只有 upsert 一种写法。
    for item_id in present:
        if item_id not in written:
            await writer.upsert(item_id, remark=None, conclusion=None)

    return {"imported_count": len(rows), "warnings": warnings}


# ═══════════════════════════════════════════════════════════════════════════════
# CAS37 纯函数：负债权益区分判定 (Requirements 4.2-4.3, 6.1-6.3)
# ═══════════════════════════════════════════════════════════════════════════════


def classify_instrument(has_contractual_obligation: bool) -> str:
    """CAS37 分类判定（纯函数）。

    根据发行方是否存在交付现金/其他金融资产的合同义务：
    - 有合同义务 → 'liability'（金融负债）
    - 无合同义务 → 'equity'（权益工具）

    Requirement 6.1: classifyInstrument(hasContractualObligation)
    """
    return "liability" if has_contractual_obligation else "equity"


def split_amount(total: float, equity_part: float) -> float:
    """计算负债部分金额（纯函数）。

    一项复合金融工具拆分为权益部分与负债部分：
    负债部分 = 总额 - 权益部分

    Requirement 6.2: splitAmount(total, equityPart) = total - equityPart
    """
    return total - equity_part


def validate_classification_consistency(
    equity: float, liability: float, total: float
) -> bool:
    """校验权益+负债金额守恒（纯函数）。

    权益部分 + 负债部分 ≈ 工具总额（容差 TOLERANCE）。
    ADR-3: 权益+负债金额守恒，防止拆分错误。

    Requirement 6.3: calcClassificationConsistency(eq, liab, total)
    """
    return abs(equity + liability - total) < TOLERANCE


# ═══════════════════════════════════════════════════════════════════════════════
# CAS37 分类明细查询
# ═══════════════════════════════════════════════════════════════════════════════


async def get_classification_detail(
    wp_id: str, db: AsyncSession
) -> list[dict[str, Any]]:
    """获取每项金融工具的CAS37分类明细。

    从 checklist_responses 查询 M10-4 逐条判定记录，
    返回每项工具的判定要素 + 分类结论 + 金额。

    Requirement 4.2-4.3: 逐条判定 + 权益/负债守恒
    """
    rows = (
        await db.execute(
            sa.text(
                "SELECT item_id, conclusion "
                "FROM checklist_responses "
                "WHERE wp_id = :wid AND item_id LIKE :prefix "
                "ORDER BY item_id"
            ),
            {"wid": wp_id, "prefix": f"{_CLASSIFICATION_ITEM_PREFIX}%"},
        )
    ).fetchall()

    details: list[dict[str, Any]] = []
    for r in rows:
        data: dict[str, Any] = {}
        raw = r.conclusion
        if raw and isinstance(raw, str):
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                pass

        instrument_name = data.get("instrument_name", "")
        has_obligation = data.get("has_contractual_obligation", False)
        amount = _parse_num(data.get("amount"))
        equity_part = _parse_num(data.get("equity_part"))

        # 用纯函数进行分类判定
        classification = classify_instrument(bool(has_obligation))
        liability_part = split_amount(amount, equity_part) if amount > 0 else 0.0
        is_consistent = validate_classification_consistency(
            equity_part, liability_part, amount
        ) if amount > 0 else True

        details.append({
            "item_id": r.item_id,
            "instrument_name": instrument_name,
            "has_contractual_obligation": has_obligation,
            "classification": classification,
            "amount": amount,
            "equity_part": equity_part,
            "liability_part": liability_part,
            "is_consistent": is_consistent,
            # 判定要素明细
            "mandatory_payment": data.get("mandatory_payment", False),
            "redemption_obligation": data.get("redemption_obligation", False),
            "settlement_method": data.get("settlement_method", ""),
        })

    return details


# ═══════════════════════════════════════════════════════════════════════════════
# CAS37 负债权益区分汇总
# ═══════════════════════════════════════════════════════════════════════════════


async def get_classification_summary(
    wp_id: str, db: AsyncSession
) -> dict[str, Any]:
    """从checklist_responses查询M10-4区分项，聚合权益/负债金额."""
    rows = (
        await db.execute(
            sa.text(
                "SELECT item_id, conclusion "
                "FROM checklist_responses "
                "WHERE wp_id = :wid AND item_id LIKE :prefix "
                "ORDER BY item_id"
            ),
            {"wid": wp_id, "prefix": f"{_CLASSIFICATION_ITEM_PREFIX}%"},
        )
    ).fetchall()

    equity_total = 0.0
    liability_total = 0.0
    items: list[dict[str, Any]] = []

    for r in rows:
        data: dict[str, Any] = {}
        raw = r.conclusion
        if raw and isinstance(raw, str):
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                pass

        classification = data.get("classification", "").lower()
        amount = _parse_num(data.get("amount"))
        instrument_name = data.get("instrument_name", "")

        if classification == "equity":
            equity_total += amount
        elif classification == "liability":
            liability_total += amount

        items.append({
            "instrument_name": instrument_name,
            "classification": classification,
            "amount": amount,
        })

    total = equity_total + liability_total
    is_consistent = True
    # 如果有明确 total 字段，校验守恒
    if items:
        declared_total = sum(_parse_num(i.get("amount", 0)) for i in items)
        is_consistent = abs(equity_total + liability_total - declared_total) < TOLERANCE

    return {
        "equity_total": equity_total,
        "liability_total": liability_total,
        "total": total,
        "is_consistent": is_consistent,
        "items": items,
    }
