"""F 循环（采购与付款）后端勾稽（2026-12-17，spec f-cycle-formula-second-tier-closure R2）。

口径钉死表 ``tmp_f_cycle_spec/W2_CALIBERS.md``（逐条读前端源码核实）。纯函数，输入是 checklist 快照
``{条目: {remark, conclusion}}``（推送叠加层，同 :mod:`d5_extra_checks`）；四个科目分派入口
:func:`f1_subject_checks` / :func:`f3_subject_checks` / :func:`f4_subject_checks` / :func:`f5_subject_checks`
供各科 ``formula_subjects.SUBJECTS[...].check_producer`` 登记。

试算平衡表数（F1/F3/F5 本期）：门禁传入实时 ``tb_rows`` 时以实时试算表为准，页面保存值 / 推送快照
与它不一致时说明里写出两个数（:mod:`formula_hub.tb_side`，2027-01-01）；推送时 ``tb_rows=None``，
按页面保存值 → 推送键的原顺序取（与页面取数一致）。F4 交叉验证、F5 上期核对不涉及实时试算表。

十项产出（三态：任一侧缺数据不产出，宁缺勿造）：

* :func:`f1_tb_diff_check`：账龄合计审定 − TB 1123，精确非零即差（前端无容差）；账龄行没手工值时取 F1-2
  明细聚合、试算表数没保存时取推送写入的 ``F1-1-tb-amount``（与页面取数顺序一致，2026-12-22）；
* :func:`f1_balance_check`：F1-3 Σ借 − Σ贷，**精确相等**（F 循环唯一无容差）；
* :func:`f3_tb_diff_check`：F3-1 审定合计 − TB 2201，``|diff| > 0.005`` 才算不一致；
* :func:`f3_balance_check` / :func:`f4_balance_check` / :func:`f5_balance_check`：``|Σ借 − Σ贷| < 0.01``；
* :func:`f4_cross_check`：性质 vs 账龄，期初 / 期末两段各自 ``< 0.005`` AND（期末用两表 stored 列现算，
  不复现明细聚合覆盖 ⇒ 局限见函数说明）；
* :func:`f5_tb_diff_check` / :func:`f5_prior_tb_check`：审定合计 − TB 6401 本期 / 上期，页面显示阈值
  ``> 0.01``；上期 TB 为 0（没录）不产出。

``warn=False``：只进运行记录与公式中心，不新增推送告警（同 D1/D5 `_quiet`）；diff 保留 2 位。
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.f_cycle_common import js_round2 as _r
from app.services.formula_hub.tb_side import resolve_tb_side
from app.services.formula_push.js_compat import parse_num

CHECK_F1_TB_DIFF = "f1.tb_diff"
CHECK_F1_BALANCE = "f1.balance_check"
CHECK_F3_TB_DIFF = "f3.tb_diff"
CHECK_F3_BALANCE = "f3.balance_check"
CHECK_F4_CROSS = "f4.cross_check"
CHECK_F4_BALANCE = "f4.balance_check"
CHECK_F5_BALANCE = "f5.balance_check"
CHECK_F5_TB_DIFF = "f5.tb_diff"
CHECK_F5_PRIOR_TB = "f5.prior_tb_check"

#: 借贷平衡容差（F3-3 / F4-3 / F5-4 页面 PIN ``Math.abs(diff) < 0.01`` 严格小于；F1-3 精确相等无容差）
_BALANCE_TOL = 0.01
#: F4-1 交叉验证容差（前端 ``BALANCE_TOLERANCE = 0.005``）
_CROSS_TOL = 0.005
#: F3-1 核对显示阈值（``Math.abs(diff) > 0.005``）
_F3_TB_TOL = 0.005
#: F5-1 核对显示阈值（页面 variance 显示 `> 0.01`）
_F5_TB_TOL = 0.01

_F1_ADJ_ITEM = re.compile(r"^F1-adj-(nature|aging)-(.+)-(.+)$")
_SUMMARY_KEYS = {"subtotal", "total", "grand-total", "nature-subtotal", "aging-subtotal"}


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _remark(entries: Mapping[str, Any], item: str) -> Any:
    raw = entries.get(item)
    return raw.get("remark") if isinstance(raw, Mapping) else raw


def _json_rows(entries: Mapping[str, Any], item: str) -> list[dict[str, Any]]:
    text = _remark(entries, item)
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        data = json.loads(text)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _scalar(entries: Mapping[str, Any], item: str) -> float | None:
    """标量条目 remark（前端 ``parseNum(remark)``）；条目缺 / 空白 ⇒ None（宁缺勿造）。"""
    text = _remark(entries, item)
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return float(text.strip())
    except ValueError:
        return None


def _tb_total(tb_rows: list[dict] | None, *codes: str) -> float | None:
    """推送同款 ``code_note_rows`` 中指定科目合计；任一码未解析则不产出。"""
    if not tb_rows:
        return None
    values: dict[str, float] = {}
    for row in tb_rows:
        code = str(row.get("key") or "").rpartition("-note-")[2]
        if code in codes and not row.get("is_total") and not row.get("is_memo") and row.get("ending_resolved"):
            values[code] = float(row.get("ending") or 0)
    return sum(values.values()) if all(code in values for code in codes) else None


def _data_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """剔除合计行（rowKey rowId ∈ 合计键集；正常不落库，偶有落库兜底跳过）。"""
    out = []
    for row in rows:
        keys = {str(row.get(k) or "") for k in ("rowKey", "rowId")}
        if keys & _SUMMARY_KEYS:
            continue
        out.append(row)
    return out


def _balance_check(check_id: str, entries: Mapping[str, Any], item: str, label: str,
                   *, exact: bool = False) -> dict[str, Any] | None:
    rows = _data_rows(_json_rows(entries, item))
    if not rows:
        return None
    debit = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = _r(debit - credit)
    ok = diff == 0 if exact else abs(diff) < _BALANCE_TOL
    verdict = "借贷平衡" if ok else f"不平衡，差 {diff:,.2f}"
    return _quiet(check_id, ok, diff, f"{label} Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}，{verdict}")


# ── F1 预付账款 ────────────────────────────────────────────────────────────────


#: F1-2 明细（``useF1CrossSheet.detailRows``）：F1-1 账龄行没有手工未审数时按它的审定账龄聚合取数
_F1_DETAIL_ITEM = "F1-det-rows"
#: F1-1 试算平衡表数：页面保存的值优先（``useF1Adjudication.trialBalanceAmount`` 的持久化分支）；
#: 没保存时页面用 render 带入的 1123 审定数，后端用公式推送写入的同一个数（规则 ``F1.tb_amount``
#: = ``TB('1123','期末余额')``，取 trial_balance 审定数，与 render 种子同源）
_F1_TB_SAVED_ITEM = "F1-adj-trial-balance-amount"
_F1_TB_PUSHED_ITEM = "F1-1-tb-amount"


def _f1_manual_aging(entries: Mapping[str, Any]) -> tuple[dict[str, dict[str, float]], list[str]]:
    """F1-1 账龄区块的逐格键 ``F1-adj-aging-{rowKey}-{field}``（只在有值时落库）。

    返回 ``(手工值, 出现过的行)``。手工值判定同页面 ``hasManualEntry``：非空串即算（``'0'`` 也是手工值），
    数值按 ``parseNum``。
    """
    manual: dict[str, dict[str, float]] = {}
    seen: list[str] = []
    for key, raw in entries.items():
        match = _F1_ADJ_ITEM.match(str(key))
        if not match or match.group(1) != "aging":
            continue
        row_key, field = match.group(2), match.group(3)
        if field not in ("currentUnadjusted", "currentAje", "currentRje") or row_key in _SUMMARY_KEYS:
            continue
        if row_key not in seen:
            seen.append(row_key)
        value = raw.get("remark") if isinstance(raw, Mapping) else raw
        if value is not None and str(value).strip():
            manual.setdefault(row_key, {})[field] = parse_num(value)
    return manual, seen


def _f1_detail_aging(entries: Mapping[str, Any]) -> dict[str, float] | None:
    """F1-2 明细按审定账龄段汇总（``aggregateByAging``，逐行 ``agingAudited``）；明细没有行 ⇒ None。"""
    rows = _data_rows(_json_rows(entries, _F1_DETAIL_ITEM))
    if not rows:
        return None
    out: dict[str, float] = {}
    for row in rows:
        aging = row.get("agingAudited")
        if not isinstance(aging, Mapping):
            continue
        for key, value in aging.items():
            out[str(key)] = out.get(str(key), 0.0) + parse_num(value)
    return out


def _known_segment_keys() -> frozenset[str]:
    """各账龄预设的段键（页面账龄行只来自账龄配置的段）。延迟导入，与 d7_extra_checks 取默认段同法。"""
    from app.services import aging_config_service as acs

    return frozenset(s.key for segments in acs.PRESET_SEGMENTS.values() for s in segments)


def f1_aging_subtotal(entries: Mapping[str, Any]) -> float | None:
    """F1-1 账龄区块审定合计 = Σ 各账龄行（未审 + AJE + RJE），取数顺序照页面 ``buildRow``。

    每行未审数：手工值优先；没有手工值且 F1-2 明细有行 ⇒ 取明细该段审定账龄合计（页面
    ``hasDetail ? crossSheetCurrent``）；都没有 ⇒ 0。AJE / RJE 只有手工值（缺 ⇒ 0）。
    账龄行既没有手工键、F1-2 明细也没有行 ⇒ None（区块为空，不产出）。

    🔴 2026-12-22 修一条恒不产出的门禁勾稽：原先只认手工逐格键，而审计师不改数时这些键根本不落库
    （页面直接用明细聚合）⇒ 真实 7 个有 F1 底稿的项目 F1-2 明细都在、`f1.tb_diff` 却 7/7 恒不产出，
    它在门禁 blocking 白名单里。
    有明细时，不属于任何账龄预设段、明细里也没有的手工行（如演练写进去的 ``r1``）不计：页面账龄行只来自账龄
    配置的段，这种行页面不显示、不进合计（已删【测试】安徽页面链路项目实测有这类键，计入会多出 120,000）。
    局限：页面只汇总当前账龄配置的段，后端拿不到项目配置；明细里残留切换前的旧段、或手工键属于另一种
    预设的段时两边会不同，正常数据下两者一致。
    """
    manual, seen = _f1_manual_aging(entries)
    detail = _f1_detail_aging(entries)
    if not seen and detail is None:
        return None
    row_keys = list(dict.fromkeys([*(detail or {}), *seen]))
    if detail is not None:
        known = set(detail) | _known_segment_keys()
        row_keys = [k for k in row_keys if k in known]
    total = 0.0
    for row_key in row_keys:
        cell = manual.get(row_key, {})
        unadjusted = cell["currentUnadjusted"] if "currentUnadjusted" in cell else (detail or {}).get(row_key, 0.0)
        total += unadjusted + cell.get("currentAje", 0.0) + cell.get("currentRje", 0.0)
    return total


def f1_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F1-1 账龄审定合计 − TB 1123；账龄区块为空 / 试算表数两处都没有 ⇒ None。

    前端 ``trialBalanceDiff`` 是精确非零判定（无容差，W2 §1），但浮点求和会引入噪声 ⇒ 用页面显示级
    容差 0.005：分位级差异（如 0.01）照抓，双精度噪声（1e-10 级）不误报（D4/D7 浮点事实先例）。
    试算表数：实时 TB 1123 优先；取不到时页面保存的 ``F1-adj-trial-balance-amount`` 优先，没有则用公式推送
    写入的 ``F1-1-tb-amount``（:func:`resolve_tb_side`）。
    """
    aging_total = f1_aging_subtotal(entries)
    tb, tb_item, note = resolve_tb_side(
        [(item, _scalar(entries, item)) for item in (_F1_TB_SAVED_ITEM, _F1_TB_PUSHED_ITEM)],
        _tb_total(tb_rows, "1123"), "TB 1123", pushed_item=_F1_TB_PUSHED_ITEM)
    if aging_total is None or tb is None:
        return None
    diff = _r(aging_total - tb)
    ok = abs(diff) <= 0.005
    source = "（取公式推送的试算表数）" if tb_item == _F1_TB_PUSHED_ITEM else ""
    return _quiet(CHECK_F1_TB_DIFF, ok, diff,
                  f"F1-1 账龄审定合计 {aging_total:,.2f} 与试算平衡表 1123 {tb:,.2f}{source}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}{note}")


def f1_balance_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F1-3 Σ借 − Σ贷；无行 ⇒ None。前端 ``debitTotal === creditTotal`` 精确相等（F 循环唯一无容差）。"""
    return _balance_check(CHECK_F1_BALANCE, entries, "F1-aje-rows", "F1-3 调整分录", exact=True)


# ── F3 应付票据 ────────────────────────────────────────────────────────────────


def _f3_closing_adjusted(row: Mapping[str, Any]) -> float:
    """``computeRow`` 同式：期末未审 = 期初未审 + 本期贷方 − 本期借方（贷方科目）；审定 = 未审 + AJE + RJE。"""
    closing_unadj = (parse_num(row.get("openingUnadjusted")) + parse_num(row.get("periodCredit"))
                     - parse_num(row.get("periodDebit")))
    return closing_unadj + parse_num(row.get("closingAje")) + parse_num(row.get("closingRje"))


def f3_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F3-1 审定合计 − TB 2201；实时 TB 优先，取不到时页面手工值 → 推送键（:func:`resolve_tb_side`）。"""
    rows = _data_rows(_json_rows(entries, "F3-1-adj-rows"))
    tb, tb_item, note = resolve_tb_side(
        [(item, _scalar(entries, item)) for item in ("F3-1-adj-tb-2201", "F3-1-tb-amount")],
        _tb_total(tb_rows, "2201"), "TB 2201", pushed_item="F3-1-tb-amount")
    if not rows or tb is None:
        return None
    total = _r(sum(_f3_closing_adjusted(r) for r in rows))
    diff = _r(total - tb)
    ok = abs(diff) <= _F3_TB_TOL
    return _quiet(CHECK_F3_TB_DIFF, ok, diff,
                  f"F3-1 审定合计 {total:,.2f} 与试算平衡表 2201 {tb:,.2f}（{tb_item}）"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}{note}")


def f3_balance_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F3-3 Σ借 − Σ贷，``< 0.01`` 严格小于；无行 ⇒ None。"""
    return _balance_check(CHECK_F3_BALANCE, entries, "F3-3-rows", "F3-3 调整分录")


# ── F4 应付账款 ────────────────────────────────────────────────────────────────


def _f4_section_totals(entries: Mapping[str, Any], item: str) -> tuple[float, float] | None:
    """一分类区块的（期初审定合计, 期末审定合计）；无行 ⇒ None。

    期初 = Σ(openingUnadjusted + openingAje + openingRje)；期末 = Σ(closingUnadjusted + closingAje
    + closingRje)，closingUnadjusted 直读 stored 列（migrateF4AdjRows 缺列时 legacyClosing 会落进
    stored 行），缺列按 0。🔴 期末不复现 F4-2 明细聚合覆盖（closingFromDetail）⇒ F4-2 有明细且
    页面用聚合值时，本页面的期末合计可能与页面不同（局限，docstring 已声明，W2 §5）。
    """
    rows = _data_rows(_json_rows(entries, item))
    if not rows:
        return None
    opening = sum(parse_num(r.get("openingUnadjusted")) + parse_num(r.get("openingAje"))
                  + parse_num(r.get("openingRje")) for r in rows)
    closing = sum(parse_num(r.get("closingUnadjusted")) + parse_num(r.get("closingAje"))
                  + parse_num(r.get("closingRje")) for r in rows)
    return opening, closing


def f4_cross_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F4-1 性质 vs 账龄，期初 / 期末两段各自 ``< 0.005`` AND；任一区块无行 ⇒ None。

    前端 ``crossCheckPassed = openingCrossCheckPassed && closingCrossCheckPassed``（W2 §5）。
    diff 记两段差额中较大绝对值。
    """
    nature = _f4_section_totals(entries, "F4-1-adj-nature-rows")
    aging = _f4_section_totals(entries, "F4-1-adj-aging-rows")
    if nature is None or aging is None:
        return None
    opening_diff = _r(nature[0] - aging[0])
    closing_diff = _r(nature[1] - aging[1])
    ok = abs(opening_diff) < _CROSS_TOL and abs(closing_diff) < _CROSS_TOL
    worst = opening_diff if abs(opening_diff) >= abs(closing_diff) else closing_diff
    return _quiet(CHECK_F4_CROSS, ok, worst,
                  f"F4-1 按性质与按账龄审定合计交叉验证（期初差 {opening_diff:,.2f}、"
                  f"期末差 {closing_diff:,.2f}）"
                  f"{' 一致' if ok else ' 超 0.005，两口径须核对一致'}")


def f4_balance_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F4-3 Σ借 − Σ贷，``< 0.01`` 严格小于；无行 ⇒ None。"""
    return _balance_check(CHECK_F4_BALANCE, entries, "F4-3-rows", "F4-3 调整分录")


# ── F5 营业成本 ────────────────────────────────────────────────────────────────


def _f5_grand_totals(entries: Mapping[str, Any]) -> tuple[float, float] | None:
    """F5-1 审定表两区合计的（本期审定, 上期审定）；两区都没有行 ⇒ None。"""
    totals = [0.0, 0.0]
    has_row = False
    for item in ("F5-1-adj-main-rows", "F5-1-adj-other-rows"):
        rows = _data_rows(_json_rows(entries, item))
        if not rows:
            continue
        has_row = True
        totals[0] += sum(parse_num(r.get("currentUnadjusted")) + parse_num(r.get("currentAje"))
                         + parse_num(r.get("currentRje")) for r in rows)
        totals[1] += sum(parse_num(r.get("priorUnadjusted")) + parse_num(r.get("priorAje"))
                         + parse_num(r.get("priorRje")) for r in rows)
    if not has_row:
        return None
    return _r(totals[0]), _r(totals[1])


def f5_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F5-1 审定合计 − TB 6401+6402；实时 TB 优先，取不到时页面手工值 → 推送键（:func:`resolve_tb_side`）。"""
    totals = _f5_grand_totals(entries)
    tb, tb_item, note = resolve_tb_side(
        [(item, _scalar(entries, item)) for item in ("F5-1-adj-tb-6401", "F5-1-tb-amount")],
        _tb_total(tb_rows, "6401", "6402"), "TB 6401+6402", pushed_item="F5-1-tb-amount")
    if totals is None or tb is None:
        return None
    diff = _r(totals[0] - tb)
    ok = abs(diff) <= _F5_TB_TOL
    return _quiet(CHECK_F5_TB_DIFF, ok, diff,
                  f"F5-1 审定合计 {totals[0]:,.2f} 与试算平衡表 6401+6402 {tb:,.2f}（{tb_item}）"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}{note}")


def f5_prior_tb_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F5-1 上期审定合计 − TB 6401 上期；无上期条目 / 上期 TB 为 0（没录）⇒ None（W2 §8）。"""
    totals = _f5_grand_totals(entries)
    tb = _scalar(entries, "F5-1-adj-tb-6401-prior")
    if totals is None or tb is None or tb == 0:
        return None
    diff = _r(totals[1] - tb)
    ok = abs(diff) <= _F5_TB_TOL
    return _quiet(CHECK_F5_PRIOR_TB, ok, diff,
                  f"F5-1 上期审定合计 {totals[1]:,.2f} 与试算平衡表 6401 上期 {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}")


def f5_balance_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """F5-4 Σ借 − Σ贷，``< 0.01`` 严格小于；无行 ⇒ None。"""
    return _balance_check(CHECK_F5_BALANCE, entries, "F5-4-rows", "F5-4 调整分录")


# ── 科目分派 ───────────────────────────────────────────────────────────────────

def f1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """F1 的 Check_Producer（``formula_subjects.SUBJECTS["F1"].check_producer``）。"""
    out = [f1_tb_diff_check(entries, tb_rows), f1_balance_check(entries, tb_rows)]
    return [c for c in out if c is not None]


def f3_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """F3 的 Check_Producer。"""
    out = [f3_tb_diff_check(entries, tb_rows), f3_balance_check(entries, tb_rows)]
    return [c for c in out if c is not None]


def f4_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """F4 的 Check_Producer。"""
    out = [f4_cross_check(entries, tb_rows), f4_balance_check(entries, tb_rows)]
    return [c for c in out if c is not None]


def f5_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """F5 的 Check_Producer。"""
    out = [f5_tb_diff_check(entries, tb_rows), f5_prior_tb_check(entries, tb_rows),
           f5_balance_check(entries, tb_rows)]
    return [c for c in out if c is not None]


EXTRA_CHECK_IDS = (CHECK_F1_TB_DIFF, CHECK_F1_BALANCE, CHECK_F3_TB_DIFF, CHECK_F3_BALANCE,
                   CHECK_F4_CROSS, CHECK_F4_BALANCE, CHECK_F5_TB_DIFF, CHECK_F5_PRIOR_TB, CHECK_F5_BALANCE)