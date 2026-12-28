"""抽凭台账导出 Excel（spec voucher-sampling-ledger-evidence R3）：待调取凭证清单 + 抽凭明细两张表。"""

from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

VOUCHER_HEADERS = (
    "序号", "凭证日期", "凭证字", "凭证号", "摘要", "借方合计", "贷方合计",
    "涉及底稿", "涉及抽凭表", "抽中笔数", "附件数", "识别结果", "核对状态", "备注",
)
LINE_HEADERS = (
    "序号", "底稿编号", "底稿名称", "抽凭表", "凭证日期", "凭证字", "凭证号", "科目编码", "科目名称",
    "借贷", "金额", "摘要", "来源", "阶段", "核对状态", "备注",
)
_WIDTHS = {"摘要": 36, "涉及抽凭表": 30, "底稿名称": 18, "抽凭表": 20, "科目名称": 18, "备注": 22}
_AMOUNT_HEADERS = {"借方合计", "贷方合计", "金额"}
_HEAD_FILL = PatternFill("solid", fgColor="DDE6F2")


def _amount(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def voucher_rows(ledger: dict) -> list[list[Any]]:
    rows = []
    for i, v in enumerate(ledger.get("vouchers", []), start=1):
        rec = v.get("recognition") or {}
        rows.append([
            i, v.get("voucher_date"), v.get("voucher_type"), v.get("voucher_no"), v.get("summary"),
            _amount(v.get("debit_total")), _amount(v.get("credit_total")),
            "、".join(v.get("wp_codes") or []), "、".join(v.get("sheet_names") or []),
            len(v.get("places") or []), len(v.get("attachments") or []),
            rec.get("label") or ("未识别" if v.get("attachments") else ""),
            "已核对" if v.get("checked") else "未测",
            v.get("status_label") or "",
        ])
    return rows


def line_rows(ledger: dict) -> list[list[Any]]:
    rows = []
    n = 0
    for v in ledger.get("vouchers", []):
        for p in v.get("places") or []:
            n += 1
            rows.append([
                n, p.get("wp_code"), p.get("wp_name"), p.get("sheet_name"), v.get("voucher_date"),
                v.get("voucher_type"), v.get("voucher_no"), p.get("account_code"), p.get("account_name"),
                p.get("side_label"), _amount(p.get("amount")), p.get("summary") or v.get("summary"),
                p.get("source_label"), p.get("phase_label"), "已核对" if p.get("checked") else "未测",
                p.get("status_label") or v.get("status_label") or "",
            ])
    return rows


def _sheet(ws, caption: str, headers: tuple[str, ...], rows: list[list[Any]]) -> None:
    ws.append([caption])
    ws["A1"].font = Font(bold=True)
    ws.append(list(headers))
    for cell in ws[2]:
        cell.font = Font(bold=True)
        cell.fill = _HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in rows:
        ws.append(row)
    for col, header in enumerate(headers, start=1):
        letter = get_column_letter(col)
        ws.column_dimensions[letter].width = _WIDTHS.get(header, 16 if header in _AMOUNT_HEADERS else 12)
        if header in _AMOUNT_HEADERS:
            for (cell,) in ws.iter_rows(min_row=3, min_col=col, max_col=col):
                cell.number_format = "#,##0.00"
    ws.freeze_panes = "A3"


def build_workbook(ledger: dict, *, project_name: str, now: datetime | None = None) -> bytes:
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    scope = "本次一键抽凭" if ledger.get("scope") == "batches" else "全部抽凭底稿"
    caption = f"{project_name}　抽凭台账（{scope}）　导出时间 {stamp}"
    wb = Workbook()
    first = wb.active
    first.title = "待调取凭证清单"
    _sheet(first, caption, VOUCHER_HEADERS, voucher_rows(ledger))
    _sheet(wb.create_sheet("抽凭明细"), caption, LINE_HEADERS, line_rows(ledger))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_file_name(project_name: str, scope: str, now: datetime | None = None) -> str:
    day = (now or datetime.now()).strftime("%Y%m%d")
    kind = "本次抽凭台账" if scope == "batches" else "抽凭台账"
    safe = "".join(ch for ch in (project_name or "项目") if ch not in '\\/:*?"<>|').strip() or "项目"
    return f"{safe}_{kind}_{day}.xlsx"
