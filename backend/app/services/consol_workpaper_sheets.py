"""合并工作底稿导出的「编制表」：每张工作表一个结构化 sheet（spec consol-five-feature-closure R4.2）。

原先「编制表」把每张表的数据写成原始 JSON 文本，打开 Excel 看不懂。这里把工作表行展开成表格：
列 = 行里出现过的字段（列表字段按序号展开成多列），列头按已知字段的中文名，没有中文名的保留字段名；
金额（数字）按两位小数格式；每张表的版本与摘要仍写在总览里，供与 Manifest 对账。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

SHEET_LABELS: dict[str, str] = {
    "info": "基本信息表", "cost": "投资明细-成本法", "equity_inv": "投资明细-权益法",
    "net_asset": "净资产表", "equity_sim": "模拟权益法", "capital": "资本公积变动",
    "post_invest": "抵消后长投", "post_income": "抵消后投资收益", "minority": "少数股东权益损益",
    "internal_arap": "内部往来抵消", "internal_trade": "内部交易抵消", "internal_cashflow": "内部现金流抵消",
    "elimination": "合并抵消分录", "g7_suggestions": "G7建议草稿",
    "__derived_node_account__": "差额表（节点×科目）",
}
FIELD_LABELS: dict[str, str] = {
    "company_name": "企业名称", "company_code": "企业代码", "parent_code": "上级企业代码",
    "payerCompany": "付款方", "receiverCompany": "收款方", "payerItem": "付款方现金流项目",
    "payerItemCode": "付款方行次", "payerAmount": "付款方金额", "receiverItem": "收款方现金流项目",
    "receiverItemCode": "收款方行次", "receiverAmount": "收款方金额",
    "localCompany": "本方企业", "localSubject": "本方科目", "localDetail": "本方明细", "localAmounts": "本方金额",
    "localImpairments": "本方坏账准备", "remoteCompany": "对方企业", "remoteSubject": "对方科目",
    "remoteDetail": "对方明细", "remoteAmounts": "对方金额", "remoteImpairments": "对方坏账准备",
    "diffReason": "差异原因", "sellerCompany": "销售方", "buyerCompany": "购买方", "sellerAmount": "销售方金额",
    "buyerAmount": "购买方金额", "unrealizedProfit": "未实现利润", "inventoryRatio": "期末存货比例（%）",
    "subject": "科目", "detail": "明细", "direction": "借贷", "values": "金额", "step": "步骤",
    "remark": "说明", "amount": "金额", "desc": "说明",
    "node_key": "节点", "account_code": "科目码", "account_name": "科目名", "children_amount_sum": "下级合计",
    "adjustment_debit": "调整借方", "adjustment_credit": "调整贷方", "elimination_debit": "抵销借方",
    "elimination_credit": "抵销贷方", "net_difference": "差额", "consolidated_amount": "合并数",
}
_MAX_LIST = 40


def _cell(value: Any) -> Any:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if isinstance(value, (dict, list)):
        return "；".join(f"{k}：{v}" for k, v in value.items()) if isinstance(value, dict) else "、".join(map(str, value))
    return "" if value is None else str(value)


def _row_groups(data: Any) -> list[tuple[str | None, list[dict]]]:
    """工作表数据 ⇒ [(分组名, 行)]；``rows`` 可以是行列表，也可以是 {分组: 行列表}（模拟权益法）。"""
    rows = data.get("rows") if isinstance(data, dict) else data
    if isinstance(rows, list):
        return [(None, [r for r in rows if isinstance(r, dict)])]
    if isinstance(rows, dict):
        return [(str(k), [r for r in v if isinstance(r, dict)]) for k, v in rows.items() if isinstance(v, list)]
    return []


def _columns(rows: list[dict]) -> list[tuple[str, int | None]]:
    """列 = (字段, 序号)；列表字段按最大长度展开（上限 40 列），其余一列。"""
    order: list[str] = []
    widths: dict[str, int | None] = {}
    for row in rows:
        for key, value in row.items():
            if str(key).startswith("_"):
                continue
            if key not in widths:
                order.append(key)
                widths[key] = None
            if isinstance(value, list):
                widths[key] = min(max(widths[key] or 0, len(value)), _MAX_LIST)
    return [(key, i) for key in order for i in (range(widths[key]) if widths[key] else [None])]


def _header(key: str, index: int | None) -> str:
    label = FIELD_LABELS.get(key, key)
    return label if index is None else f"{label}{index + 1}"


def write_worksheet_sheets(wb: Any, worksheets: list[dict[str, Any]]) -> None:
    """总览 sheet「编制表」+ 每张有行的工作表一个 sheet（列头中文、金额两位小数）。"""
    overview = wb.create_sheet("编制表")
    overview.append(["工作表", "表名", "版本", "行数", "内容摘要", "明细 sheet"])
    used = set(wb.sheetnames)
    for item in worksheets:
        key = str(item.get("sheet_key") or "")
        label = SHEET_LABELS.get(key, key)
        groups = _row_groups(item.get("data") or {})
        count = sum(len(rows) for _name, rows in groups)
        name = None
        if count:
            base = f"编制-{label}"[:31]
            name, n = base, 2
            while name in used:
                name = f"{base[:28]}-{n}"
                n += 1
            used.add(name)
            ws = wb.create_sheet(name)
            for group, rows in groups:
                if not rows:
                    continue
                cols = _columns(rows)
                if group is not None:
                    ws.append([f"分组：{group}"])
                ws.append([_header(k, i) for k, i in cols])
                for row in rows:
                    values = []
                    for k, i in cols:
                        raw = row.get(k)
                        values.append(_cell(raw[i] if i is not None and isinstance(raw, list) and i < len(raw)
                                            else (None if i is not None else raw)))
                    ws.append(values)
                    for cell in ws[ws.max_row]:
                        if isinstance(cell.value, float):
                            cell.number_format = "#,##0.00"
                ws.append([])
        overview.append([key, label, item.get("version"), count, item.get("digest"), name or "（无数据）"])


__all__ = ["FIELD_LABELS", "SHEET_LABELS", "write_worksheet_sheets"]
