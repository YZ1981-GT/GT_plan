"""E1 货币资金检查表 compute（行数门禁拆分，2026-12-20）。

从主模块 :mod:`checklist_value_sources` 拆出 E1-2 现金明细 / E1-6 银行存款余额调节的
逐行 compute。主模块 ``SPECS["E1"]`` 改引本模块的两个函数（SPECS 表留在主文件）。

本模块不得在顶层 import 主模块（主模块在模块级 import 本模块，反向会成环）；
原子构造器 ``_atom`` / ``_amount_atom`` 是无副作用的纯函数，此处自带同形副本（与主模块逐字节等价），
避免反向依赖。主模块 docstring 的「口径铁律」同样适用：改这里前先看前端权威实现与对拍夹具。
"""

from __future__ import annotations

from typing import Any, Mapping

from app.services.formula_push.js_compat import parse_num

#: 与主模块同口径
ROUND_AMOUNT = 2


def _atom(kind: str, key: str, value: Any, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": key, "value": value, "ref": ref}


def _amount_atom(kind: str, key: str, value: float, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": key, "value": value, "ref": ref}


def _compute_e1_cash_detail(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """E1-2 现金明细：``endingFc`` / ``endingRmb`` / ``auditedRmb``。

    权威实现 ``useE1CashDetail.recalcRow`` = ``useE1FormulaEngine.calcCashBalance``（期末原币 =
    期初 + 增加 − 减少）→ ``calcFxConvert``（× 汇率）→ 审定 = 折算 + 调整×汇率。
    计算字段不入库（前端 serializeRows 只存录入列），本层重算后入库供下钻。
    """
    opening = parse_num(row.get("opening"))
    increase = parse_num(row.get("increase"))
    decrease = parse_num(row.get("decrease"))
    fx_rate = parse_num(row.get("fxRate"))
    adjustment = parse_num(row.get("adjustment"))
    ending_fc = opening + increase - decrease
    ending_rmb = ending_fc * fx_rate
    audited_rmb = ending_rmb + adjustment * fx_rate
    return [
        ("endingFc", round(ending_fc, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "期初余额", opening),
            _amount_atom("WP_ROW", "本期增加", increase),
            _amount_atom("WP_ROW", "本期减少", decrease),
        ]),
        ("endingRmb", round(ending_rmb, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "期末余额（原币）", ending_fc),
            _amount_atom("WP_ROW", "期末汇率", fx_rate),
        ]),
        ("auditedRmb", round(audited_rmb, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "期末折算人民币", ending_rmb),
            _amount_atom("WP_ROW", "审计调整（原币）", adjustment),
            _amount_atom("WP_ROW", "期末汇率", fx_rate),
        ]),
    ]


def _compute_e1_reconciliation(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """E1-6 银行存款余额调节：两侧调节后余额与差额。

    权威实现 ``useE1Reconciliation.recalcRow``：未变现项合计优先取行内四类数组 Σamount
    （``sumItems``），数组缺失时回落旧版汇总字段 ``bankReceived`` 等（``legacyPlaceholder``
    同型：数组不是 Array 才用旧字段）；调节后企业余额 = 账面 + 银收企未收 − 银付企未付、
    调节后银行余额 = 对账单 + 企收银未收 − 企付银未付、diff = 企业侧 − 银行侧。
    """

    def items_sum(key: str, legacy: str) -> float:
        raw = row.get(key)
        if isinstance(raw, list):
            return sum(parse_num(i.get("amount")) for i in raw if isinstance(i, Mapping))
        # 旧版汇总字段：前端 legacyPlaceholder 在 |金额| ≤ 0.005 时不迁出明细 ⇒ 记 0
        value = parse_num(row.get(legacy))
        return value if abs(value) > 0.005 else 0.0

    book_balance = parse_num(row.get("bookBalance"))
    statement_balance = parse_num(row.get("statementBalance"))
    company_received = items_sum("bankReceivedCompanyUnreceivedItems", "companyReceived")
    company_paid = items_sum("bankPaidCompanyUnpaidItems", "companyPaid")
    bank_received = items_sum("companyReceivedBankUnreceivedItems", "bankReceived")
    bank_paid = items_sum("companyPaidBankUnpaidItems", "bankPaid")
    reconciled_book = book_balance + company_received - company_paid
    reconciled_statement = statement_balance + bank_received - bank_paid
    diff = reconciled_book - reconciled_statement
    return [
        ("reconciledBook", round(reconciled_book, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "账面余额", book_balance),
            _amount_atom("WP_ROW", "银行已收企业未收 Σ金额", company_received),
            _amount_atom("WP_ROW", "银行已付企业未付 Σ金额", company_paid),
        ]),
        ("reconciledStatement", round(reconciled_statement, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "对账单余额", statement_balance),
            _amount_atom("WP_ROW", "企业已收银行未收 Σ金额", bank_received),
            _amount_atom("WP_ROW", "企业已付银行未付 Σ金额", bank_paid),
        ]),
        ("diff", round(diff, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "调节后企业余额", reconciled_book),
            _amount_atom("WP_ROW", "调节后银行余额", reconciled_statement),
        ]),
    ]
