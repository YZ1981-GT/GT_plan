"""从服务端已保存的合并工作表构造 canonical 草稿分录分组。"""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from app.models.consolidation_schemas import WorksheetSourceGroup, WorksheetSourceLine
from app.services.consol_tree_service import TreeNode

ORIGIN_SHEETS: dict[str, str] = {
    "ws_equity_sim": "equity_sim",
    "ws_internal_arap": "internal_arap",
    "ws_internal_trade": "internal_trade",
    "ws_internal_cashflow": "internal_cashflow",
}
SHEET_ORIGINS = {sheet: origin for origin, sheet in ORIGIN_SHEETS.items()}
SOURCE_SHEETS = tuple(SHEET_ORIGINS)
_ZERO = Decimal("0")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return _ZERO
    try:
        number = Decimal(str(value).replace(",", "").replace("，", "").replace(" ", ""))
        return number if number.is_finite() else _ZERO
    except (InvalidOperation, ValueError):
        return _ZERO


def _amount(value: Decimal) -> Decimal:
    return value.normalize() if value else _ZERO


def _nonzero(value: Decimal) -> bool:
    return value.quantize(Decimal("0.01")) != 0


def _values(row: dict[str, Any], key: str) -> list[Any]:
    value = row.get(key)
    return value if isinstance(value, list) else []


def _sum(values: Iterable[Any]) -> Decimal:
    return sum((_decimal(value) for value in values), _ZERO)


def _codes(values: Iterable[str | None]) -> list[str]:
    return sorted({_text(value) for value in values if _text(value)})


def _companies(tree: TreeNode, info_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_code = {_text(row.get("company_code")): row for row in info_rows if _text(row.get("company_code"))}
    companies: list[dict[str, Any]] = []
    seen: set[str] = set()
    for child in tree.children or []:
        if child.role not in {"subsidiary", "consol"}:
            continue
        code = _text(child.company_code)
        if not code or code in seen:
            continue
        seen.add(code)
        row = by_code.get(code, {})
        ratio = (
            row.get("non_common_ratio") or row.get("common_ratio")
            or row.get("no_consol_ratio") or 0
        )
        companies.append({
            "name": child.company_name or code,
            "code": code,
            "ratio": _decimal(ratio),
        })
    return companies


def _code_of(companies: list[dict[str, Any]], root_code: str, name: Any) -> str | None:
    wanted = _text(name)
    if not wanted:
        return None
    if wanted == "母公司":
        return root_code or None
    return next((item["code"] for item in companies if item["name"] == wanted), None)


def _line(subject: Any, detail: Any, direction: Any, amount: Decimal) -> WorksheetSourceLine:
    return WorksheetSourceLine(
        subject=_text(subject), detail=_text(detail) or None,
        direction=_text(direction), amount=_amount(amount),
    )


def equity_groups(
    rows: list[dict[str, Any]], companies: list[dict[str, Any]], root_code: str,
) -> list[WorksheetSourceGroup]:
    steps = (
        (1, "期初长投模拟", "期初模拟"),
        (2, "模拟当期长期股权投资", "当期模拟"),
        (3, "还原分红影响", "还原分红"),
    )
    groups: list[WorksheetSourceGroup] = []
    for number, title, label in steps:
        start = next((i for i, row in enumerate(rows) if row.get("isStep") and _text(row.get("step")) == title), -1)
        if start < 0:
            continue
        body: list[dict[str, Any]] = []
        for row in rows[start + 1:]:
            if row.get("isStep"):
                break
            body.append(row)
        for index, company in enumerate(companies):
            lines = [
                _line(row.get("subject"), row.get("detail"), row.get("direction"), amount)
                for row in body
                if _nonzero(amount := _decimal((_values(row, "values") + [None] * (index + 1))[index]))
            ]
            if not lines:
                continue
            groups.append(WorksheetSourceGroup(
                origin="ws_equity_sim",
                origin_key=f"equity_sim:step{number}:{company['code'] or '名称:' + company['name']}",
                description=f"模拟权益法·{label}：{company['name'] or company['code']}",
                lines=lines,
                related_company_codes=_codes((root_code, company["code"])),
            ))
    return groups


def _arap_pairs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pairs: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for row in rows:
        local_subject, remote_subject = _text(row.get("localSubject")), _text(row.get("remoteSubject"))
        if not local_subject and not remote_subject:
            continue
        key = f"{local_subject}|{remote_subject}"
        pair = pairs.setdefault(key, {
            "localSubject": local_subject, "remoteSubject": remote_subject,
            "local": _ZERO, "remote": _ZERO, "localImp": _ZERO, "remoteImp": _ZERO,
            "companies": [],
        })
        pair["local"] += _sum(_values(row, "localAmounts"))
        pair["remote"] += _sum(_values(row, "remoteAmounts"))
        pair["localImp"] += _sum(_values(row, "localImpairments"))
        pair["remoteImp"] += _sum(_values(row, "remoteImpairments"))
        for company in (_text(row.get("localCompany")), _text(row.get("remoteCompany"))):
            if company and company not in pair["companies"]:
                pair["companies"].append(company)
    return list(pairs.values())


def _arap_sides(pair: dict[str, Any]) -> tuple[str, str]:
    local = pair["localSubject"] or pair["remoteSubject"]
    remote = pair["remoteSubject"] or pair["localSubject"]
    liability = lambda value: any(word in value for word in ("应付", "预收", "合同负债"))
    asset = lambda value: any(word in value for word in ("应收", "预付", "合同资产"))
    if asset(local) and liability(remote):
        return remote, local
    return local, remote


def arap_groups(
    rows: list[dict[str, Any]], companies: list[dict[str, Any]], root_code: str,
) -> list[WorksheetSourceGroup]:
    groups: list[WorksheetSourceGroup] = []
    for pair in _arap_pairs(rows):
        key = f"{pair['localSubject']}|{pair['remoteSubject']}"
        related = _codes(_code_of(companies, root_code, name) for name in pair["companies"])
        amount = min(pair["local"], pair["remote"])
        if amount > 0 and _nonzero(amount):
            debit, credit = _arap_sides(pair)
            groups.append(WorksheetSourceGroup(
                origin="ws_internal_arap", origin_key=f"internal_arap:pair:{key}",
                description=f"内部往来抵销：{debit} ↔ {credit}",
                lines=[_line(debit, None, "借", amount), _line(credit, None, "贷", amount)],
                related_company_codes=related,
            ))
        for side, impairment, subject in (
            ("local", pair["localImp"], pair["localSubject"]),
            ("remote", pair["remoteImp"], pair["remoteSubject"]),
        ):
            if impairment <= 0 or not _nonzero(impairment):
                continue
            groups.append(WorksheetSourceGroup(
                origin="ws_internal_arap",
                origin_key=f"internal_arap:bad_debt_{side}:{key}",
                description=f"冲回{'本方' if side == 'local' else '对方'}内部往来坏账准备（{subject or '未填科目'}）",
                lines=[
                    _line("坏账准备", None, "借", impairment),
                    _line("信用减值损失", None, "贷", impairment),
                ],
                related_company_codes=related,
            ))
    return groups


def trade_groups(
    rows: list[dict[str, Any]], companies: list[dict[str, Any]], root_code: str,
) -> list[WorksheetSourceGroup]:
    revenue = cost = unrealized = _ZERO
    names: list[str] = []
    for row in rows:
        seller, buyer = _text(row.get("sellerCompany")), _text(row.get("buyerCompany"))
        if not seller or not buyer:
            continue
        revenue += _decimal(row.get("sellerAmount"))
        cost += _decimal(row.get("buyerAmount"))
        unrealized += _decimal(row.get("unrealizedProfit")) * _decimal(row.get("inventoryRatio")) / 100
        for name in (seller, buyer):
            if name not in names:
                names.append(name)
    related = _codes(_code_of(companies, root_code, name) for name in names)
    groups: list[WorksheetSourceGroup] = []
    amount = min(revenue, cost)
    if amount > 0 and _nonzero(amount):
        groups.append(WorksheetSourceGroup(
            origin="ws_internal_trade", origin_key="internal_trade:revenue",
            description="内部交易收入与成本抵销",
            lines=[_line("营业收入", None, "借", amount), _line("营业成本", None, "贷", amount)],
            related_company_codes=related,
        ))
    if unrealized > 0 and _nonzero(unrealized):
        groups.append(WorksheetSourceGroup(
            origin="ws_internal_trade", origin_key="internal_trade:unrealized",
            description="存货中未实现内部利润抵销", entry_type="unrealized_profit",
            lines=[_line("营业成本", None, "借", unrealized), _line("存货", None, "贷", unrealized)],
            related_company_codes=related,
        ))
    return groups


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _cf_item(row: dict[str, Any], side: str, by_code: dict[str, dict], by_name: dict[str, dict]) -> dict | None:
    code = _text(row.get(f"{side}ItemCode"))
    return by_code.get(code) if code else by_name.get(_text(row.get(f"{side}Item")))


def cashflow_groups(
    rows: list[dict[str, Any]], companies: list[dict[str, Any]], root_code: str, items: list[dict[str, str]],
) -> tuple[list[WorksheetSourceGroup], list[dict[str, Any]], list[dict[str, Any]]]:
    """内部现金流抵消表 ⇒ 每行一笔「内部现金流量抵销」（spec consol-five-feature-closure R3）。

    收款方流入行记借、付款方流出行记贷，金额取两方较小者；两方金额不同 ⇒ 写进 ``diffs``（生成前须用户确认）。
    项目不是本项目现金流量表的明细行、方向不对、缺企业或金额 ⇒ 写进 ``skipped`` 不生成。
    返回 ``(groups, diffs, skipped)``。
    """
    by_code = {item["row_code"]: item for item in items}
    by_name = {item["row_name"]: item for item in items}
    groups: list[WorksheetSourceGroup] = []
    diffs: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, row in enumerate(rows, 1):
        payer, receiver = _text(row.get("payerCompany")), _text(row.get("receiverCompany"))
        paid, received = _decimal(row.get("payerAmount")), _decimal(row.get("receiverAmount"))
        if not payer and not receiver and not paid and not received:
            continue
        out_item, in_item = _cf_item(row, "payer", by_code, by_name), _cf_item(row, "receiver", by_code, by_name)
        reason = (
            "付款方或收款方未填" if not payer or not receiver
            else "付款方现金流项目不是本项目现金流量表的流出明细行" if not out_item or out_item["direction"] != "out"
            else "收款方现金流项目不是本项目现金流量表的流入明细行" if not in_item or in_item["direction"] != "in"
            else "付款或收款金额未填（或不大于 0）" if paid <= 0 or received <= 0 else None
        )
        if reason:
            skipped.append({"row": index, "reason": reason})
            continue
        amount = min(paid, received)
        base = f"internal_cashflow:{payer}>{receiver}:{out_item['row_code']}>{in_item['row_code']}"
        seen[base] = seen.get(base, 0) + 1
        if paid != received:
            diffs.append({
                "row": index, "payer": payer, "receiver": receiver, "payer_amount": _money(paid),
                "receiver_amount": _money(received), "difference": _money(paid - received),
                "used_amount": _money(amount),
            })
        groups.append(WorksheetSourceGroup(
            origin="ws_internal_cashflow", origin_key=f"{base}#{seen[base]}",
            description=f"内部现金流量抵销：{payer} → {receiver}",
            lines=[
                WorksheetSourceLine(subject=in_item["row_name"], direction="借", amount=_amount(amount),
                                    account_code=in_item["row_code"]),
                WorksheetSourceLine(subject=out_item["row_name"], direction="贷", amount=_amount(amount),
                                    account_code=out_item["row_code"]),
            ],
            related_company_codes=_codes(_code_of(companies, root_code, name) for name in (payer, receiver)),
        ))
    return groups, diffs, skipped


def build_groups_from_worksheet(
    contents: dict[str, dict[str, Any]],
    tree: TreeNode,
    *,
    cash_flow_items: list[dict[str, str]] | None = None,
) -> tuple[list[WorksheetSourceGroup], list[str], dict[str, Any]]:
    """纯函数：工作表内容 → canonical groups、负责来源和摘要。

    ``cash_flow_items``：本项目合并现金流量表明细行与方向（``consol_cash_flow.cash_flow_items``）。
    """
    info_rows = (contents.get("info") or {}).get("rows") or []
    info_rows = [row for row in info_rows if isinstance(row, dict)]
    companies = _companies(tree, info_rows)
    root_code = _text(tree.company_code)
    equity_content = contents.get("equity_sim") or {}
    equity_rows_raw = equity_content.get("rows") or {}
    equity_rows = (
        equity_rows_raw.get("direct") or [] if isinstance(equity_rows_raw, dict)
        else equity_rows_raw if isinstance(equity_rows_raw, list) else []
    )
    arap_rows = (contents.get("internal_arap") or {}).get("rows") or []
    trade_rows = (contents.get("internal_trade") or {}).get("rows") or []
    by_origin = {
        "ws_equity_sim": equity_groups(
            [row for row in equity_rows if isinstance(row, dict)], companies, root_code,
        ),
        "ws_internal_arap": arap_groups(
            [row for row in arap_rows if isinstance(row, dict)], companies, root_code,
        ),
        "ws_internal_trade": trade_groups(
            [row for row in trade_rows if isinstance(row, dict)], companies, root_code,
        ),
    }
    cf_rows = (contents.get("internal_cashflow") or {}).get("rows") or []
    cf_groups, cf_diffs, cf_skipped = cashflow_groups(
        [row for row in cf_rows if isinstance(row, dict)], companies, root_code, list(cash_flow_items or []),
    )
    by_origin["ws_internal_cashflow"] = cf_groups
    origins = [
        origin for origin, sheet in ORIGIN_SHEETS.items()
        if sheet in contents or bool(by_origin[origin])
    ]
    groups = [group for origin in ORIGIN_SHEETS for group in by_origin[origin]]
    summary = {
        "company_count": len(companies),
        "group_count": len(groups),
        "groups_by_origin": {origin: len(items) for origin, items in by_origin.items()},
    }
    if "internal_cashflow" in contents:  # 差异须确认、跳过的行写明原因（R3）
        summary.update(cashflow_diffs=cf_diffs, cashflow_skipped=cf_skipped)
    return groups, origins, summary
