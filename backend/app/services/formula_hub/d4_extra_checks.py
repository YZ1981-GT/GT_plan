"""D4 营业收入的后端勾稽（spec d4-formula-second-tier，2026-12-16）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d5_extra_checks`）与试算表行
``tb_rows``；:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["D4"].check_producer`` 的产出入口
（经 ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

四条勾稽（全部 ``warn=False``，只进运行记录与公式中心、不新增推送告警，同 D5 样板）：

* :func:`tb_6001_check` / :func:`tb_6051_check`：D4-2 / D4-3 明细合计本期审定 − 试算表 6001 / 6051
  （元数据 ``d4-2.tb-check`` / ``d4-3.tb-check``），前端权威 ``useD4RevenueDetail.verificationRow`` /
  ``useD4OtherRevenue.verificationRow``，``|diff| > 0.005`` 提示（页面 ``hasDifference`` 同阈值）；
* :func:`main_cross_check` / :func:`other_cross_check`：D4-1 审定表小计（未审+审计调整）− 明细合计
  （元数据 ``d4-1.main-cross-validation`` / ``d4-1.other-cross-validation``），前端权威
  ``useD4Adjudication.mainCrossValidation`` / ``otherCrossValidation``。

spec d4-value-coverage-and-gate-closure 批 D 追加（同 ``warn=False`` 留痕级）：

* :func:`grand_total_check`（``d4-1.grand-total``）：审定合计（两段小计审定和）−（TB 6001 + 6051），
  前端权威 ``useD4Adjudication.grandTotalRow`` / ``differenceRow``（difference-row 与 difference 行的
  TB 侧同源 ⇒ 一条勾稽覆盖两个元数据 id）；
* :func:`adj_vs_entries_check`（``d4-1.adj-vs-entries``）：D4-1 手工行逐行 AJE+RJE 合计 − D4-4 调整分录
  按科目分拆（贷−借）合计，前端权威 ``useD4Adjudication.adjustmentTotalsValidation`` / ``adjustmentTotals``；
* :func:`concentration_check`（``d4-9.concentration``）：D4-9 本期客户前 5 行金额 ÷ 本期销售总额 > 50%
  提示，前端权威 ``D4TabCustomerStructure.concentrationWarning``（总额 0 → null）；
* :func:`customer_price_check`（``d4-10.customer-price-abnormal``）：D4-10 逐行与均价 / 市价差异率
  ``|差| > 20%`` 按客户名归并，前端权威 ``D4TabCustomerPrice.abnormalCustomers``；
* :func:`product_price_check`（``d4-11.product-price-abnormal``）：D4-11 逐行与定价表 / 市价差异率
  ``|差| > 10%`` 按品种归并，前端权威 ``D4TabProductPrice.abnormalProducts``；
* :func:`note_reconcile_check`（``note.report-reconcile``）：明细审定合计 − 附注披露表试算表缓存收入合计
  （``D4-disc-*-tb-balances``，``|diff| > 0.01`` 提示），前端权威 ``useD4Disclosure.reportReconcile``。

D4-1 小计 = 派生行（D4-2/D4-3 按产品/项目归并，经 :mod:`d4_adjudication` 同口径重算）+ 手工行
（``D4-1-rows`` 里 ``source != 'tb'`` 的行，按科目码归段：6051 前缀 = 其他、其余 = 主营，与前端
``sections`` computed 同规则）；派生行按名去重（同名手工行让位，前端 ``labelKey`` 同构）。
``source == 'tb'`` 的行是落库副本、跳过（防双计）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d4_adjudication as m

# 🔴 导入顺序即依赖顺序：checklist_aggregates ↔ checklist_value_sources 互相导入，
# 先经 checklist_value_sources 进入才能完成初始化（直接 import checklist_aggregates 会循环 ImportError）
from app.services.formula_hub.checklist_value_sources import _SUMMARY_ROW_ID  # noqa: F401 确保初始化
from app.services.formula_hub.checklist_aggregates import _rows_of

CHECK_TB_6001 = "d4.tb_6001"
CHECK_TB_6051 = "d4.tb_6051"
CHECK_MAIN_CROSS = "d4.main-cross"
CHECK_OTHER_CROSS = "d4.other-cross"
#: spec d4-value-coverage-and-gate-closure 批 D：D4-1 审定合计勾稽 ×2 + 客户/价格异常 ×3 + 附注报表校对
CHECK_GRAND_TOTAL = "d4-1.grand-total"
CHECK_ADJ_VS_ENTRIES = "d4-1.adj-vs-entries"
CHECK_CONCENTRATION = "d4-9.concentration"
CHECK_CUSTOMER_PRICE = "d4-10.customer-price-abnormal"
CHECK_PRODUCT_PRICE = "d4-11.product-price-abnormal"
CHECK_NOTE_RECONCILE = "note.report-reconcile"
EXTRA_CHECK_IDS = (CHECK_TB_6001, CHECK_TB_6051, CHECK_MAIN_CROSS, CHECK_OTHER_CROSS,
                   CHECK_GRAND_TOTAL, CHECK_ADJ_VS_ENTRIES, CHECK_CONCENTRATION,
                   CHECK_CUSTOMER_PRICE, CHECK_PRODUCT_PRICE, CHECK_NOTE_RECONCILE)

#: 试算表核对容差（页面 ``Math.abs(diff) > 0.005`` 提示，等于容差不报）
_TB_TOL = 0.005
#: 审定表 ↔ 明细交叉核对容差（前端 ``BALANCE_TOLERANCE``，``>`` 才报）
_CROSS_TOL = m.TOLERANCE
#: 审定表行清单键（新模型；旧键 ``D4-1-adj-rows`` 只在前端迁移路径命中，推送快照里没有）
_ADJ_ROWS_ITEM = "D4-1-rows"
#: tb_rows 里的科目码藏在 key（``D4-note-6001``）
_KEY_SEP = "-"
_MAIN_CODE = "6001"
_OTHER_CODE = "6051"
#: 附注披露表的试算表缓存条目（``d4_analysis_follow.DISC_CACHE_ITEMS``；两表同一份数、任一在即可比）
_DISC_CACHE_ITEMS = ("D4-disc-listed-tb-balances", "D4-disc-soe-tb-balances")
#: 附注报表校对容差（前端 ``Math.abs(diff) > 0.01`` 才标红）
_NOTE_TOL = 0.01
#: D4-9 前 5 名集中度阈值（前端 ``ratio > 0.5`` 才提示）
_CONCENTRATION_RATIO = 0.5
#: D4-10 客户价格异常阈值（``ABNORMAL_THRESHOLD = 0.2``，``>`` 才算异常）
_CUSTOMER_PRICE_TOL = 0.2
#: D4-11 产品价格异常阈值（``ABNORMAL_THRESHOLD = 0.1``，``>`` 才算异常）
_PRODUCT_PRICE_TOL = 0.1
#: 前端 ``labelKey`` 同构：折叠全部空白后比较（同名手工行让位派生行）


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _label_key(label: Any) -> str:
    return "".join(str(label or "").split())


def _tb_ending(tb_rows: list[dict] | None, code: str) -> float | None:
    """试算表某科目的本期发生额（损益类口径，推送传入的 ``tb_rows`` 已是该口径）；取不到 ⇒ None。"""
    if not tb_rows:
        return None
    suffix = _KEY_SEP + code
    for row in tb_rows:
        key = str(row.get("key") or "")
        if not key.endswith(suffix) or row.get("is_total") or row.get("contra"):
            continue
        if not row.get("ending_resolved"):
            return None
        return float(row.get("ending") or 0)
    return None


# ── D4-2 / D4-3 明细合计 ↔ 试算表（verificationRow） ────────────────────────


def _tb_check(check_id: str, entries: Mapping[str, Any], tb_rows: list[dict] | None, item: str,
              code: str, label: str) -> dict[str, Any] | None:
    rows = _rows_of(entries, item)
    if not rows:
        return None  # 明细没有行 ⇒ 无从比较
    tb = _tb_ending(tb_rows, code)
    if tb is None:
        return None  # 试算表没取到 / 没有该科目行 / 没解析到数
    model = m.aggregates_from_remarks(entries)
    section = "main" if code == _MAIN_CODE else "other"
    mine = float(model["total"][section]["currentAudited"])
    diff = round(mine - tb, 2)  # round 到分再比容差（同 ``_cross_check``：防亚分浮点噪声报假差异）
    ok = abs(diff) <= _TB_TOL  # 页面 |diff| > 0.005 才提示，等于容差算一致
    return _quiet(check_id, ok, diff,
                  f"{item} 合计本期审定 {mine:,.2f} 与试算表 {code} {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


def tb_6001_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-2 明细合计本期审定 − 试算表 6001（前端 ``useD4RevenueDetail.verificationRow``）。"""
    return _tb_check(CHECK_TB_6001, entries, tb_rows, m.MAIN_ITEM, _MAIN_CODE, "主营业务收入")


def tb_6051_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-3 明细合计本期审定 − 试算表 6051（前端 ``useD4OtherRevenue.verificationRow``）。"""
    return _tb_check(CHECK_TB_6051, entries, tb_rows, m.OTHER_ITEM, _OTHER_CODE, "其他业务收入")


# ── D4-1 小计 ↔ 明细交叉核对（mainCrossValidation / otherCrossValidation） ──


def _adj_rows(entries: Mapping[str, Any]) -> list[dict[str, Any]]:
    """审定表行清单（新模型键；金额随行落库，行对象缺金额字段时回落 per-field 键的旧路径没有——推送快照只有行清单）。"""
    return _rows_of(entries, _ADJ_ROWS_ITEM)


def _manual_rows(entries: Mapping[str, Any], section: str) -> list[dict[str, Any]]:
    """某段的审定表手工行：``source != 'tb'``（tb 是派生行落库副本，跳过防双计），按科目码归段。

    归段规则与前端 ``sections`` computed 一致：``accountCode`` 6051 前缀 = 其他段，其余（含 6001
    前缀与缺省）= 主营段（``isOtherRevenueCode`` / 无码手工行默认主营）。
    """
    out: list[dict[str, Any]] = []
    for row in _adj_rows(entries):
        if row.get("source") == "tb":
            continue
        code = str(row.get("accountCode") or "").strip()
        in_section = code.startswith(_OTHER_CODE) if section == "other" else not code.startswith(_OTHER_CODE)
        if in_section:
            out.append(row)
    return out


def _cross_check(check_id: str, entries: Mapping[str, Any], section: str, item: str) -> dict[str, Any] | None:
    """D4-1 小计（派生行 + 手工行，未审 + 审计调整）− 明细合计（审定口径）。

    原始差不先 round（round 会把亚分差吞掉），但比较用 round 到分的口径——页面金额本身
    就是分精度、其亚分差只是浮点噪声（1200.005 − 1200 = 0.005000000023…）；若直接比原始
    差，这类噪声会越过 0.005 容差报假差异（=0.005 的点受双精度表示限制，测试用 0.004 / 0.01 钉两侧）。
    """
    model = m.aggregates_from_remarks(entries)
    if not model[section]:
        return None  # 明细没有行 ⇒ 页面同点返回 null
    mine, _available = _subtotal(entries, section)
    detail_total = float(model["total"][section]["currentAudited"])
    diff = round(mine - detail_total, 2)
    ok = abs(diff) <= _CROSS_TOL  # 前端 Math.abs(diff) > BALANCE_TOLERANCE 才报
    name = "主营小计" if section == "main" else "其他小计"
    return _quiet(check_id, ok, diff,
                  f"D4-1 {name}（未审+审计调整）{mine:,.2f} 与 {item} 合计 {detail_total:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


def _subtotal(entries: Mapping[str, Any], section: str) -> tuple[float, bool]:
    """某段审定表小计的（未审 + 审计调整），返回 ``(值, 是否可用)``。

    = 派生行（:mod:`d4_adjudication` 同口径：主营 Σ月份+审计调整 / 其他 未审+调整，审定 = 两者和）
    + 手工行（行对象金额 ``currentUnadjusted`` + ``currentAje``，与前端 ``buildSubtotalRow`` 同字段）。
    该段既无明细也无手工行 ⇒ 不可用（调用方在明细无行时已先返回 None，这里的 available
    只兜「有明细必有派生行」的常规路径）。
    """
    model = m.aggregates_from_remarks(entries)
    detail = model["total"][section]
    available = bool(model[section])
    current_unadj = float(detail["currentUnadjusted"])
    current_aje = float(detail["currentAje"])
    # 派生行占用的行名（同名手工行让位，前端 labelKey 去重同构）
    derived_names = {_label_key(g["label"]) for g in model[section]}
    for row in _manual_rows(entries, section):
        if _label_key(row.get("label")) in derived_names:
            continue
        available = True
        current_unadj += float(row.get("currentUnadjusted") or 0)
        current_aje += float(row.get("currentAje") or 0)
    if not available:
        return 0.0, False
    return current_unadj + current_aje, True


def main_cross_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-1 主营小计 − D4-2 明细合计（前端 ``useD4Adjudication.mainCrossValidation``）。"""
    return _cross_check(CHECK_MAIN_CROSS, entries, "main", m.MAIN_ITEM)


def other_cross_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-1 其他小计 − D4-3 明细合计（前端 ``useD4Adjudication.otherCrossValidation``）。"""
    return _cross_check(CHECK_OTHER_CROSS, entries, "other", m.OTHER_ITEM)


# ── spec d4-value-coverage-and-gate-closure 批 D ─────────────────────────────


def _json_obj(entries: Mapping[str, Any], item: str) -> dict[str, Any]:
    """条目 → dict JSON（D4-9/10 与附注缓存是对象不是数组，``_rows_of`` 只认数组）；解析不出 ⇒ {}。"""
    raw = entries.get(item)
    if isinstance(raw, Mapping):
        remark = raw.get("remark")
    else:
        remark = raw
    if not isinstance(remark, str) or not remark.strip():
        return {}
    try:
        parsed = json.loads(remark)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _audited_total_by_section(entries: Mapping[str, Any]) -> dict[str, float] | None:
    """两段审定合计（未审 + 审计调整 + 重分类），前端 ``grandTotalRow`` 同构。

    = 派生行审定（:mod:`d4_adjudication` 口径：未审 + 审计调整，派生行 RJE 读回属逐格覆盖边缘、不镜像）
    + 手工行（``currentUnadjusted + currentAje + currentRje``，同名让位规则同 :func:`_subtotal`）。
    两段都无行 ⇒ None（无从比较）。
    """
    model = m.aggregates_from_remarks(entries)
    derived_names = {section: {_label_key(g["label"]) for g in model[section]} for section in ("main", "other")}
    out: dict[str, float] = {}
    any_section = False
    for section in ("main", "other"):
        total = float(model["total"][section]["currentAudited"])
        if model[section]:
            any_section = True
        for row in _manual_rows(entries, section):
            if _label_key(row.get("label")) in derived_names[section]:
                continue
            any_section = True
            total += (m.parse_num(row.get("currentUnadjusted")) + m.parse_num(row.get("currentAje"))
                      + m.parse_num(row.get("currentRje")))
        out[section] = total
    return out if any_section else None


def grand_total_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """审定合计 −（TB 6001 + 6051）（前端 ``grandTotalRow.currentAudited − trialBalanceRow.total``，
    即 ``d4-1.difference-row`` 的核对语义；difference 行的 TB 侧与本勾稽同源，一条覆盖两个元数据 id）。"""
    totals = _audited_total_by_section(entries)
    if totals is None:
        return None
    mine = totals["main"] + totals["other"]
    tb6001 = _tb_ending(tb_rows, _MAIN_CODE)
    tb6051 = _tb_ending(tb_rows, _OTHER_CODE)
    if tb6001 is None or tb6051 is None:
        return None  # 试算表没取到 / 科目行没解析到数 ⇒ 不产出
    diff = round(mine - (tb6001 + tb6051), 2)
    ok = abs(diff) <= _TB_TOL
    return _quiet(CHECK_GRAND_TOTAL, ok, diff,
                  f"D4-1 审定合计 {mine:,.2f} 与试算表 6001+6051 {(tb6001 + tb6051):,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


def adj_vs_entries_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-1 手工行逐行 AJE+RJE 合计 − D4-4 调整分录按科目分拆合计（前端 ``adjustmentTotalsValidation``）。

    D4-4 侧：金额 = 贷方 − 借方（收入是贷方科目），科目码（``accountName`` 优先、缺回落 ``accountCode``）
    含 6001 = 主营、含 6051 = 其他；AJE/RJE 合并比（前端两段的 ``aje + rje`` 对照，逐类差异不区分）。
    D4-1 侧：派生行审计调整（明细聚合）+ 手工行 ``currentAje + currentRje``（同名让位同 :func:`_subtotal`）。
    """
    model = m.aggregates_from_remarks(entries)
    left: dict[str, float] = {}
    any_section = False
    for section in ("main", "other"):
        derived_names = {_label_key(g["label"]) for g in model[section]}
        value = float(model["total"][section]["currentAje"])
        if model[section]:
            any_section = True
        for row in _manual_rows(entries, section):
            if _label_key(row.get("label")) in derived_names:
                continue
            any_section = True
            value += m.parse_num(row.get("currentAje")) + m.parse_num(row.get("currentRje"))
        left[section] = value
    if not any_section:
        return None  # 审定表没有行 ⇒ 无从比较（页面同样返回 null）
    right: dict[str, float] = {"main": 0.0, "other": 0.0}
    for row in _rows_of(entries, "D4-4-rows"):
        code = str(row.get("accountName") or row.get("accountCode") or "")
        amount = m.parse_num(row.get("creditAmount")) - m.parse_num(row.get("debitAmount"))
        if _MAIN_CODE in code:
            right["main"] += amount
        elif _OTHER_CODE in code:
            right["other"] += amount
    diffs = {s: round(left[s] - right[s], 2) for s in ("main", "other")}
    bad = {s: d for s, d in diffs.items() if abs(d) > _CROSS_TOL}
    name = {"main": "主营", "other": "其他"}
    if bad:
        detail = "；".join(f"{name[s]}逐行调整合计 {left[s]:,.2f} 与 D4-4 调整分录 {right[s]:,.2f} 差 {d:,.2f}"
                           for s, d in bad.items())
        return _quiet(CHECK_ADJ_VS_ENTRIES, False, None, detail)
    return _quiet(CHECK_ADJ_VS_ENTRIES, True, None,
                  f"D4-1 逐行调整合计与 D4-4 调整分录一致（主营 {left['main']:,.2f}、"
                  f"其他 {left['other']:,.2f}）")


def _diff_rates(row: Mapping[str, Any], bench_a: str, bench_b: str) -> float:
    """行内对两个基准价的差异率绝对值取最大（前端 ``computedRows`` 同式：基准 0 时单价 >0 ⇒ 1，否则 0）。"""
    unit = m.parse_num(row.get("unitPrice"))
    out = 0.0
    for bench in (bench_a, bench_b):
        base = m.parse_num(row.get(bench))
        if base == 0:
            diff = 1.0 if unit > 0 else 0.0
        else:
            diff = abs((unit - base) / base)
        out = max(out, diff)
    return out


def concentration_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-9 前 5 名客户集中度 > 50% 提示（前端 ``D4TabCustomerStructure.concentrationWarning``：
    总额 0 → null；有本期客户数据就产出，超不超都留痕）。"""
    data = _json_obj(entries, "D4-9-data")
    current = data.get("current") if isinstance(data.get("current"), Mapping) else {}
    rows = [r for r in current.get("rows", []) if isinstance(r, Mapping)] if isinstance(current.get("rows"), list) else []
    if not rows:
        return None  # 没有本期客户行 ⇒ 无从比较
    total = m.parse_num(current.get("totalAmount"))
    if total == 0:
        return None  # 页面总额 0 → null
    top5 = sum(m.parse_num(r.get("amount")) for r in rows[:5])
    ratio = top5 / total
    ok = ratio <= _CONCENTRATION_RATIO
    return _quiet(CHECK_CONCENTRATION, ok, round(ratio, 4),
                  f"前 5 名客户集中度 {ratio * 100:.1f}%"
                  f"{'，未超警戒线' if ok else f'，超过 {_CONCENTRATION_RATIO * 100:.0f}% 警戒线'}")


def customer_price_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-10 客户价格异常（|单价−均价| 或 |单价−市价| 差异率 > 20% 按客户名归并；
    前端 ``D4TabCustomerPrice.abnormalCustomers``，回标 D4-9 是事件副作用不镜像）。"""
    data = _json_obj(entries, "D4-10-data")
    rows = [r for r in data.get("rows", []) if isinstance(r, Mapping)] if isinstance(data.get("rows"), list) else []
    if not rows:
        return None
    by_name: dict[str, float] = {}
    for row in rows:
        max_diff = max(_diff_rates(row, "avgPrice", "marketPrice"), 0.0)
        name = str(row.get("customer") or "").strip()
        if not name or max_diff <= _CUSTOMER_PRICE_TOL:
            continue
        by_name[name] = max(by_name.get(name, 0.0), max_diff)
    ok = not by_name
    if ok:
        return _quiet(CHECK_CUSTOMER_PRICE, True, None, f"D4-10 {len(rows)} 行与均价 / 市价差异均未超 20%")
    top = sorted(by_name.items(), key=lambda kv: -kv[1])[:3]
    detail = "、".join(f"{name} {diff * 100:.1f}%" for name, diff in top)
    return _quiet(CHECK_CUSTOMER_PRICE, False, round(max(by_name.values()), 4),
                  f"{len(by_name)} 个客户价格异常（>20%）：{detail}")


def product_price_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D4-11 产品价格异常（|单价−定价| 或 |单价−市价| 差异率 > 10% 按品种归并；
    前端 ``D4TabProductPrice.abnormalProducts``，条目是裸数组）。"""
    raw = entries.get("D4-11-data")
    remark = raw.get("remark") if isinstance(raw, Mapping) else raw
    rows: list[dict[str, Any]] = []
    if isinstance(remark, str) and remark.strip():
        try:
            parsed = json.loads(remark)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, list):
            rows = [r for r in parsed if isinstance(r, Mapping)]
    if not rows:
        return None
    by_name: dict[str, float] = {}
    for row in rows:
        max_diff = max(_diff_rates(row, "listPrice", "marketPrice"), 0.0)
        name = str(row.get("product") or "").strip()
        if not name or max_diff <= _PRODUCT_PRICE_TOL:
            continue
        by_name[name] = max(by_name.get(name, 0.0), max_diff)
    ok = not by_name
    if ok:
        return _quiet(CHECK_PRODUCT_PRICE, True, None, f"D4-11 {len(rows)} 行与定价 / 市价差异均未超 10%")
    top = sorted(by_name.items(), key=lambda kv: -kv[1])[:3]
    detail = "、".join(f"{name} {diff * 100:.1f}%" for name, diff in top)
    return _quiet(CHECK_PRODUCT_PRICE, False, round(max(by_name.values()), 4),
                  f"{len(by_name)} 个产品价格异常（>10%）：{detail}")


def note_reconcile_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """附注报表校对：明细审定合计 − 附注披露表试算表缓存收入合计（前端 ``useD4Disclosure.reportReconcile``，
    ``|diff| > 0.01`` 标红）。缓存是快照（``_refreshTime``），分项缺失 ⇒ 不记（宁缺勿造）；
    两张披露表（上市 / 国企）同一份数，任一缓存可解析即用。"""
    model = m.aggregates_from_remarks(entries)
    if not model["main"] and not model["other"]:
        return None  # 明细没有行 ⇒ 页面 hasDetail=false 不校对
    detail_audited = float(model["total"]["main"]["currentAudited"]) + float(model["total"]["other"]["currentAudited"])
    page_total: float | None = None
    for item in _DISC_CACHE_ITEMS:
        cache = _json_obj(entries, item)
        if "revenue_6001" in cache and "revenue_6051" in cache:
            page_total = m.parse_num(cache.get("revenue_6001")) + m.parse_num(cache.get("revenue_6051"))
            break
    if page_total is None:
        return None  # 披露表还没刷新过 / 分项缺失 ⇒ 无从比较
    diff = round(detail_audited - page_total, 2)
    ok = abs(diff) <= _NOTE_TOL
    return _quiet(CHECK_NOTE_RECONCILE, ok, diff,
                  f"明细审定合计 {detail_audited:,.2f} 与附注披露收入合计 {page_total:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}（审定表可能尚未发布到试算表）'}")


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D4 的 Check_Producer（``formula_subjects.SUBJECTS["D4"].check_producer``）。"""
    out = [tb_6001_check(entries, tb_rows), tb_6051_check(entries, tb_rows),
           main_cross_check(entries, tb_rows), other_cross_check(entries, tb_rows),
           grand_total_check(entries, tb_rows), adj_vs_entries_check(entries, tb_rows),
           concentration_check(entries, tb_rows), customer_price_check(entries, tb_rows),
           product_price_check(entries, tb_rows), note_reconcile_check(entries, tb_rows)]
    return [c for c in out if c is not None]