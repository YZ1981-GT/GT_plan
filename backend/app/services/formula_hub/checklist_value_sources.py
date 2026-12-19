"""检查表计算过程入值来源库 — 共享模块（循环参数化，spec checklist-value-provenance）。

检查表的派生值在前端全部是读时现算（recalcRow 不信任持久化值、派生字段不序列化），后端此前没有任何
来源记录 ⇒ 公式管理「数据链路 / 值来源」回答不了「检查表里 8,975.34 是怎么算出来的」。本模块按与前端
**同口径**（逐函数移植，见 design §1 现读结论）在关联刷新时重算派生值并组来源记录，键格式
``wp:{wp_id}:{检查表条目}:{rowId}:{field}``；落库复用 :func:`d2_value_sources.save`（identity
``wp_checklist:{wp_code}``），失败只记日志不影响关联写入（fail-open 同 D2）。

口径铁律（改这里前先看前端权威实现与对拍夹具）：

* D1-9 贴息：``discountDays = (到期日 − 贴现日) / 86400000``（**不取整**，可负；任一侧空/非法 → 0）、
  ``calculatedInterest = 票面 × 贴现率 × 天数 / 365``（🔴 ÷365，非 360）、
  ``difference = calculatedInterest − bookedInterest``；
* D1-15 ECL：``shouldProvision = balance × lossRate``（可负）、``difference = should − actual``（F=D−E）；
* D1-16 转回 / 核销：行级只记原始金额（差异是跨表比对，见 design §1.1）；
* D1-13 抽凭：例外率 = 例外金额 / 核查金额合计（合计 0 → 不记，宁缺勿造）；容差读
  ``D1-sampling-tolerable-rate``（默认 0.05）作 CROSS_SHEET 原子；
* D5-4：``remainingDays = ceil((到期日 − 计量日) / 86400000)``（🔴 **ceil**，与 D1-9 不同）、
  ``discountInterest = 票面 × 利率 × 天数 / 365``、``fairValue = 票面 − 贴现利息``；
  任一侧日期空/非法 → 天数按 0 处理，整条链仍记（前端 ``calcRemainingDays`` 空日期返 0、
  ``recalcFairValueRow`` 不跳过行，同 D1-9 缺日期口径）；
* D6-6：三分母口径（本期借方 / 本期贷方 / 期后结转分别用 D6-2 借方发生合计 / 贷方发生合计 / 期末审定合计），
  分母 ≤ 0 ⇒ 该方向不记。

派生值 round 2 位、比率 round 4 位；行缺字段 / 除零 ⇒ 该 field 不记（宁缺勿造）。合计行
（``rowType == 'summary'`` 或 ``rowId == 'summary-total'``）跳过。
"""
from __future__ import annotations

import json
import logging
import math
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.services.formula_hub.d2_value_sources import save as _d2_save
from app.services.formula_push.js_compat import parse_num
from app.services.formula_hub.value_provenance import wp_value_key

logger = logging.getLogger(__name__)

#: 与 d2_value_sources 同形：(value_key, value, inputs, label, rule)
Record = tuple[str, float, list[dict[str, Any]], str, str]

#: 派生金额 round 位数（与前端显示口径一致）
ROUND_AMOUNT = 2
#: 比率 round 位数
ROUND_RATE = 4

#: 检查表行 JSON 的合计行 rowId（D1-9 等 buildTotalRow）
_SUMMARY_ROW_ID = "summary-total"


# ── 行内日期差（与前端 ``new Date(s).getTime()`` 对齐） ─────────────────────────


def _parse_date_ms(value: Any) -> float | None:
    """``new Date(s).getTime()``：ISO 日期（YYYY-MM-DD 或带时间的 ISO 串）→ epoch ms；空 / 非法 → None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        # JS `new Date('YYYY-MM-DD')` 按 UTC 解析日期形式；带时间的 ISO 串按本地时区。
        # 这里统一按 UTC，日期形式（审计底稿的实际输入）与 JS 完全一致。
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    try:
        return dt.timestamp() * 1000
    except (OverflowError, OSError, ValueError):
        return None


def _date_diff_days(date_a: Any, date_b: Any) -> float | None:
    """``(date_a − date_b) / 86400000``；任一侧空 / 非法 → None（调用方据此不记该派生值）。可为负。"""
    a = _parse_date_ms(date_a)
    b = _parse_date_ms(date_b)
    if a is None or b is None:
        return None
    return (a - b) / 86400000.0


def _atom(kind: str, key: str, value: Any, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": str(key)[:500], "value": value, "source_ref": ref}


def _amount_atom(kind: str, key: str, value: float, ref: str | None = None) -> dict[str, Any]:
    return _atom(kind, key, round(float(value), ROUND_AMOUNT), ref)


# ── 规格与注册表 ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ChecklistSpec:
    """一张检查表的行级重算规格。

    * ``wp_code``：循环代号（"D1"），用于 prune 前缀与日志归因；
    * ``item``：``checklist_responses.item_id``（行 JSON 所在条目）；
    * ``label``：来源面板显示的表名；
    * ``row_label_field``：行显示名取自哪个字段（缺失时退回 rowId）；
    * ``compute``：``(row) -> [(field, value, inputs), …]``，口径见模块 docstring。
    """

    wp_code: str
    item: str
    label: str
    row_label_field: str
    compute: Callable[[Mapping[str, Any]], list[tuple[str, float, list[dict[str, Any]]]]]


def _row_inputs(ref: Callable[[str], str | None], field: str, key: str, value: Any) -> dict[str, Any]:
    """本表行内输入原子（kind=WP_ROW，source_ref 指向同表同格来源键 ⇒ 可逐级下钻）。"""
    return _amount_atom("WP_ROW", key, parse_num(value), ref(field))


def d1_interest_values(row: Mapping[str, Any]) -> tuple[float, float, float, float, float, float]:
    """D1-9 一行未取整的（票面, 贴现率, 账面利息, 天数, 应计利息, 差异）；行级记录与合计共用。"""
    face_value = parse_num(row.get("faceValue"))
    discount_rate = parse_num(row.get("discountRate"))
    booked = parse_num(row.get("bookedInterest"))
    days = _date_diff_days(row.get("maturityDate"), row.get("discountDate"))
    if days is None:
        days = 0.0  # 任一侧空/非法 → 0（前端 calcDiscountDays 同口径：整条链仍记，值为 0）
    calculated = face_value * discount_rate * days / 365.0  # 🔴 ÷365（oo-writeback-template-parity R2）
    return face_value, discount_rate, booked, days, calculated, calculated - booked


def _compute_d1_interest(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-9 贴息测算：``discountDays`` / ``calculatedInterest`` / ``difference``。

    权威实现 ``useD1FormulaEngine.calcDiscountDays`` / ``calcDiscountInterest`` / ``calcInterestDifference``
    （页面走 useD1InterestCheck.recalcRow）。天数不取整（可负）；票面或利率为 0 时利息与差异都是 0，仍记
    （那是「算了、结果是 0」而非算不出来）。
    """
    face_value, discount_rate, booked, days, calculated, difference = d1_interest_values(row)
    return [
        ("discountDays", round(days, ROUND_AMOUNT), [
            _atom("WP_ROW", "到期日", row.get("maturityDate")),
            _atom("WP_ROW", "贴现日", row.get("discountDate")),
        ]),
        ("calculatedInterest", round(calculated, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票面金额", face_value),
            _amount_atom("WP_ROW", "贴现率", discount_rate),
            _amount_atom("WP_ROW", "贴息天数", days),
        ]),
        ("difference", round(difference, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "应计贴现利息", calculated),
            _amount_atom("WP_ROW", "账面贴现利息", booked),
        ]),
    ]


def _compute_d1_ecl(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-15 ECL（单项 / 组合两键共用）：``shouldProvision`` / ``difference``。

    权威实现 ``useD1EclCalc.calculateShouldProvision`` / ``calculateDifference``（F=D−E，
    oo-writeback-template-parity R2 后方向已按模板改）。结果可负（balance 为负时）。
    """
    balance = parse_num(row.get("balance"))
    loss_rate = parse_num(row.get("lossRate"))
    actual = parse_num(row.get("actualProvision"))
    should = balance * loss_rate
    difference = should - actual
    return [
        ("shouldProvision", round(should, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "账面余额", balance),
            _amount_atom("WP_ROW", "预期损失率", loss_rate),
        ]),
        ("difference", round(difference, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "应计提", should),
            _amount_atom("WP_ROW", "期末坏账准备账面余额", actual),
        ]),
    ]


def _compute_d1_reversal(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-16 转回区：行级两个原始金额（E / F）。

    超原计提判定 ``isReversalExceedsProvision`` 与跨表差异都依赖对方表数据（D1-4 / ECL 合计），
    本层只记本表行内可得的值；跨表勾稽由 linkage 层的来源链展开。
    """
    amount = parse_num(row.get("reversalAmount"))
    prior = parse_num(row.get("priorProvisionAmount"))
    return [
        ("reversalAmount", round(amount, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "收回或转回金额", amount)]),
        ("priorProvisionAmount", round(prior, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "转回前累计已计提", prior)]),
    ]


def _compute_d1_writeoff(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-16 核销区：行级核销金额（C 列）。"""
    amount = parse_num(row.get("writeoffAmount"))
    return [
        ("writeoffAmount", round(amount, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "核销金额", amount)]),
    ]


# ── D1 检查表扩展 compute（2026-12-12：D1-5 / D1-7 / D1-12，spec 公式管理 E1/D1 缺口收口） ──


_LEGACY_MEMO_STATUS = {"已背书": "背书", "已贴现": "贴现", "到期": "到期承兑", "持有": "未到期"}


def _memo_status(raw: Any) -> str:
    """``useD1FormulaEngine.normalizeMemoStatus``：旧值换成模板值，其余原样（去首尾空白）。"""
    s = raw.strip() if isinstance(raw, str) else ""
    return _LEGACY_MEMO_STATUS.get(s, s)


def _memo_year(raw: Any) -> float:
    """``useD1FormulaEngine.memoYear``：日期 → 年份；空白 = 1900（Excel YEAR(0)）；认不出 = NaN。

    与前端 ``memoDateKey`` 同口径：先按 ``YYYY-M-D`` 数字解析（不经时区），失败再退日期解析。
    """
    s = raw.strip() if isinstance(raw, str) else ""
    if not s:
        return 1900.0
    import re as _re

    m = _re.match(r"^(\d{4})\D(\d{1,2})\D(\d{1,2})", s)
    if m:
        return float(m.group(1))
    ms = _parse_date_ms(s)
    if ms is None:
        return float("nan")
    from datetime import datetime as _dt

    return float(_dt.fromtimestamp(ms / 1000.0).year)


def _memo_date_key(raw: Any) -> float:
    """``useD1FormulaEngine.memoDateKey``：日期 → yyyymmdd 整数；空白 = 0；认不出 = NaN。"""
    s = raw.strip() if isinstance(raw, str) else ""
    if not s:
        return 0.0
    import re as _re

    m = _re.match(r"^(\d{4})\D(\d{1,2})\D(\d{1,2})", s)
    if m:
        return float(m.group(1)) * 10000 + float(m.group(2)) * 100 + float(m.group(3))
    ms = _parse_date_ms(s)
    if ms is None:
        return float("nan")
    from datetime import datetime as _dt

    d = _dt.fromtimestamp(ms / 1000.0)
    return float(d.year * 10000 + d.month * 100 + d.day)


def _compute_d1_memo_row(row: Mapping[str, Any], *, cutoff: str) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-7 备查簿核对行（Q~W 列，``D1-memo-rows`` bankRows + commercialRows 合并）。

    权威实现 ``useD1MemoReconciliation.deriveMemoRow`` → ``useD1FormulaEngine``：
    Q 年初余额（收到年 < 截止年 ⇒ 票面额）、R 本期收到 = 票面 − Q、S/T/U 按状态取票面额、
    V 年末余额 = Q+R−S−T−U、W 期末未到期背书贴现 = IF(到期<截止,0,IF(流转<到期,背书+贴现,0))。
    截止日期 ``D1-memo-cutoff-date`` 为空时 Q/W 与前端同口径按「空白」算（YEAR(空白)=1900、
    memoDateKey(空白)=0）——前端 cutoffDate 缺省就是空串，行为一致，不属「猜默认值」。
    """
    amount = parse_num(row.get("amount"))
    received = row.get("receivedDate")
    status = _memo_status(row.get("status"))
    opening = 0.0
    if isinstance(received, str) and received.strip():
        opening = amount if _memo_year(received) < _memo_year(cutoff) else 0.0
    current_received = amount - opening
    endorsed = amount if status == "背书" else 0.0
    matured = amount if status == "到期承兑" else 0.0
    discounted = amount if status == "贴现" else 0.0
    ending = opening + current_received - endorsed - matured - discounted
    maturity_key = _memo_date_key(row.get("maturityDate"))
    cutoff_key = _memo_date_key(cutoff)
    transfer_key = _memo_date_key(row.get("transferDate"))
    unexpired = 0.0
    if not (math.isnan(maturity_key) or math.isnan(cutoff_key) or math.isnan(transfer_key)):
        if maturity_key >= cutoff_key:
            unexpired = (endorsed + discounted) if transfer_key < maturity_key else 0.0
    return [
        ("beginningBalance", round(opening, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", amount),
            _atom("WP_ROW", "收到票据日期", received),
            _atom("WP_ROW", "截止日期", cutoff),
        ]),
        ("currentReceived", round(current_received, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", amount),
            _amount_atom("WP_ROW", "年初余额", opening),
        ]),
        ("currentEndorsed", round(endorsed, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", amount),
            _atom("WP_ROW", "票据状态", status),
        ]),
        ("currentMatured", round(matured, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", amount),
            _atom("WP_ROW", "票据状态", status),
        ]),
        ("currentDiscounted", round(discounted, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", amount),
            _atom("WP_ROW", "票据状态", status),
        ]),
        ("endingBalance", round(ending, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "年初余额", opening),
            _amount_atom("WP_ROW", "本期收到", current_received),
            _amount_atom("WP_ROW", "本期背书", endorsed),
            _amount_atom("WP_ROW", "本期到期承兑", matured),
            _amount_atom("WP_ROW", "本期贴现", discounted),
        ]),
        ("unexpiredEndorsedDiscounted", round(unexpired, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "本期背书", endorsed),
            _amount_atom("WP_ROW", "本期贴现", discounted),
            _atom("WP_ROW", "到期日", row.get("maturityDate")),
            _atom("WP_ROW", "流转日期", row.get("transferDate")),
            _atom("WP_ROW", "截止日期", cutoff),
        ]),
    ]


def _compute_d1_pledge(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D1-12 质押检查：行级票据金额 / 质押金额（``D1-pledge-rows``）。

    质押比例是聚合值且分母 = D1-1 净值期末审定合计（跨表，见 :func:`_aggregate_d1_pledge`）。
    """
    note_amount = parse_num(row.get("noteAmount"))
    pledge_amount = parse_num(row.get("pledgeAmount"))
    return [
        ("noteAmount", round(note_amount, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票据金额", note_amount)]),
        ("pledgeAmount", round(pledge_amount, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "质押金额", pledge_amount)]),
    ]


# ── E1 货币资金 compute（2026-12-12 扩展，spec 公式管理 E1/D1 缺口收口） ──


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


def _compute_d5_fair_value(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D5-4 公允价值测算：``remainingDays``（🔴 ceil）/ ``discountInterest`` / ``fairValue``。

    权威实现 ``useD5FormulaEngine.calcRemainingDays``（ceil）/ ``calcDiscountInterest``（÷365）/
    ``calcFairValue``（票面 − 贴现利息，K=J）。
    """
    face_value = parse_num(row.get("faceValue"))
    discount_rate = parse_num(row.get("discountRate"))
    raw_days = _date_diff_days(row.get("maturityDate"), row.get("measurementDate"))
    if raw_days is None:
        raw_days = 0.0  # 任一侧空/非法 → 0（前端 calcRemainingDays 同口径：整条链仍记，值为 0）
    days = math.ceil(raw_days)  # 🔴 D5-4 ceil，D1-9 不 ceil（ceil(0)=0）
    interest = face_value * discount_rate * days / 365.0
    fair_value = face_value - interest
    return [
        # 票面金额 / 贴现利率：本来就在行里，补记成值键供覆盖核对（oci-diff）与利率预警（rate-reasonability）取数
        ("faceValue", round(face_value, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票面金额", face_value),
        ]),
        ("discountRate", round(discount_rate, ROUND_RATE), [
            _amount_atom("WP_ROW", "贴现率", discount_rate),
        ]),
        ("remainingDays", round(float(days), ROUND_AMOUNT), [
            _atom("WP_ROW", "计量日", row.get("measurementDate")),
            _atom("WP_ROW", "到期日", row.get("maturityDate")),
        ]),
        ("discountInterest", round(interest, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票面金额", face_value),
            _amount_atom("WP_ROW", "贴现率", discount_rate),
            _amount_atom("WP_ROW", "剩余天数", days),
        ]),
        ("fairValue", round(fair_value, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "票面金额", face_value),
            _amount_atom("WP_ROW", "贴现利息", interest),
        ]),
    ]


# ── D2 检查表行级 compute（spec checklist-value-provenance 续：D2/D4/D7 扩展） ──


def _compute_d2_ecl_single(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D2-9 单项 ECL：``shouldProvision`` / ``difference``。

    权威实现 ``useD2Ecl.recalcSingleRow`` = ``calculateProvision``（余额 × 损失率）+
    ``calculateDifference``（**should − actual**，oo-writeback-template-parity R1 后方向 D−E，
    与 D1-15 同口径但参数名不同：auditedBalance/expectedLossRate/actualBalance）。
    """
    balance = parse_num(row.get("auditedBalance"))
    loss_rate = parse_num(row.get("expectedLossRate"))
    actual = parse_num(row.get("actualBalance"))
    should = balance * loss_rate
    difference = should - actual
    return [
        ("shouldProvision", round(should, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "审定余额", balance),
            _amount_atom("WP_ROW", "预期信用损失率", loss_rate),
        ]),
        ("difference", round(difference, ROUND_AMOUNT), [
            _amount_atom("WP_ROW", "应计提", should),
            _amount_atom("WP_ROW", "实际账面余额", actual),
        ]),
    ]


def _compute_d2_migration(row: Mapping[str, Any], *, subsequent: list[float]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D2-10 迁徙率矩阵行：``avgRate`` / ``expectedLossRate``（由聚合器注入后续行均值）。

    权威实现 ``useD2Ecl.recalcMigrationRow``：avgRate = 三年迁徙率中 **>0 者**的算术平均（全 0 → 0）；
    expectedLossRate = 本行 avgRate × 后续各行 avgRate 连乘（``calculateExpectedLossRate``）。
    """
    rates = [r for r in (parse_num(row.get("year1Rate")), parse_num(row.get("year2Rate")),
                         parse_num(row.get("year3Rate"))) if r > 0]
    avg_rate = sum(rates) / len(rates) if rates else 0.0
    elr = 1.0
    for r in [avg_rate, *subsequent]:
        elr *= r
    return [
        ("avgRate", round(avg_rate, ROUND_RATE), [
            _amount_atom("WP_ROW", "第1年迁徙率", parse_num(row.get("year1Rate"))),
            _amount_atom("WP_ROW", "第2年迁徙率", parse_num(row.get("year2Rate"))),
            _amount_atom("WP_ROW", "第3年迁徙率", parse_num(row.get("year3Rate"))),
        ]),
        ("expectedLossRate", round(elr, ROUND_RATE), [
            _amount_atom("WP_ROW", "本行平均迁徙率", avg_rate),
            _atom("HINT", "后续行平均迁徙率连乘", len(subsequent), None),
        ]),
    ]


def _compute_d4_discount_rate(row: Mapping[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D4-19 销售折扣与折让：``discountRate``。

    权威实现 ``useD4FormulaEngine.calcDiscountRate``（宿主 ``D4TabDiscount.calcRate`` 走引擎单源）：
    收入额 ≤ 0 或折扣额 ≤ 0 → 0（不造负比例/除零），否则 折扣额 / 收入额。
    """
    revenue = parse_num(row.get("revenueAmount"))
    discount = parse_num(row.get("discountAmount"))
    rate = discount / revenue if (revenue > 0 and discount > 0) else 0.0
    return [
        ("discountRate", round(rate, ROUND_RATE), [
            _amount_atom("WP_ROW", "折扣额", discount),
            _amount_atom("WP_ROW", "收入额", revenue),
        ]),
    ]


def _compute_d4_cutoff_days(row: Mapping[str, Any], *, cutoff_date: str | None) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """D4-17 / D4-18 截止测试：``crossPeriodDays``（仅日期齐备且有截止日时记）。

    权威实现 ``useD4FormulaEngine.calcCrossPeriodDays`` = |凭证日期 − 参考（发货）日期| 天数（四舍五入，
    无效日期 → 0）。🔴 截止日 ``cutoffDate`` 是宿主本地 ref（D4TabCutoffForward L68 默认 ``2025-12-31``）
    **不落 checklist_responses** ⇒ 拿不到真实截止日时整条不记（宁缺勿造，不按默认值猜）。
    跨期布尔 ``isCutoff`` 同理由宿主 recalcAll 时才写、且依赖截止日，不在本层重算。
    """
    if not cutoff_date:
        return []
    voucher_date = row.get("voucherDate")
    delivery_date = row.get("deliveryDate")
    a = _parse_date_ms(voucher_date)
    b = _parse_date_ms(delivery_date)
    if a is None or b is None:
        return []
    days = round(abs(a - b) / 86400000.0)
    return [
        ("crossPeriodDays", float(days), [
            _atom("WP_ROW", "凭证日期", voucher_date),
            _atom("WP_ROW", "发货/参考日期", delivery_date),
        ]),
    ]


#: 逐行重算的规格表（按循环分组）。聚合型（D1-13 例外率、D6-6 检查比例、D2/D4/D7 汇总）在 :func:`records` 里单独处理。
SPECS: dict[str, list[ChecklistSpec]] = {
    "D1": [
        ChecklistSpec("D1", "D1-interest-rows", "D1-9 贴息测算", "noteType", _compute_d1_interest),
        ChecklistSpec("D1", "D1-ecl-individual-rows", "D1-15 ECL 单项", "debtor", _compute_d1_ecl),
        ChecklistSpec("D1", "D1-ecl-portfolio-rows", "D1-15 ECL 组合", "debtor", _compute_d1_ecl),
        ChecklistSpec("D1", "D1-writeoff-reversal-rows", "D1-16 转回核销 · 转回", "unitName", _compute_d1_reversal),
        ChecklistSpec("D1", "D1-writeoff-writeoff-rows", "D1-16 转回核销 · 核销", "unitName", _compute_d1_writeoff),
        ChecklistSpec("D1", "D1-pledge-rows", "D1-12 质押检查", "drawer", _compute_d1_pledge),
        # D1-memo-rows 是 {bankRows, commercialRows} 对象形状（非裸数组）、D1-entry-rows 要先按前端
        # migrateLegacyRow 迁移旧行 ⇒ 都不走通用逐行 spec，见 checklist_aggregates._aggregate_d1_memo /
        # _aggregate_d1_entry_balance（records() 按循环分派）。
    ],
    "D2": [
        ChecklistSpec("D2", "D2-ecl-single-rows", "D2-9 ECL 单项计提", "debtorName", _compute_d2_ecl_single),
        # D2-ecl-migration-matrix / D2-pledge-rows / D2-factoring-rows / D2-vc-*-rows 是聚合或
        # 跨表依赖型，见 _aggregate_d2_* 系列（records() 里按循环分派）。
    ],
    "D4": [
        ChecklistSpec("D4", "D4-19-rows", "D4-19 销售折扣与折让", "customerName", _compute_d4_discount_rate),
        # D4-14 穿行测试覆盖率 / D4-17、D4-18 截止天数是聚合或需宿主截止日，见 _aggregate_d4_*。
    ],
    "D3": [],  # D3 检查表层缺口走伴生模块 d3_checklist_records（D3-3 / D3-4 / D3-6 / D3-7，
               # spec d3-value-coverage-and-crosscheck 任务 2）。逐行 spec 为空 ⇒ 不走通用分派。
    "D5": [
        ChecklistSpec("D5", "D5-4-rows", "D5-4 公允价值测算", "itemName", _compute_d5_fair_value),
    ],
    "D6": [],  # D6-6 检查比例是聚合值，见 _aggregate_d6_ratio
    "D7": [],  # D7-3 借贷平衡 / D7-7 异常率是聚合值，见 _aggregate_d7_*
    # E1 货币资金：检查表逐行派生值入值来源（2026-12-13）。只记页面真实算出并显示的值：E1-6 页面只有
    # 逐行分类合计、没有表级合计 / 全表平衡判定 ⇒ 不记表级聚合（宁缺勿造）。挂钩见 linkage_e1。
    "E1": [
        ChecklistSpec("E1", "E1-cash-detail-rows", "E1-2 现金明细", "currency", _compute_e1_cash_detail),
        ChecklistSpec("E1", "E1-reconciliation-rows", "E1-6 银行存款余额调节", "accountNo", _compute_e1_reconciliation),
    ],
}



from app.services.formula_hub.checklist_aggregates import (  # noqa: E402 —— 伴生模块（行数门禁拆分）
    _aggregate_d1_entry_balance,
    _aggregate_d1_memo,
    _aggregate_d1_pledge,
    _aggregate_d2_factoring,
    _aggregate_d2_migration,
    _aggregate_d2_pledge,
    _aggregate_d2_voucher_summary,
    _aggregate_d4_adjustment_balance,
    _aggregate_d4_walkthrough,
    _aggregate_d6_ratio,
    _aggregate_d7_adjustment_balance,
    _aggregate_d7_voucher_summary,
    _d4_cutoff_date,
    _emit,
    _field_label,
    _is_summary_row,
    _row_id,
    _row_label,
    _row_records,
    _rows_of,
    _scalar_mapping,
    _scalar_of,
)


def records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]], wp_code: str,
            coverage_denominator: float | None = None,
            pledge_denominator: float | None = None) -> list[Record]:
    """组一张底稿检查表的来源记录（逐行 + 聚合）；没有对应规格或没有数据 ⇒ []。

    ``responses`` = ``{item_id: ChecklistResponse}``（linkage 手里已有的那份，不新增查询）。
    ``coverage_denominator`` = D2-7 覆盖率分母（试算表 1122 本期借方发生额），由
    :func:`save_and_prune` 查 TB 后传入；``None`` ⇒ 不记覆盖率（宁缺勿造）。
    ``pledge_denominator`` = D2-12 质押比例分母（值来源库 D2-1 原值合计期末审定，任务 5.1 第二级回退），
    同由 :func:`save_and_prune` 查好后传入；``None`` ⇒ 质押比例不记（宁缺勿造）。
    """
    out: list[Record] = []
    for spec in SPECS.get(wp_code, ()):
        row_id_cache: dict[str, str] = {}
        for row in _rows_of(responses, spec.item):
            if _is_summary_row(row):
                continue
            row_id = _row_id(row)
            if not row_id:
                continue  # 无主键 ⇒ 键不唯一，不记
            out.extend(_row_records(wp_id, spec, row, row_id, _row_label(row, spec.row_label_field, row_id)))
    if wp_code == "D1":
        from app.services.formula_hub.checklist_d1_sampling import _aggregate_d1_sampling  # 伴生模块（行数门禁拆分），反向依赖本模块

        out.extend(_aggregate_d1_sampling(wp_id, responses))
        out.extend(_aggregate_d1_entry_balance(wp_id, responses))
        out.extend(_aggregate_d1_memo(wp_id, responses))
        out.extend(_aggregate_d1_pledge(wp_id, responses))
        from app.services.formula_hub.checklist_d1_totals import d1_total_records  # 伴生模块，反向依赖本模块

        out.extend(d1_total_records(wp_id, responses))
    elif wp_code == "D2":
        out.extend(_aggregate_d2_migration(wp_id, responses))
        out.extend(_aggregate_d2_pledge(wp_id, responses, pledge_denominator))
        out.extend(_aggregate_d2_factoring(wp_id, responses))
        out.extend(_aggregate_d2_voucher_summary(wp_id, responses, coverage_denominator))
    elif wp_code == "D3":
        # 伴生模块反向依赖本模块，懒加载防环（同 F 循环写法）
        from app.services.formula_hub.d3_checklist_records import records as d3_records

        out.extend(d3_records(wp_id, responses))
    elif wp_code == "D4":
        out.extend(_aggregate_d4_adjustment_balance(wp_id, responses))
        out.extend(_aggregate_d4_walkthrough(wp_id, responses))
        from app.services.formula_hub.d4_row_values import records as d4_row_records  # 伴生模块（行数门禁拆分），反向依赖本模块

        out.extend(d4_row_records(wp_id, responses))
        for item in ("D4-17-rows", "D4-18-rows"):
            for row in _rows_of(responses, item):
                row_id = _row_id(row)
                if not row_id or _is_summary_row(row):
                    continue
                out.extend(_emit(wp_id, item, f"{item.removesuffix('-rows')} 截止测试",
                                 _row_label(row, "voucherNo", row_id), row_id,
                                 _compute_d4_cutoff_days(row, cutoff_date=_d4_cutoff_date(responses, item))))
    elif wp_code == "D5":
        from app.services.formula_hub.checklist_d5_details import records as d5_details  # 伴生模块（行数门禁），反向依赖本模块

        out.extend(d5_details(wp_id, responses))
    elif wp_code == "D6":
        out.extend(_aggregate_d6_ratio(wp_id, responses))
        from app.services.formula_hub.checklist_d6_details import records as d6_details  # 伴生模块（行数门禁拆分），反向依赖本模块

        out.extend(d6_details(wp_id, responses))
    elif wp_code == "D7":
        out.extend(_aggregate_d7_adjustment_balance(wp_id, responses))
        out.extend(_aggregate_d7_voucher_summary(wp_id, responses))
        from app.services.formula_hub.checklist_d7_details import records as d7_details  # 伴生模块（行数门禁），反向依赖本模块

        out.extend(d7_details(wp_id, responses))
    elif wp_code.startswith("F"):
        # F 循环（F2 / F3 …）按注册表分派；未登记的循环返回 []。懒加载：伴生模块反向依赖本模块
        from app.services.formula_hub.f_cycle_registry import records_for

        out.extend(records_for(wp_code, wp_id, responses))
    elif wp_code in ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10",
                     "N1", "N2", "N3", "N4", "N5"):
        # M/N 循环审定表锚点标量（spec m-n-cycle-formula-second-tier-closure 波次 2）按注册表分派；
        # 行清单 / entries / disclosure JSON 整类不做（KEYS_FINAL 终裁），N3 走 conclusion 列
        from app.services.formula_hub.mn_cycle_registry import records_for

        out.extend(records_for(wp_code, wp_id, responses))
    elif wp_code in ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"):
        # L 循环审定表锚点标量（spec l-cycle-formula-second-tier-closure 波次 2）按注册表分派；
        # 行清单键真库全空不做行同步（KEYS_FINAL 终裁）
        from app.services.formula_hub.l_cycle_registry import records_for

        out.extend(records_for(wp_code, wp_id, responses))
    elif wp_code in ("J1", "J2", "K1", "K2", "K3", "K4", "K5", "K6", "K7",
                     "K8", "K9", "K10", "K11", "K12", "K13"):
        # J/K 循环审定表锚点标量（spec jk-cycle-formula-second-tier-closure 波次 2）按注册表分派；
        # 行清单不派生（PATHS 终裁）、K2 逐行动态键 K2-1-r-{randomId}-* 不登记、J3 不适用
        from app.services.formula_hub.jk_cycle_registry import records_for
        out.extend(records_for(wp_code, wp_id, responses))
    elif wp_code in ("G2", "G3", "G4", "G5", "G8", "G9", "G10", "G11"):
        # G 循环审定结论键（spec g-cycle-formula-second-tier-closure 波次 3）按注册表分派；
        # 🔴 G1/G6 有意不登记（AUDITED_SOURCES 裁决 Unavailable，键从未写入）；行清单/披露键不做（ROI B2/B1）
        from app.services.formula_hub.g_cycle_registry import records_for

        out.extend(records_for(wp_code, wp_id, responses))
    return out


#: 本记录器拥有的键前缀（挂进各 linkage 的 prune 前缀表，见 design §2.2）
def prune_prefixes(wp_id: Any, wp_code: str) -> list[str]:
    """``wp:{底稿}:{检查表条目}:`` 前缀（含聚合型条目）；linkage 用它清掉本次不再产生的旧键。"""
    items = [spec.item for spec in SPECS.get(wp_code, ())]
    if wp_code == "D1":
        items.extend(["D1-sampling-vouching-rows", "D1-entry-rows", "D1-memo-rows",
                      "D1-ecl-total", "D1-writeoff-total", "D1-endorse-total", "D1-inventory-rows", "D1-rp-rows"])
    elif wp_code == "D2":
        items.extend(["D2-ecl-migration-matrix", "D2-pledge-rows", "D2-factoring-rows",
                      "D2-vc-current-rows", "D2-vc-post-rows"])
    elif wp_code == "D3":
        from app.services.formula_hub.d3_checklist_records import prune_items

        items.extend(prune_items())
    elif wp_code == "D4":
        from app.services.formula_hub.d4_row_values import prune_items as d4_row_prune_items

        items.extend(["D4-4-rows", "D4-14-transactions", "D4-17-rows", "D4-18-rows"])
        items.extend(d4_row_prune_items())
    elif wp_code == "D6":
        from app.services.formula_hub.checklist_d6_details import prune_items as d6_prune_items

        items.extend(["D6-6-block1-rows", "D6-6-block2-rows"])
        items.extend(d6_prune_items())
    elif wp_code == "D7":
        items.extend(["D7-3-rows", "D7-7-period-rows", "D7-7-post-rows",
                      "D7-4-debit-rows", "D7-4-credit-rows", "D7-4-concentration", "D7-5-rows"])
    elif wp_code.startswith("F"):
        from app.services.formula_hub.f_cycle_registry import prune_items_for

        items.extend(prune_items_for(wp_code))
    elif wp_code in ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10",
                     "N1", "N2", "N3", "N4", "N5"):
        # M/N 循环审定表锚点条目（spec m-n-cycle-formula-second-tier-closure 波次 2）
        from app.services.formula_hub.mn_cycle_registry import prune_items_for

        items.extend(prune_items_for(wp_code))
    elif wp_code in ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"):
        # L 循环审定表锚点条目（🔴 L6 是双前缀键 L6-L6-1-total-audited，不得想当然写 L6-L6-1-tb-amount）
        from app.services.formula_hub.l_cycle_registry import prune_items_for

        items.extend(prune_items_for(wp_code))
    elif wp_code in ("J1", "J2", "K1", "K2", "K3", "K4", "K5", "K6", "K7",
                     "K8", "K9", "K10", "K11", "K12", "K13"):
        # J/K 循环审定表锚点条目（spec jk-cycle-formula-second-tier-closure 波次 2）；
        # 🔴 不含 K7-1-audited-total（推送读侧声明，写入方跳过、prune 不含）与 K2 动态行键
        from app.services.formula_hub.jk_cycle_registry import prune_items_for
        items.extend(prune_items_for(wp_code))
    elif wp_code in ("G2", "G3", "G4", "G5", "G8", "G9", "G10", "G11"):
        # G 循环审定结论键条目（spec g-cycle-formula-second-tier-closure 波次 3）；
        # 🔴 G1/G6 不登记（Unavailable）、G{c}-1-tb-amount 推送快照不 prune（B3，非本记录器所有）
        from app.services.formula_hub.g_cycle_registry import prune_items_for

        items.extend(prune_items_for(wp_code))
    return [f"wp:{wp_id}:{item}:" for item in dict.fromkeys(items)]


async def save(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, records: list[Record],
               triggered_by: uuid.UUID | None, wp_code: str) -> int:
    """落库：复用 :func:`d2_value_sources.save`，定义身份改 ``wp_checklist:{wp_code}``。

    失败只记日志（fail-open，来源记录不影响关联写入）。
    """
    return await _d2_save(
        db, project_id, year, wp_id, records, triggered_by,
        wp_code=wp_code, source_id=f"wp_checklist:{wp_code}",
    )


async def save_and_prune(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID,
                         responses: Mapping[str, Mapping[str, Any]], triggered_by: uuid.UUID | None,
                         wp_code: str) -> int:
    """组记录 → 落库 → 清掉本底稿检查表条目下本次不再产生的旧键（供各 linkage 一行接入）。

    落库与清理各自 fail-open；返回本次写入条数（0 表示无记录或写入失败）。
    D2 额外查试算表 1122 本期借方发生额作覆盖率分母（:func:`records` 是纯函数拿不到 db）。
    """
    coverage_denominator = None
    pledge_denominator = None
    if wp_code == "D2":
        coverage_denominator = await _d2_coverage_denominator(db, project_id, year)
        pledge_denominator = await _d2_pledge_denominator(db, project_id, year, wp_id)
    recs = records(wp_id, responses, wp_code, coverage_denominator=coverage_denominator,
                   pledge_denominator=pledge_denominator)
    if recs:
        await save(db, project_id, year, wp_id, recs, triggered_by, wp_code)
    await prune_stale(db, project_id, year, wp_id, {r[0] for r in recs}, wp_code)
    return len(recs)


async def _d2_coverage_denominator(db, project_id: uuid.UUID, year: int) -> float | None:
    """D2-7 覆盖率分母：试算表 1122 本期借方发生额（余额表叶子汇总，同前端 ``tbSumUnder``）。

    查不到 / 无 1122 映射 ⇒ ``None``（不记覆盖率，宁缺勿造）。
    🔴 必须在 :func:`save_and_prune` 的**任何写入之前**调用（link_d2 已是最后一步）：
    ``aggregate_period_movement`` 走 ``get_active_filter`` 的 fail-open 路径，缺表环境下会
    ``db.rollback()`` 把整个事务（含本次关联已写入的检查表条目与来源记录）静默回滚。
    """
    from app.services.tb_balance_rollup import aggregate_period_movement

    try:
        # strict=True：缺表环境下不让 get_active_filter 的 fail-open db.rollback() 把本事务
        # 已写入的检查表条目 / 来源记录静默撤销（test_d2_detail_seed 实踩）；失败走下面 except。
        movement = await aggregate_period_movement(db, project_id, year, ["1122"], strict=True)
    except Exception as exc:  # noqa: BLE001 —— 分母查不到不影响其余检查表记录
        logger.warning("D2-7 覆盖率分母（TB 1122 本期借方）查询失败: %s", exc)
        return None
    debit, _credit = movement.get("1122", (0.0, 0.0))
    return float(debit) if debit is not None else None


async def _d2_pledge_denominator(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID) -> float | None:
    """D2-12 质押比例分母：值来源库里 D2-1 原值合计期末审定（``D2-adj:total:current-aud``）。

    spec d-cycle-formula-second-tier-closure 任务 5.1：前端回退链第二级是宿主注入的 crossSheet
    审定合计（= 同一审定模型的 ``total.current``），后端等价物就是 linkage 已写入的这个值来源键。
    查不到 / 无记录 ⇒ ``None``（比例不记，宁缺勿造）。同覆盖率分母：须在写入之前调用、失败不影响其余记录。
    """
    from app.services.formula_hub.value_provenance import _existing
    from app.services.formula_push.js_compat import parse_num

    key = wp_value_key(wp_id, "D2-adj", "total", "current-aud")
    try:
        stored = (await _existing(db, project_id, year, [key])).get(key)
    except Exception as exc:  # noqa: BLE001 —— 分母查不到不影响其余检查表记录
        logger.warning("D2-12 质押比例分母（D2-1 原值合计期末审定）查询失败: %s", exc)
        return None
    if stored is None:
        return None
    value = parse_num(stored)
    return float(value) if value else None


async def prune_stale(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, keep: set[str],
                      wp_code: str) -> int:
    """删掉检查表条目（:func:`prune_prefixes`）下本次不再产生的来源键；失败只记日志。"""
    from app.services.formula_hub.value_provenance import prune_wp_values

    try:
        async with db.begin_nested():
            return await prune_wp_values(db, project_id, year, prune_prefixes(wp_id, wp_code), keep)
    except Exception as exc:  # noqa: BLE001 —— 来源清理失败不影响关联写入
        logger.warning("%s 检查表来源清理失败: %s", wp_code, exc)
        return 0
