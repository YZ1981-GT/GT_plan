"""L 循环（筹资）的后端勾稽（spec l-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}``；``l{c}_subject_checks`` 是
``formula_subjects.SUBJECTS["L{c}"].check_producer`` 的产出入口（经
``formula_push/bindings/note_direct.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

🔴 L 系走 note_direct 族，``entry_checks`` 传 ``tb_rows=None``（F 系注释「不取试算表」是有意设计）
⇒ **各科 tb_diff（审定 vs 试算表）本批不建**：无权威 TB 侧值，宁缺勿造；要建须另立 spec 裁决
note_direct 是否补 ``tb_rows``（影响 F/H/M/N 共用族）。

口径唯一来源 ``tmp_l_formula_review/WAVE3_KEYS_VERIFIED.md``（2026-12-18 逐条读前端钉死）。

19 条勾稽（全部 ``warn=False``）：

* ``l1.adjudication_vs_detail``：审定 Σ``L1-adj-{n}-endUnadjusted`` − 明细 ``L1-2-rows`` ΣendBalance，
  |diff| ≤ 0.01（useL1CrossSheet）；审定键一个都没有 ⇒ 不产出（值为 0 前端不写 remark，缺行按 0）；
* ``l1.credit_diff``：征信 ΣcreditBalance − ΣbookBalance（行内口径，非 CrossSheet 的 creditVsDetail），
  |diff| ≤ 0.01（useL1CreditCheck，前端逐行判、后端取合计留痕）；
* ``l1.interest_diff``：测算 ΣcalculatedInterest − ΣbookedInterest，|diff| ≤ 0.01（useL1InterestCalc）；
* ``l1.balance_check``：``L1-adj-entry-{n}-debit/credit`` Σ借−Σ贷，|diff| ≤ 0.01 含等号；
* ``l2.adjudication_vs_detail``：``L2-L2-1-adjudication-total`` − ``L2-L2-2-rows`` Σ(audited ?? endBalance)，
  |diff| ≤ 0.01（useL2CrossSheet）；
* ``l2.balance_check``：``L2-L2-3-entries`` JSON Σ借−Σ贷，|diff| ≤ 0.01 含等号（AJE+RJE 全量，
  前端按页签只核当前类型，后端合并核总量，text 写明）；
* ``l3.adjudication_vs_detail``：``L3-L3-1-adjudication-total`` − ``L3-L3-2-rows`` ΣendBalance，≤ 0.01；
  L3 分录在 ``L3-adj-entry-{n}-*``，CHECKS_FINAL A2 裁决不建（本轮无对应页面勾稽条目）；
* ``l4.adjudication_vs_detail``：``L4-L4-1-adjudication-total`` − ``L4-2-rows`` 逐行
  (期初本金+贷发−借偿)+(期初利息调整+贷计−借计)+应计利息，|diff| < 1 严格小于（useL4CrossSheet）；
* ``l4.book_recon``：``L4-L4-8-book-amortized-cost`` − ``L4-L4-7-calculated-amortized-cost``，< 1；
* ``l4.balance_check``：``L4-4-entry-{n}-*`` Σ借−Σ贷，≤ 0.01（无元数据 id，只进 detail.checks）；
* ``l5.adjudication_vs_detail``：``L5-L5-1-adjudication-total`` − ``L5-L5-2-rows`` ΣendBalance，< 1；
* ``l5.unrecognized_vs_amortization``：``L5-L5-3-rows`` ΣunrecognizedBalance −
  ``L5-L5-5-unamortized-total``，< 1；
* ``l5.balance_check``：``L5-L5-4-entry-{n}-*`` Σ借−Σ贷，≤ 0.01（无元数据 id，只进 detail.checks）；
* ``l6.adjudication_vs_detail``：``L6-L6-1-total-audited`` − 遍历 ``L6-L6-2-*-end_balance`` 累加，
  前端 ``d === 0`` 精确等（后端用 0.005 防浮点噪声，text 写明）；一条 ``-end_balance`` 都不匹配
  ⇒ 明细侧缺数不产出（前端 parseNum 空当 0 会得出「差额=审定数」的假象，后端不照抄）；
* ``l6.balance_check``：``L6-L6-3-entry-{n}-*`` Σ借−Σ贷，≤ 0.01；
* ``l7.adjudication_vs_detail``：同 L6 模式（``L7-L7-1-total-audited`` / ``L7-L7-2-*-end_balance``）；
* ``l7.balance_check``：``L7-L7-3-entry-{n}-*`` Σ借−Σ贷，≤ 0.01；
* ``l8.adjudication_vs_detail``：``L8-1-total-audited`` − ``L8-2-netFinExpense``（为 0 且无 remark 时
  遍历 ``L8-2-*-occurrence``），< 1（useL8CrossSheet）；
* ``l8.balance_check``：``L8-3-entry-{n}-*`` Σ借−Σ贷，≤ 0.01。

分录键族三种形态（WAVE3_KEYS_VERIFIED §2，不得想当然统一）：位置化单前缀（L1/L4/L8）、
双前缀（L5/L6/L7）、整表 JSON（L2）。三态：任一侧缺数 ⇒ 不产出（宁缺勿造）。
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_L1_ADJ_VS_DETAIL = "l1.adjudication_vs_detail"
CHECK_L1_CREDIT_DIFF = "l1.credit_diff"
CHECK_L1_INTEREST_DIFF = "l1.interest_diff"
CHECK_L1_BALANCE = "l1.balance_check"
CHECK_L2_ADJ_VS_DETAIL = "l2.adjudication_vs_detail"
CHECK_L2_BALANCE = "l2.balance_check"
CHECK_L3_ADJ_VS_DETAIL = "l3.adjudication_vs_detail"
CHECK_L4_ADJ_VS_DETAIL = "l4.adjudication_vs_detail"
CHECK_L4_BOOK_RECON = "l4.book_recon"
CHECK_L4_BALANCE = "l4.balance_check"
CHECK_L5_ADJ_VS_DETAIL = "l5.adjudication_vs_detail"
CHECK_L5_UNRECOG = "l5.unrecognized_vs_amortization"
CHECK_L5_BALANCE = "l5.balance_check"
CHECK_L6_ADJ_VS_DETAIL = "l6.adjudication_vs_detail"
CHECK_L6_BALANCE = "l6.balance_check"
CHECK_L7_ADJ_VS_DETAIL = "l7.adjudication_vs_detail"
CHECK_L7_BALANCE = "l7.balance_check"
CHECK_L8_ADJ_VS_DETAIL = "l8.adjudication_vs_detail"
CHECK_L8_BALANCE = "l8.balance_check"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (
    CHECK_L1_ADJ_VS_DETAIL, CHECK_L1_CREDIT_DIFF, CHECK_L1_INTEREST_DIFF, CHECK_L1_BALANCE,
    CHECK_L2_ADJ_VS_DETAIL, CHECK_L2_BALANCE,
    CHECK_L3_ADJ_VS_DETAIL,
    CHECK_L4_ADJ_VS_DETAIL, CHECK_L4_BOOK_RECON, CHECK_L4_BALANCE,
    CHECK_L5_ADJ_VS_DETAIL, CHECK_L5_UNRECOG, CHECK_L5_BALANCE,
    CHECK_L6_ADJ_VS_DETAIL, CHECK_L6_BALANCE,
    CHECK_L7_ADJ_VS_DETAIL, CHECK_L7_BALANCE,
    CHECK_L8_ADJ_VS_DETAIL, CHECK_L8_BALANCE,
)

#: 借贷平衡 / L1 / L2 / L3 审定↔明细 容差（前端 ``<= 0.01`` 含等号）
_TOL_CENT = 0.01
#: L4/L5/L8 容差（前端 ``< 1`` 严格小于，注释「金额大精度低」）
_TOL_YUAN = 1.0
#: L6/L7 前端 ``d === 0`` 精确等；后端用 0.005 防浮点噪声（text 写明）
_TOL_EXACT = 0.005

#: 位置化键扫描上限（分录行理论可超，页面一次录入远小于此；纯防脏数据死循环）
_MAX_POSITIONAL = 500

_L6_DETAIL_RE = re.compile(r"^L6-L6-2-.+-end_balance$")
_L7_DETAIL_RE = re.compile(r"^L7-L7-2-.+-end_balance$")
_L8_OCCURRENCE_RE = re.compile(r"^L8-2-.+-occurrence$")


def _quiet(check_id: str, ok: bool, diff: float, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": round(diff, 2), "message": message, "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]] | None:
    """行清单 JSON 数组；键缺失 / 空白 / 解析失败 / 非数组 / 空数组 ⇒ ``None``（三态：不产出）。

    与 I 系同：「没存过」与「存了空数组」都视为无数据（宁缺勿造）。
    """
    if not remark or not isinstance(remark, str):
        return None
    try:
        data = json.loads(remark)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    rows = [r for r in data if isinstance(r, dict)]
    return rows if rows else None


def _number(raw: Any) -> float | None:
    """标量条目原文 → 数；空 / 非数 / 非有限 ⇒ None（读不到，不当 0）。"""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        number = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _positional_sums(entries: Mapping[str, Any], template: str,
                     fields: tuple[str, ...]) -> tuple[float, ...] | None:
    """位置化标量键聚合：至少存在一行（首字段键非 None）才产出。

    前端对 0 值不写 remark（``remark: value !== 0 ? String(value) : null``）⇒ **缺行按 0 聚合，
    但一行都不存在 ⇒ None（无数据）**；两者不得混（WAVE3_KEYS_VERIFIED §2.4）。
    ``template`` 用 ``{n}`` / ``{field}`` 占位。
    """
    if entries.get(template.format(n=1, field=fields[0])) is None:
        return None
    sums = [0.0] * len(fields)
    for n in range(1, _MAX_POSITIONAL + 1):
        any_row = False
        for j, field in enumerate(fields):
            raw = entries.get(template.format(n=n, field=field))
            if raw is None:
                continue
            any_row = True
            sums[j] += parse_num(raw)
        if not any_row:
            break
    return tuple(sums)


def _balance_from_positional(entries: Mapping[str, Any], template: str,
                             check_id: str, label: str) -> dict[str, Any] | None:
    """借贷平衡（位置化单前缀 / 双前缀族共用体）：Σdebit − Σcredit，|diff| ≤ 0.01 含等号。

    前端 ``_calcBalance`` 只核当前页签类型（AJE 或 RJE），位置化键不带类型区分 ⇒ 后端合并核总量
    （两种类型各自平衡 ⇒ 总量必平衡；总量不平衡则至少一种类型不平衡，作留痕提示不冲突）。
    """
    result = _positional_sums(entries, template, ("debit", "credit"))
    if result is None:
        return None
    debit, credit = result
    diff = round(debit - credit, 2)
    ok = abs(diff) <= _TOL_CENT
    return _quiet(check_id, ok, diff,
                  f"{label} 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


def _two_side(left: float | None, right: float | None, check_id: str, tol: float,
              label_left: str, label_right: str, strict: bool, note: str = "") -> dict[str, Any] | None:
    """审定合计 − 对照合计共用体；任一侧缺 ⇒ None。``strict=True`` 用 ``<``（L4/L5/L8），否则 ``<=``。"""
    if left is None or right is None:
        return None
    diff = round(left - right, 2)
    ok = abs(diff) < tol if strict else abs(diff) <= tol
    symbol = "<" if strict else "≤"
    return _quiet(check_id, ok, diff,
                  f"{label_left} {left:,.2f} − {label_right} {right:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}（判定 |差| {symbol} {tol}）{note}")
# ── L1 ───────────────────────────────────────────────────────────────────────

_L1_ADJ_TEMPLATE = "L1-adj-{n}-{field}"


def l1_adjudication_total(entries: Mapping[str, Any]) -> float | None:
    """Σ 各分类 ``L1-adj-{n}-endUnadjusted``（审定表期末未审合计）；一个分类键都没有 ⇒ None。

    前端 ``useL1CrossSheet.adjudicationVsDetail`` 只汇总 ``endUnadjusted``（明细 K 列同口径），
    不含 aje/rje——照抄，不改「审定 vs 审定」。
    """
    result = _positional_sums(entries, _L1_ADJ_TEMPLATE, ("endUnadjusted",))
    if result is None:
        return None
    return result[0]


def l1_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L1 审定 ΣendUnadjusted − 明细 ``L1-2-rows`` ΣendBalance，|diff| ≤ 0.01；任一侧缺 ⇒ None。"""
    rows = _json_rows(entries.get("L1-2-rows"))
    detail_total = round(sum(parse_num(r.get("endBalance")) for r in rows), 2) if rows is not None else None
    return _two_side(l1_adjudication_total(entries), detail_total, CHECK_L1_ADJ_VS_DETAIL,
                     _TOL_CENT, "L1 审定期末未审合计", "L1-2 明细期末余额合计", strict=False)


def l1_credit_diff_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L1-4 征信 ΣcreditBalance − ΣbookBalance（行内口径），|diff| ≤ 0.01；无征信行 ⇒ None。

    WAVE3_KEYS_VERIFIED §2.6：CHECKS_FINAL A6 指行内口径（useL1CreditCheck），
    不是 CrossSheet 的「征信 vs 明细」creditVsDetail——两个口径不混。
    """
    result = _positional_sums(entries, "L1-cred-{n}-{field}", ("creditBalance", "bookBalance"))
    if result is None:
        return None
    credit, book = result
    diff = round(credit - book, 2)
    ok = abs(diff) <= _TOL_CENT
    return _quiet(CHECK_L1_CREDIT_DIFF, ok, diff,
                  f"L1-4 征信倒轧余额合计 {credit:,.2f} − 账面余额合计 {book:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}（判定 |差| ≤ 0.01）")


def l1_interest_diff_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L1-5 测算 ΣcalculatedInterest − ΣbookedInterest，|diff| ≤ 0.01；无利息测算行 ⇒ None。"""
    result = _positional_sums(entries, "L1-int-{n}-{field}", ("calculatedInterest", "bookedInterest"))
    if result is None:
        return None
    calculated, booked = result
    diff = round(calculated - booked, 2)
    ok = abs(diff) <= _TOL_CENT
    return _quiet(CHECK_L1_INTEREST_DIFF, ok, diff,
                  f"L1-5 测算利息合计 {calculated:,.2f} − 账面利息合计 {booked:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}（判定 |差| ≤ 0.01）")


def l1_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L1-3 分录 Σ借 − Σ贷，≤ 0.01（含等号）；无分录 ⇒ None。前端权威 ``useL1Adjustment._calcBalance``。"""
    return _balance_from_positional(entries, "L1-adj-entry-{n}-{field}", CHECK_L1_BALANCE, "L1-3")


# ── L2 ───────────────────────────────────────────────────────────────────────


def l2_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``L2-L2-1-adjudication-total`` − ``L2-L2-2-rows`` Σ(audited ?? endBalance)，≤ 0.01。"""
    adj = _number(entries.get("L2-L2-1-adjudication-total"))
    rows = _json_rows(entries.get("L2-L2-2-rows"))
    if rows is None:
        return None
    detail_total = round(sum(parse_num(r["audited"] if r.get("audited") is not None
                                     else r.get("endBalance")) for r in rows), 2)
    return _two_side(adj, detail_total, CHECK_L2_ADJ_VS_DETAIL, _TOL_CENT,
                     "L2-1 审定表期末合计", "L2-2 明细期末审定合计", strict=False)


def l2_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``L2-L2-3-entries`` JSON ΣdebitAmount − ΣcreditAmount，≤ 0.01；无分录 ⇒ None。

    前端按页签只核 AJE 或 RJE；JSON 全量落库 ⇒ 后端合并核总量（text 写明）。
    """
    rows = _json_rows(entries.get("L2-L2-3-entries"))
    if rows is None:
        return None
    debit = round(sum(parse_num(r.get("debitAmount")) for r in rows), 2)
    credit = round(sum(parse_num(r.get("creditAmount")) for r in rows), 2)
    diff = round(debit - credit, 2)
    ok = abs(diff) <= _TOL_CENT
    return _quiet(CHECK_L2_BALANCE, ok, diff,
                  f"L2-3 调整分录（AJE+RJE 全量）Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── L3 ───────────────────────────────────────────────────────────────────────


def l3_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``L3-L3-1-adjudication-total`` − ``L3-L3-2-rows`` ΣendBalance，≤ 0.01。"""
    adj = _number(entries.get("L3-L3-1-adjudication-total"))
    rows = _json_rows(entries.get("L3-L3-2-rows"))
    if rows is None:
        return None
    detail_total = round(sum(parse_num(r.get("endBalance")) for r in rows), 2)
    return _two_side(adj, detail_total, CHECK_L3_ADJ_VS_DETAIL, _TOL_CENT,
                     "L3-1 审定表合计", "L3-2 明细期末余额合计", strict=False)


# ── L4 ───────────────────────────────────────────────────────────────────────


def l4_detail_total(rows: list[dict[str, Any]]) -> float:
    """L4-2 逐行期末摊余成本 =（期初本金+贷发−借偿）+（期初利息调整+贷计−借计）+应计利息。

    前端 ``useL4CrossSheet.adjudicationVsDetail`` 同式照抄。
    """
    total = 0.0
    for row in rows:
        principal = (parse_num(row.get("beginCostPrincipal")) + parse_num(row.get("creditIssue"))
                     - parse_num(row.get("debitRedemption")))
        interest_adj = (parse_num(row.get("beginCostInterestAdj")) + parse_num(row.get("creditInterestAdj"))
                        - parse_num(row.get("debitInterestAdj")))
        total += principal + interest_adj + parse_num(row.get("endCostAccrued"))
    return round(total, 2)


def l4_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L4-1 审定合计 − L4-2 明细合计，|diff| < 1 严格小于；任一侧缺 ⇒ None。"""
    adj = _number(entries.get("L4-L4-1-adjudication-total"))
    rows = _json_rows(entries.get("L4-2-rows"))
    if rows is None:
        return None
    return _two_side(adj, l4_detail_total(rows), CHECK_L4_ADJ_VS_DETAIL, _TOL_YUAN,
                     "L4-1 审定表合计", "L4-2 明细期末摊余成本合计", strict=True)


def l4_book_recon_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L4-8 账面摊余成本 − L4-7 测算摊余成本，|diff| < 1；任一键缺 ⇒ None。"""
    book = _number(entries.get("L4-L4-8-book-amortized-cost"))
    calculated = _number(entries.get("L4-L4-7-calculated-amortized-cost"))
    return _two_side(book, calculated, CHECK_L4_BOOK_RECON, _TOL_YUAN,
                     "L4-8 账面摊余成本", "L4-7 测算摊余成本", strict=True)


def l4_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L4-4 分录 Σ借 − Σ贷，≤ 0.01；无分录 ⇒ None。🔴 sheet 号是 L4-4 不是 L4-3（键面前端钉死）。"""
    return _balance_from_positional(entries, "L4-4-entry-{n}-{field}", CHECK_L4_BALANCE, "L4-4")


# ── L5 ───────────────────────────────────────────────────────────────────────


def l5_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``L5-L5-1-adjudication-total`` − ``L5-L5-2-rows`` ΣendBalance，|diff| < 1；任一侧缺 ⇒ None。"""
    adj = _number(entries.get("L5-L5-1-adjudication-total"))
    rows = _json_rows(entries.get("L5-L5-2-rows"))
    if rows is None:
        return None
    detail_total = round(sum(parse_num(r.get("endBalance")) for r in rows), 2)
    return _two_side(adj, detail_total, CHECK_L5_ADJ_VS_DETAIL, _TOL_YUAN,
                     "L5-1 审定表合计", "L5-2 明细期末余额合计", strict=True)


def l5_unrecognized_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``L5-L5-3-rows`` ΣunrecognizedBalance − ``L5-L5-5-unamortized-total``，|diff| < 1；任一侧缺 ⇒ None。"""
    rows = _json_rows(entries.get("L5-L5-3-rows"))
    if rows is None:
        return None
    unrec = round(sum(parse_num(r.get("unrecognizedBalance")) for r in rows), 2)
    amortized = _number(entries.get("L5-L5-5-unamortized-total"))
    return _two_side(unrec, amortized, CHECK_L5_UNRECOG, _TOL_YUAN,
                     "L5-3 未确认融资费用余额合计", "L5-5 摊销表未摊销余额合计", strict=True)


def l5_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L5-L5-4 分录 Σ借 − Σ贷，≤ 0.01（🔴 双前缀键 ``L5-L5-4-entry-{n}-*``）；无分录 ⇒ None。"""
    return _balance_from_positional(entries, "L5-L5-4-entry-{n}-{field}", CHECK_L5_BALANCE, "L5-4")


# ── L6 / L7（明细侧键名模式遍历，d === 0 精确等） ───────────────────────────


def _pattern_detail_total(entries: Mapping[str, Any], pattern: re.Pattern[str]) -> float | None:
    """遍历 ``{前缀}-*-end_balance`` 键累加；一条都不匹配 ⇒ None（明细侧缺数，不产出）。"""
    total: float | None = None
    for key, raw in entries.items():
        if pattern.match(key):
            total = (total or 0.0) + parse_num(raw)
    return None if total is None else round(total, 2)


def _l67_adj_vs_detail(entries: Mapping[str, Any], total_key: str, pattern: re.Pattern[str],
                       check_id: str, label_total: str, label_detail: str) -> dict[str, Any] | None:
    adj = _number(entries.get(total_key))
    detail_total = _pattern_detail_total(entries, pattern)
    if detail_total is None:
        return None
    note = "（前端差额=0 精确匹配，后端按 0.005 防浮点噪声）"
    return _two_side(adj, detail_total, check_id, _TOL_EXACT,
                     label_total, label_detail, strict=False, note=note)


def l6_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L6-1 审定合计 − 遍历 ``L6-L6-2-*-end_balance`` 累加，0.005；明细一条不匹配 ⇒ None。"""
    return _l67_adj_vs_detail(entries, "L6-L6-1-total-audited", _L6_DETAIL_RE,
                              CHECK_L6_ADJ_VS_DETAIL, "L6-1 审定表合计", "L6-2 明细期末余额合计")


def l6_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L6-L6-3 分录 Σ借 − Σ贷，≤ 0.01（双前缀键）；无分录 ⇒ None。"""
    return _balance_from_positional(entries, "L6-L6-3-entry-{n}-{field}", CHECK_L6_BALANCE, "L6-3")


def l7_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L7-1 审定合计 − 遍历 ``L7-L7-2-*-end_balance`` 累加，0.005；明细一条不匹配 ⇒ None。"""
    return _l67_adj_vs_detail(entries, "L7-L7-1-total-audited", _L7_DETAIL_RE,
                              CHECK_L7_ADJ_VS_DETAIL, "L7-1 审定表合计", "L7-2 明细期末余额合计")


def l7_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L7-L7-3 分录 Σ借 − Σ贷，≤ 0.01（双前缀键）；无分录 ⇒ None。"""
    return _balance_from_positional(entries, "L7-L7-3-entry-{n}-{field}", CHECK_L7_BALANCE, "L7-3")


# ── L8 ───────────────────────────────────────────────────────────────────────


def l8_adj_vs_detail_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L8-1 审定合计 − L8-2 明细合计，|diff| < 1；任一侧缺 ⇒ None。

    明细侧优先 ``L8-2-netFinExpense`` 标量；其为 0 且无 remark 时遍历 ``L8-2-*-occurrence``
    （前端 ``useL8CrossSheet`` 同降级链）。occurrence 一条不匹配且净额无值 ⇒ 不产出。
    """
    adj = _number(entries.get("L8-1-total-audited"))
    if adj is None:
        return None
    net_raw = entries.get("L8-2-netFinExpense")
    net = _number(net_raw)
    if net is not None:
        return _two_side(adj, net, CHECK_L8_ADJ_VS_DETAIL, _TOL_YUAN,
                         "L8-1 审定本期发生额合计", "L8-2 净财务费用合计", strict=True)
    detail_total = _pattern_detail_total(entries, _L8_OCCURRENCE_RE)
    if detail_total is None:
        return None
    return _two_side(adj, detail_total, CHECK_L8_ADJ_VS_DETAIL, _TOL_YUAN,
                     "L8-1 审定本期发生额合计", "L8-2 明细项目发生额合计", strict=True)


def l8_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """L8-3 分录 Σ借 − Σ贷，≤ 0.01；无分录 ⇒ None。"""
    return _balance_from_positional(entries, "L8-3-entry-{n}-{field}", CHECK_L8_BALANCE, "L8-3")


# ── Check_Producer 入口（每科一个，登记进 formula_subjects.SUBJECTS） ─────────


def l1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L1 的 Check_Producer（tb_rows 恒 None：note_direct 族不传试算表，tb_diff 不建）。"""
    out = [l1_adj_vs_detail_check(entries), l1_credit_diff_check(entries),
           l1_interest_diff_check(entries), l1_balance_check(entries)]
    return [c for c in out if c is not None]


def l2_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L2 的 Check_Producer。"""
    out = [l2_adj_vs_detail_check(entries), l2_balance_check(entries)]
    return [c for c in out if c is not None]


def l3_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L3 的 Check_Producer（L3 分录勾稽 CHECKS_FINAL A2 裁决不建）。"""
    out = [l3_adj_vs_detail_check(entries)]
    return [c for c in out if c is not None]


def l4_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L4 的 Check_Producer。"""
    out = [l4_adj_vs_detail_check(entries), l4_book_recon_check(entries), l4_balance_check(entries)]
    return [c for c in out if c is not None]


def l5_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L5 的 Check_Producer。"""
    out = [l5_adj_vs_detail_check(entries), l5_unrecognized_check(entries), l5_balance_check(entries)]
    return [c for c in out if c is not None]


def l6_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L6 的 Check_Producer。"""
    out = [l6_adj_vs_detail_check(entries), l6_balance_check(entries)]
    return [c for c in out if c is not None]


def l7_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L7 的 Check_Producer（L7 无标准科目，但 entries 类勾稽不依赖 TB）。"""
    out = [l7_adj_vs_detail_check(entries), l7_balance_check(entries)]
    return [c for c in out if c is not None]


def l8_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """L8 的 Check_Producer。"""
    out = [l8_adj_vs_detail_check(entries), l8_balance_check(entries)]
    return [c for c in out if c is not None]