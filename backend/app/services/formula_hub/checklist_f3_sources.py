"""F3 应付票据「检查表值来源」（2026-12-12，F 循环公式管理收口，范式同 :mod:`checklist_f2_sources`）。

三张表（逐行，口径逐函数对照前端，不是另起算法）：

* F3-2 票据明细（``F3-2-rows``，``useF3Detail.computeRow``）：
  期末未审 = 期初 + 本期开票 − 本期承兑（贷方科目 ``calcCreditBalance``）；期末审定 = 未审 + AJE + RJE；
  期限天数 = 已存天数>0 ? 已存 : ``calcTermDays``；
* F3-4 利息测算（``F3-4-rows``，``useF3InterestCalc.computeInterestRow``）：
  期限天数 = ``calcTermDays``（到期日 − 出票日，向下取整，≤0 → 0）；
  应计利息 = 天数>0 ? round2(面值 × 利率÷100 × 天数 ÷ **360**) : round2(面值 × 利率÷100)；
  差异 = round2(应计利息 − 账面已计利息)。🔴 ÷360 是票据惯例刻意口径，**不要**统一成 365（D1-9 才是 365）；
* F3-5 逾期未付（``F3-5-rows``，``useF3OverdueCheck.computeOverdueRow``）：
  期限天数；未支付金额 = MAX(0, 面值 − 期后已付)。

🔴 **逾期天数不记**：前端 ``calcOverdueDays`` 取 ``new Date()``（打开页面的当天），值每天都变；来源库记一个
会随刷新日期漂移的值没有意义，还会让「同一份数据两次刷新值不同」。宁缺勿造。

口径铁律同 :mod:`checklist_value_sources`：空白行 / 合计行不记；金额 round 2 位（用 JS ``Math.round`` 同款
四舍五入，不用 Python 银行家舍入，否则 0.125 这类值与页面差 0.01）。
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块（理由见 checklist_f2_sources 文件头），不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom, _atom, _date_diff_days  # isort: skip
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _emit,
    _is_summary_row,
    _row_id,
    _row_label,
)
from app.services.formula_push.js_compat import parse_num

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

DETAIL_ITEM = "F3-2-rows"
INTEREST_ITEM = "F3-4-rows"
OVERDUE_ITEM = "F3-5-rows"


def prune_items() -> list[str]:
    return [DETAIL_ITEM, INTEREST_ITEM, OVERDUE_ITEM]


def _num(row: Mapping[str, Any], *keys: str) -> float:
    """``parseNum(raw.a ?? raw.b)``：按顺序取第一个非 None 的键（前端旧字段名回退）。"""
    for key in keys:
        if row.get(key) is not None:
            return parse_num(row.get(key))
    return 0.0


def _round2(value: float) -> float:
    """JS ``Math.round(v * 100) / 100``：四舍五入到正无穷方向（``floor(x + 0.5)``），不是银行家舍入。"""
    return math.floor(value * 100 + 0.5) / 100


def _term_days(issue: Any, due: Any) -> float:
    """``calcTermDays`` = ``calcAccruedDays``：(到期 − 出票) 天数，向下取整；任一侧空 / 非法 / ≤0 → 0。"""
    diff = _date_diff_days(due, issue)
    return float(math.floor(diff)) if diff is not None and diff > 0 else 0.0


# ── F3-2 票据明细 ──────────────────────────────────────────────────────────────


def compute_f3_detail(row: Mapping[str, Any]) -> Computed:
    opening = _num(row, "openingBalance")
    issued = _num(row, "currentIssued", "increase", "currentIncrease")
    accepted = _num(row, "currentAccepted", "decrease", "currentDecrease")
    aje = _num(row, "aje", "ajeAdjustment")
    rje = _num(row, "rje", "rjeReclassification")
    closing_unadj = opening + issued - accepted
    closing_adj = closing_unadj + aje + rje
    stored_term = _num(row, "termDays")
    term = stored_term if stored_term > 0 else _term_days(row.get("issueDate"), row.get("dueDate"))
    out: Computed = [
        ("closingUnadjusted", _round2(closing_unadj), [
            _amount_atom("WP_ROW", "期初余额 openingBalance", opening),
            _amount_atom("WP_ROW", "本期开票 currentIssued", issued),
            _amount_atom("WP_ROW", "本期承兑 currentAccepted", accepted),
        ]),
        ("closingAdjusted", _round2(closing_adj), [
            _amount_atom("WP_ROW", "期末未审数 closingUnadjusted", closing_unadj),
            _amount_atom("WP_ROW", "账项调整 aje", aje),
            _amount_atom("WP_ROW", "重分类调整 rje", rje),
        ]),
    ]
    if term > 0:  # 没有期限信息的行不记（0 天与「没填」无法区分，宁缺勿造）
        out.append(("termDays", term, [
            _atom("WP_ROW", "出票日 issueDate", row.get("issueDate")),
            _atom("WP_ROW", "到期日 dueDate", row.get("dueDate")),
        ]))
    return out


# ── F3-4 利息测算 ──────────────────────────────────────────────────────────────


def compute_f3_interest(row: Mapping[str, Any]) -> Computed:
    face = _num(row, "faceValue", "principal")
    rate = _num(row, "interestRate", "rate")
    book = _num(row, "bookInterest", "companyInterest")
    term = _term_days(row.get("issueDate"), row.get("dueDate"))
    # 🔴 ÷360（票据惯例），天数≤0 时退化为 面值 × 利率÷100（整年一期，前端同口径）
    payable = _round2(face * rate / 100 * term / 360) if term > 0 else _round2(face * rate / 100)
    variance = _round2(payable - book)
    return [
        ("termDays", term, [
            _atom("WP_ROW", "出票日 issueDate", row.get("issueDate")),
            _atom("WP_ROW", "到期日 dueDate", row.get("dueDate")),
        ]),
        ("payableInterest", payable, [
            _amount_atom("WP_ROW", "票面金额 faceValue", face),
            _amount_atom("WP_ROW", "票面利率(%) interestRate", rate),
            _amount_atom("WP_ROW", "期限天数 termDays", term),
        ]),
        ("variance", variance, [
            _amount_atom("WP_ROW", "应计利息 payableInterest", payable),
            _amount_atom("WP_ROW", "账面已计利息 bookInterest", book),
        ]),
    ]


# ── F3-5 逾期未付 ──────────────────────────────────────────────────────────────


def compute_f3_overdue(row: Mapping[str, Any]) -> Computed:
    face = _num(row, "faceValue")
    paid = _num(row, "postPaymentAmount")
    out: Computed = [("unpaidAmount", _round2(max(0.0, face - paid)), [
        _amount_atom("WP_ROW", "票面金额 faceValue", face),
        _amount_atom("WP_ROW", "期后已付 postPaymentAmount", paid),
    ])]
    term = _term_days(row.get("issueDate"), row.get("dueDate"))
    if term > 0:
        out.append(("termDays", term, [
            _atom("WP_ROW", "出票日 issueDate", row.get("issueDate")),
            _atom("WP_ROW", "到期日 dueDate", row.get("dueDate")),
        ]))
    return out


# ── 空白行判定（与前端 isBlank* 的数值 / 日期子集一致）──────────────────────────


def _is_blank_detail(row: Mapping[str, Any]) -> bool:
    return not (row.get("ticketNo") or row.get("drawer") or row.get("payee") or any(
        _num(row, *k) for k in (("openingBalance",), ("currentIssued", "increase", "currentIncrease"),
                                ("currentAccepted", "decrease", "currentDecrease"), ("aje",), ("rje",))))


def _is_blank_interest(row: Mapping[str, Any]) -> bool:
    return not (row.get("noteType") or row.get("ticketNo") or row.get("issueDate") or row.get("dueDate")
                or _num(row, "faceValue", "principal") or _num(row, "interestRate", "rate")
                or _num(row, "bookInterest", "companyInterest"))


def _is_blank_overdue(row: Mapping[str, Any]) -> bool:
    return not (row.get("noteType") or row.get("ticketNo") or row.get("drawer") or row.get("acceptor")
                or row.get("payee") or row.get("issueDate") or row.get("dueDate")
                or _num(row, "interestRate") or _num(row, "faceValue"))


# ── 对外入口 ───────────────────────────────────────────────────────────────────


def _rows(responses: Mapping[str, Any], item: str) -> list[Mapping[str, Any]]:
    raw = responses.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return []
    return [r for r in parsed if isinstance(r, Mapping)] if isinstance(parsed, list) else []


def records(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 F3 底稿检查表的来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    plan = (
        (DETAIL_ITEM, "F3-2 票据明细", "ticketNo", compute_f3_detail, _is_blank_detail),
        (INTEREST_ITEM, "F3-4 利息测算", "ticketNo", compute_f3_interest, _is_blank_interest),
        (OVERDUE_ITEM, "F3-5 逾期未付", "ticketNo", compute_f3_overdue, _is_blank_overdue),
    )
    for item, label, label_field, compute, blank in plan:
        for row in _rows(responses, item):
            # rowId == "subtotal" 是页面内存里的合计行（偶有被持久化），与 summary-total 同属合计
            if _is_summary_row(row) or row.get("rowId") == "subtotal" or blank(row):
                continue
            row_id = _row_id(row)
            if not row_id:
                continue  # 无主键 ⇒ 键不唯一，不记
            try:
                computed = compute(row)
            except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
                logger.debug("F3 检查表行重算失败 %s/%s: %s", item, row_id, exc)
                continue
            out.extend(_emit(wp_id, item, label, _row_label(row, label_field, row_id), row_id, computed))
    return out
