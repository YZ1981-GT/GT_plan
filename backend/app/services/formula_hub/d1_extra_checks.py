"""D1 明细 / 检查表的后端同口径计算与勾稽（2026-12-15，公式中心「只在页面算」条目补后端值）。

页面实现逐函数对照（口径写在各函数说明里）；纯函数，输入是 checklist 快照 ``{条目: {remark, conclusion}}``。

* 值的计算（:func:`inventory_total` / :func:`related_party_row` / :func:`memo_pledged_amount` …）同时供
  :mod:`checklist_d1_details`（值来源记录）与本模块的勾稽使用，一处实现；
* :func:`extra_checks` 接在 ``d1_disclosure_extract.subject_checks`` 之后（``warn=False``：只进运行记录与公式中心，
  不新增推送告警）；两侧缺一无从比较的项不产出（同 ``disclosure_checks``）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import linkage_d1 as m
from app.services.formula_push.js_compat import parse_num
from app.services._decimal_helpers import round_cents

CUST_ITEM = "D1-cust-rows"
INVENTORY_ITEM = "D1-inventory-rows"
RP_ITEM = "D1-rp-rows"
PLEDGE_ITEM = "D1-pledge-rows"
MEMO_ITEM = "D1-memo-rows"
REVERSAL_ITEM = "D1-writeoff-reversal-rows"
ECL_ITEMS = ("D1-ecl-portfolio-rows", "D1-ecl-individual-rows")  # calculateGrandTotal(组合, 单项) 的相加次序

CHECK_CUSTOMER_VS_CATEGORY = "d1.customer_vs_category"
CHECK_INVENTORY = "d1.inventory_vs_book"
CHECK_RELATED_PARTY = "d1.related_party_vs_adjudication"
CHECK_PLEDGE_MEMO = "d1.pledge_vs_memo"
CHECK_ECL_ACTUAL = "d1.ecl_actual_vs_d1_4"
CHECK_REVERSAL_EXCEEDS = "d1.reversal_exceeds_provision"

#: ``d1DetailCrossChecks.D1_ADJ_AMOUNT_TOLERANCE`` / ``d1_4ProvisionCheck`` 的 |差异| > 0.005
_TOL = 0.005


def rows_of(responses: m.Responses, item: str) -> list[dict[str, Any]]:
    return [r for r in m._json_array(responses, item) if isinstance(r, dict)]


def _sum(values) -> float:
    total = 0.0
    for v in values:  # reduce：从 0 起依次相加（浮点次序与页面一致）
        total = total + v
    return total


def cross_num(value: Any) -> float:
    """``d1DetailCrossChecks.num``：数取有限值；其余去逗号、去首尾空白后按 ``Number`` 解析，非有限 ⇒ 0。"""
    return m._n(value)


def _cents(value: float) -> float:
    """``roundCents(x)``（按分取整，与 ``checkRow.diff`` 同式，见 :func:`round_cents`）。"""
    return round_cents(value)


# ── D1-3 按客户明细（useD1DetailCustomer.recalcRow） ───────────────────────────────


def customer_row(raw: Mapping[str, Any]) -> dict[str, float]:
    """期初审定 = 期初未审 + AJE + RJE；期末余额 = 期初未审 + 本期增加 − 本期减少；期末未审 = 期末余额 + 重分类；
    期末审定 = 期末未审 + AJE + RJE（模板 J = D + H − I，以期初**未审**起算）。"""
    prior = m._n(raw.get("priorUnadjusted"))
    balance = prior + m._n(raw.get("currentIncrease")) - m._n(raw.get("currentDecrease"))
    unadjusted = balance + m._n(raw.get("reclassification"))
    return {
        "priorUnadjusted": prior, "priorAje": m._n(raw.get("priorAje")), "priorRje": m._n(raw.get("priorRje")),
        "priorAudited": prior + m._n(raw.get("priorAje")) + m._n(raw.get("priorRje")),
        "currentIncrease": m._n(raw.get("currentIncrease")), "currentDecrease": m._n(raw.get("currentDecrease")),
        "currentBalance": balance, "reclassification": m._n(raw.get("reclassification")),
        "currentUnadjusted": unadjusted, "currentAje": m._n(raw.get("currentAje")),
        "currentRje": m._n(raw.get("currentRje")),
        "currentAudited": unadjusted + m._n(raw.get("currentAje")) + m._n(raw.get("currentRje")),
    }


def category_grand_total(responses: m.Responses) -> dict[str, Any]:
    """``readD1CategoryGrandTotal``：本期增加 / 本期减少按 D1-2 全部行求和，期初 / 期末审定按种类金额求和。"""
    rows = m._json_array(responses, m.CAT_ROWS_KEY)
    amounts = list(m.read_category_amounts(responses).values())
    return {
        "increase": _sum(cross_num(m._get(r, "currentIncrease")) for r in rows),
        "decrease": _sum(cross_num(m._get(r, "currentDecrease")) for r in rows),
        "priorAudited": _sum(a["priorAudited"] for a in amounts),
        "currentAudited": _sum(a["currentAudited"] for a in amounts),
        "hasData": len(rows) > 0,
    }


# ── D1-10 监盘 / D1-11 关联方（useD1InventoryCount / useD1RelatedPartyCheck） ──────────────


def inventory_total(rows: list[Mapping[str, Any]]) -> float:
    """``sumAmount = sumColumn(rows, 'amount')``（行内 ``parseNum`` = ``Number``，非有限 ⇒ 0）。"""
    return _sum(parse_num(r.get("amount")) for r in rows)


RP_COLUMNS = ("openingBalance", "debitOccurrence", "creditOccurrence", "closingBalance", "badDebtProvision",
              "bookValue", "postHonored")


def related_party_row(raw: Mapping[str, Any]) -> dict[str, float]:
    """``deserializeRow``：期末余额 F = C + D − E（``computeClosingBalance``），账面价值 H = F − G（``computeBookValue``）。"""
    opening, debit, credit = (parse_num(raw.get(k)) for k in ("openingBalance", "debitOccurrence", "creditOccurrence"))
    closing = opening + debit - credit
    bad = parse_num(raw.get("badDebtProvision"))
    return {"openingBalance": opening, "debitOccurrence": debit, "creditOccurrence": credit, "closingBalance": closing,
            "badDebtProvision": bad, "bookValue": closing - bad, "postHonored": parse_num(raw.get("postHonored"))}


def related_party_totals(rows: list[Mapping[str, Any]]) -> dict[str, float]:
    """``summaryRow``：七列各自 Σ（行先按公式重算）。"""
    computed = [related_party_row(r) for r in rows]
    return {k: _sum(c[k] for c in computed) for k in RP_COLUMNS}


# ── D1-12 ↔ D1-7、D1-15、D1-16 ──────────────────────────────────────────────────


def memo_pledged_amount(responses: m.Responses) -> float | None:
    """``readD1MemoPledgedAmount``：备查簿各分组里非合计行、「是否质押 = 是」的票据金额合计；没有备查簿对象 ⇒ None。"""
    import json

    raw = (responses.get(MEMO_ITEM) or {}).get("remark")
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else None
    except (TypeError, ValueError):
        parsed = None
    if not isinstance(parsed, dict):
        return None
    total = 0.0
    for bucket in parsed.values():
        if not isinstance(bucket, list):
            continue
        for r in bucket:
            if isinstance(r, dict) and r.get("rowType") != "summary" and m._js_str(r.get("isPledged")).strip() == "是":
                total = total + cross_num(r.get("amount"))
    return total


def ecl_actual_total(responses: m.Responses) -> float | None:
    """④期末坏账准备账面余额合计 = 组合合计 + 单项合计（``calculateGrandTotal``）；两张表都没有行 ⇒ None。"""
    sums, present = [], False
    for item in ECL_ITEMS:
        rows = rows_of(responses, item)
        present = present or bool(rows)
        sums.append(_sum(parse_num(r.get("actualProvision")) for r in rows))
    return sums[0] + sums[1] if present else None


def d14_rows_for_match(responses: m.Responses, item: str) -> list[tuple[str, str, float]]:
    """``parseD1_4Rows``：``[(行名（去首尾空白）, 行 id, 期末审定)]``，行名为空的不参与匹配。"""
    out = []
    for r in rows_of(responses, item):
        label = m._js_str(r.get("label")).strip()
        if label:
            out.append((label, m._js_str(r.get("rowId")).strip(), m.bad_debt_row_amounts(r)["currentAudited"]))
    return out


def find_d14_match(d14: list[tuple[str, str, float]], debtor: Any) -> tuple[str, str, float] | None:
    """``findD1_4Match``：债务人名去首尾空白、不区分大小写，与 D1-4 行名全等的第一行。"""
    target = m._js_str(debtor).strip().lower()
    return next((row for row in d14 if row[0].lower() == target), None) if target else None


def reversal_exceeding(rows: list[Mapping[str, Any]]) -> list[str]:
    """``isReversalExceedsProvision``（逐行）：转回金额 > 0 且 > 转回前累计已计提的行名。"""
    out = []
    for r in rows:
        amount, prior = parse_num(r.get("reversalAmount")), parse_num(r.get("priorProvisionAmount"))
        if amount > 0 and amount > prior:
            out.append(m._js_str(r.get("unitName")).strip() or "未命名行")
    return out


# ── 勾稽 ─────────────────────────────────────────────────────────────────────────


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    from app.services.formula_hub.d1_disclosure_extract import _quiet as quiet

    return quiet(check_id, ok, diff, message)


def _verdict(ok: bool) -> str:
    return "一致" if ok else "不一致"


def _customer_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-3 合计 − D1-2 合计（期初审定、期末审定两侧，``d1CustomerVsCategoryChecks``）；两张表缺一不产出。

    两侧都在半分以内才算一致；差额取第一个对不上的一侧（先期末后期初），都对得上取期末差额。
    """
    cust = rows_of(responses, CUST_ITEM)
    cat = category_grand_total(responses)
    if not cust or not cat["hasData"]:
        return None
    rows = [customer_row(r) for r in cust]
    sides = []
    for col, label in (("currentAudited", "期末审定"), ("priorAudited", "期初审定")):
        detail, reference = _sum(r[col] for r in rows), cat[col]
        sides.append((label, detail, reference, detail - reference))
    bad = [s for s in sides if abs(s[3]) > _TOL]
    pick = bad[0] if bad else sides[0]
    text = "；".join(f"{label} D1-3 {d:,.2f} / D1-2 {r:,.2f}" for label, d, r, _ in sides)
    return _quiet(CHECK_CUSTOMER_VS_CATEGORY, not bad, _cents(pick[3]), f"D1-3 合计与 D1-2 合计{_verdict(not bad)}（{text}）")


def _book_balance(responses: m.Responses) -> float | None:
    """D1-1 原值期末审定合计；审定表没有数且未确认无业务 ⇒ None（页面显示「审定表数据未加载」）。"""
    from app.services.formula_hub.d1_disclosure_extract import adjudication_totals

    t = adjudication_totals(responses)
    return t["grossTotal"]["currentAudited"] if t["loaded"] else None


def _inventory_check(responses: m.Responses) -> dict[str, Any] | None:
    """监盘金额合计 − D1-1 原值期末审定合计；页面 ``hasDifference = |差额| > 0.005``（同口径）。

    不能用 ``差额 == 0``：审定表期末未审由「期初 + 增加 − 减少」浮点算出，金额到分相同时差额仍可能是 1e-9 量级，
    会出现「差额 0.00 却判不一致」（任务 4 隔离样本实测）。"""
    rows = rows_of(responses, INVENTORY_ITEM)
    book = _book_balance(responses)
    if not rows or book is None:
        return None
    total = inventory_total(rows)
    diff = total - book
    ok = abs(diff) <= _TOL
    return _quiet(CHECK_INVENTORY, ok, diff,
                  f"监盘金额合计 {total:,.2f} 与 D1-1 原值期末审定合计 {book:,.2f} {_verdict(ok)}")


def _related_party_check(responses: m.Responses) -> dict[str, Any] | None:
    """关联方合计期末余额应 ≤ D1-1 原值期末审定合计（``reconExceeds``：差额 = 合计 − 原值，> 0.005 才提示）。

    关联方票据只是全部票据的一部分，比相等会在「非全部票据来自关联方」时恒不一致（D-4，用户 2026-12-15 拍板）；
    容差理由同 :func:`_inventory_check`。"""
    rows = rows_of(responses, RP_ITEM)
    book = _book_balance(responses)
    if not rows or book is None:
        return None
    closing = related_party_totals(rows)["closingBalance"]
    diff = closing - book
    ok = diff <= _TOL
    return _quiet(CHECK_RELATED_PARTY, ok, diff,
                  f"D1-11 关联方合计期末余额 {closing:,.2f} {'未超过' if ok else '超过'} D1-1 原值期末审定合计 {book:,.2f}")


def _pledge_memo_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-12 票据金额合计 − D1-7「是否质押 = 是」的票据金额合计（``d1PledgeVsMemoCheck``，按分取整、半分以内一致）。"""
    rows = rows_of(responses, PLEDGE_ITEM)
    memo = memo_pledged_amount(responses)
    if not rows or memo is None:
        return None
    detail = _sum(parse_num(r.get("noteAmount")) for r in rows)
    raw = detail - memo
    ok = abs(raw) <= _TOL
    return _quiet(CHECK_PLEDGE_MEMO, ok, _cents(raw),
                  f"D1-12 票据金额合计 {detail:,.2f} 与 D1-7 已质押票据金额 {memo:,.2f} {_verdict(ok)}")


def _ecl_actual_check(responses: m.Responses) -> dict[str, Any] | None:
    """④期末坏账准备账面余额合计 − D1-4 期末审定合计（``d1_4ProvisionCheck``；|差异| > 0.005 提示）。"""
    from app.services.formula_hub.d1_disclosure_extract import bad_debt_totals

    actual, d14 = ecl_actual_total(responses), bad_debt_totals(responses)
    if actual is None or d14 is None:
        return None
    diff = actual - d14["currentAudited"]
    ok = abs(diff) <= _TOL
    return _quiet(CHECK_ECL_ACTUAL, ok, diff,
                  f"D1-15 ④合计 {actual:,.2f} 与 D1-4 期末审定合计 {d14['currentAudited']:,.2f} {_verdict(ok)}"
                  + ("" if ok else "（④只在点「从 D1-4 取数」时预填，D1-4 之后改过不会跟着变）"))


def _reversal_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-16 转回区逐行：转回金额 > 0 且超过转回前累计已计提 ⇒ 不一致（判定型，不给差额）。"""
    rows = rows_of(responses, REVERSAL_ITEM)
    if not rows:
        return None
    over = reversal_exceeding(rows)
    shown = "、".join(over[:5]) + ("等" if len(over) > 5 else "")
    return _quiet(CHECK_REVERSAL_EXCEEDS, not over, None,
                  f"D1-16 有 {len(over)} 行转回金额超过原计提（{shown}）" if over else "D1-16 转回金额都未超过原计提")


CHECK_MEMO_VS_LEDGER = "d1.memo_vs_ledger"
CHECK_UNEXPIRED_DERECOGNITION = "d1.unexpired_vs_derecognition"
CHECK_EXCEEDS_MATERIALITY = "d1.exceeds_materiality"


# ── D1-7 备查簿 × 明细账核对（useD1MemoReconciliation.reconciliationRows） ──────


def _memo_rows(responses: m.Responses) -> list[dict[str, Any]]:
    """备查簿两桶合并行（``D1-memo-rows`` = ``{bankRows: [...], commercialRows: [...]}``）。"""
    import json

    raw = (responses.get(MEMO_ITEM) or {}).get("remark")
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else None
    except (TypeError, ValueError):
        parsed = None
    if not isinstance(parsed, dict):
        return []
    out: list[dict[str, Any]] = []
    for key in ("bankRows", "commercialRows"):
        bucket = parsed.get(key)
        if isinstance(bucket, list):
            out.extend(r for r in bucket if isinstance(r, dict))
    return out


def _memo_cutoff(responses: m.Responses) -> str:
    """截止日期（``D1-memo-cutoff-date``，空串 ⇒ 前端同口径按 0 处理）。"""
    raw = responses.get("D1-memo-cutoff-date")
    if isinstance(raw, dict):
        raw = raw.get("remark")
    return str(raw).strip() if isinstance(raw, str) else ""


def _memo_date_key(raw: str | None) -> int | None:
    """``memoDateKey``：日期 → yyyymmdd 整数；空白 = 0；认不出 = None。"""
    import re
    from datetime import datetime

    s = str(raw or "").strip()
    if not s:
        return 0
    hit = re.match(r"^(\d{4})\D(\d{1,2})\D(\d{1,2})", s)
    if hit:
        return int(hit.group(1)) * 10000 + int(hit.group(2)) * 100 + int(hit.group(3))
    try:
        t = datetime.fromisoformat(s)
        return t.year * 10000 + t.month * 100 + t.day
    except (ValueError, TypeError):
        return None


def _memo_year(raw: str | None) -> float:
    """``memoYear``：空白 = 1900；认不出 = NaN。"""
    import math

    key = _memo_date_key(raw)
    if key is None:
        return math.nan
    return 1900.0 if key == 0 else key // 10000


def memo_opening_balance(amount: float, received_date: str, cutoff_date: str) -> float:
    """``calcMemoOpeningBalance``：YEAR(收到日期) < YEAR(截止日期) → 票据金额，否则 0。"""
    import math

    if not str(received_date or "").strip():
        return 0.0
    yr, cy = _memo_year(received_date), _memo_year(cutoff_date)
    return amount if (not math.isnan(yr) and not math.isnan(cy) and yr < cy) else 0.0


def memo_ending_balance(beginning: float, received: float, endorsed: float, matured: float, discounted: float) -> float:
    """``calcMemoEndingBalance``：年初 + 收到 − 背书 − 到期承兑 − 贴现。"""
    return beginning + received - endorsed - matured - discounted


def memo_unexpired(endorsed: float, discounted: float, maturity: str, transfer: str, cutoff: str) -> float:
    """``calcUnexpiredEndorsedDiscounted``：期末未到期背书或贴现金额。"""
    mk, ck, tk = _memo_date_key(maturity), _memo_date_key(cutoff), _memo_date_key(transfer)
    if mk is None or ck is None or tk is None:
        return 0.0
    if mk < ck:
        return 0.0
    return (endorsed + discounted) if tk < mk else 0.0


def memo_reconciliation(responses: m.Responses) -> dict[str, Any] | None:
    """备查簿 × 明细账对账区（三行：备查簿合计、明细账(D1-2)、差异）。

    返回 ``{memo: {...}, ledger: {...}, diff: {...}, hasDifference: bool}``；
    没有备查簿行 ⇒ None。
    """
    rows = _memo_rows(responses)
    if not rows:
        return None
    cutoff = _memo_cutoff(responses)
    # 备查簿侧
    beginning = _sum(memo_opening_balance(cross_num(r.get("amount")),
                                          m._js_str(r.get("receivedDate")), cutoff) for r in rows)
    received = _sum(cross_num(r.get("amount")) - memo_opening_balance(cross_num(r.get("amount")),
                                                                       m._js_str(r.get("receivedDate")), cutoff)
                    for r in rows)
    decrease = _sum(cross_num(r.get("currentEndorsed", 0)) + cross_num(r.get("currentMatured", 0))
                    + cross_num(r.get("currentDiscounted", 0)) for r in rows)
    memo = {"beginningBalance": beginning, "currentIncrease": received, "currentDecrease": decrease,
            "endingBalance": beginning + received - decrease}
    # 明细账侧（D1-2 = D1-cat-rows checklist 条目）
    cat_rows = rows_of(responses, m.CAT_ROWS_KEY)
    if not cat_rows:
        ledger = {"beginningBalance": 0.0, "currentIncrease": 0.0, "currentDecrease": 0.0, "endingBalance": 0.0}
    else:
        lb = _sum(cross_num(r.get("priorUnadjusted")) for r in cat_rows)
        li = _sum(cross_num(r.get("currentIncrease")) for r in cat_rows)
        ld = _sum(cross_num(r.get("currentDecrease")) for r in cat_rows)
        ledger = {"beginningBalance": lb, "currentIncrease": li, "currentDecrease": ld,
                  "endingBalance": lb + li - ld}
    diff = {k: memo[k] - ledger[k] for k in ("beginningBalance", "currentIncrease", "currentDecrease", "endingBalance")}
    has_diff = any(abs(v) >= _TOL for v in diff.values())
    return {"memo": memo, "ledger": ledger, "diff": diff, "hasDifference": has_diff}


def _memo_vs_ledger_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-7 备查簿合计 vs 明细账(D1-2)：四列差异，按分判断（``hasDifference``）。"""
    result = memo_reconciliation(responses)
    if result is None:
        return None
    has_diff = result["hasDifference"]
    diff = result["diff"]
    # 取第一个对不上的列差额作 diff（都对得上取期末差额）
    pick_diff = next((v for v in (diff["endingBalance"], diff["beginningBalance"],
                                   diff["currentIncrease"], diff["currentDecrease"]) if abs(v) >= _TOL),
                     diff["endingBalance"])
    return _quiet(CHECK_MEMO_VS_LEDGER, not has_diff, _cents(pick_diff),
                  f"备查簿{'与' if not has_diff else '和'}明细账(D1-2){_verdict(not has_diff)}"
                  f"（期末差异 {diff['endingBalance']:,.2f}）")


# ── D1-7 未到期背书贴现 ↔ 是否终止确认 ───────────────────────────────────────


def _unexpired_derecognition_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-7 Σ 期末未到期背书或贴现金额 − 终止确认合计 − 未终止确认合计（非 0 说明有票据未标注）。"""
    rows = _memo_rows(responses)
    if not rows:
        return None
    cutoff = _memo_cutoff(responses)
    # 逐行重算 unexpiredEndorsedDiscounted
    total_unexpired = _sum(memo_unexpired(
        cross_num(r.get("currentEndorsed", 0)), cross_num(r.get("currentDiscounted", 0)),
        m._js_str(r.get("maturityDate")), m._js_str(r.get("transferDate")), cutoff) for r in rows)
    # 按 isDerecognized 分桶汇总
    derecognized, not_derecognized = 0.0, 0.0
    for r in rows:
        amt = memo_unexpired(cross_num(r.get("currentEndorsed", 0)), cross_num(r.get("currentDiscounted", 0)),
                             m._js_str(r.get("maturityDate")), m._js_str(r.get("transferDate")), cutoff)
        if amt == 0:
            continue
        flag = m._js_str(r.get("isDerecognized")).strip()
        if flag == "是":
            derecognized += amt
        elif flag == "否":
            not_derecognized += amt
    diff = total_unexpired - derecognized - not_derecognized
    ok = abs(diff) <= _TOL
    return _quiet(CHECK_UNEXPIRED_DERECOGNITION, ok, _cents(diff),
                  f"D1-7 未到期合计 {total_unexpired:,.2f} − 终止确认 {derecognized:,.2f}"
                  f" − 未终止确认 {not_derecognized:,.2f}"
                  f"{' = 0 一致' if ok else f' 差异 {diff:,.2f}（有票据未标注是否终止确认）'}")


# ── D1-15 超重要性水平（checkExceedsMateriality） ─────────────────────────────


def _ecl_total_difference(responses: m.Responses) -> float | None:
    """ECL 合计差异 = Σ(应计提 − 实际计提)（单项 + 组合，``grandTotalRow.difference``）；两张表无行 ⇒ None。"""
    present = False
    total = 0.0
    for item in ECL_ITEMS:
        rows = rows_of(responses, item)
        present = present or bool(rows)
        for r in rows:
            total += parse_num(r.get("shouldProvision")) - parse_num(r.get("actualProvision"))
    return total if present else None


def _materiality_threshold(responses: m.Responses) -> float:
    """前端 ``materialityThreshold``：遍历全部条目，key 含 'materiality' 的第一个有效正数值；没有 ⇒ 0。"""
    for key, resp in responses.items():
        if "materiality" not in str(key).lower():
            continue
        raw = resp.get("remark") if isinstance(resp, dict) else resp
        try:
            val = float(raw)
            if val > 0:
                return val
        except (TypeError, ValueError):
            continue
    return 0.0


def _exceeds_materiality_check(responses: m.Responses) -> dict[str, Any] | None:
    """D1-15 |ECL 差异合计| > 重要性水平（重要性 ≤ 0 或无 ECL 数据不产出）。"""
    total_diff = _ecl_total_difference(responses)
    materiality = _materiality_threshold(responses)
    if total_diff is None or materiality <= 0:
        return None
    exceeds = abs(total_diff) > materiality
    return _quiet(CHECK_EXCEEDS_MATERIALITY, not exceeds, round(abs(total_diff) - materiality, 2),
                  f"D1-15 |ECL 差异合计| {abs(total_diff):,.2f} {'超过' if exceeds else '未超过'}"
                  f" 重要性水平 {materiality:,.2f}")


EXTRA_CHECK_IDS = (CHECK_CUSTOMER_VS_CATEGORY, CHECK_INVENTORY, CHECK_RELATED_PARTY, CHECK_PLEDGE_MEMO,
                   CHECK_ECL_ACTUAL, CHECK_REVERSAL_EXCEEDS,
                   CHECK_MEMO_VS_LEDGER, CHECK_UNEXPIRED_DERECOGNITION, CHECK_EXCEEDS_MATERIALITY)


def extra_checks(responses: m.Responses) -> list[dict[str, Any]]:
    """本模块全部勾稽（缺数据的项不产出）。"""
    out = [_customer_check(responses), _inventory_check(responses), _related_party_check(responses),
           _pledge_memo_check(responses), _ecl_actual_check(responses), _reversal_check(responses),
           _memo_vs_ledger_check(responses), _unexpired_derecognition_check(responses),
           _exceeds_materiality_check(responses)]
    return [c for c in out if c is not None]
