"""M 循环（股东权益）后端勾稽（2026-12-18，spec m-n-cycle-formula-second-tier-closure 波次 3）。

口径钉死表 ``tmp_mn_formula_review/CHECKS_FINAL.md``（波次 1 逐条读前端源码核实，§0/§5/§6 裁决）。
纯函数，输入是 checklist 快照 ``{条目: {remark, conclusion}}``（推送叠加层，同 :mod:`f_extra_checks`）；
科目分派入口 :func:`m6_subject_checks` 供 ``formula_subjects.SUBJECTS["M6"].check_producer`` 登记。

不读 ``tb_rows``：M 循环勾稽纪律是「只读 responses 标量、不取试算表」（design §3.3，note_direct
``entry_checks`` 传 ``None``）；TB 侧核对由推送链路与旧 VR-M6-01（体系 A）覆盖。

一条产出（三态：任一侧缺数据不产出，宁缺勿造；CHECKS_FINAL §2 其余 12 条候选全部留 REALTIME）：

* :func:`m6_adjudication_vs_detail_check`：M6-1 期末审定数 − M6-2 结转后期末未分配利润，
  ``|diff| < 1``（前端 ``useM6CrossSheet.MATCH_THRESHOLD = 1`` 严格小于）。
  左值：元数据权威 ``useM6CrossSheet.adjudicationVsDetail`` 读 ``M6-M6-1-end-audited``（期末审定数），该键
  全前端只有读没有写 ⇒ 改读同义的活键 ``M6-1-total-audited``（审定合计 = 未审 + AJE + RJE，
  ``useM6Adjudication.saveAdjudication`` 在审定数变化时落库；M6-2 页签的核对 ``M6TabDetail.crossValidation``
  读的也是它）。右值：按 M6-2 明细行现算（``useM6Detail.distributionSummary.retainedEnd``），没有明细行时
  才用明细页「保存」写的 ``M6-M6-2-retained-end``。
  🔴 2026-12-22 修两处：①左值原取 ``M6-1-total-endBalance``（期初 + 贷方 − 借方，不含调整），与右值的审定口径
  不同，有调整就差出调整额；②右值只认明细页点「保存」才写的标量，审计师逐格录入后不点保存，页面照常显示
  核对结果，门禁却取不到或取到旧值；原「右值缺 ⇒ 比审定合计与期末余额」的回退比的是同一张表的两列，
  差额就是调整合计，不是两张表对不上，已删除。

``warn=False``：只进运行记录与公式中心，不新增推送告警（同 F/D 系先例）；diff 保留 2 位。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import js_or_zero

CHECK_M6_ADJ_VS_DETAIL = "m6.adjudication_vs_detail"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (CHECK_M6_ADJ_VS_DETAIL,)

#: M6 审定↔明细勾稽容差（前端 ``useM6CrossSheet.MATCH_THRESHOLD = 1``，``Math.abs(diff) < 1`` 严格小于）
_M6_ADJ_TOL = 1

#: 审定表期末审定数（审定合计 = 未审 + AJE + RJE；saveAdjudication 落库，见模块注释）
_M6_ADJ_LEFT_ITEM = "M6-1-total-audited"
#: 明细页「保存」写的结转后期末（M6TabDetail.handleSave）；只在没有明细行时用
_M6_SAVED_RETAINED_END_ITEM = "M6-M6-2-retained-end"
#: M6-2 明细行条目：``M6-2-row-{n}-data``，remark 是行 JSON（页面 ``_restoreRows`` 按前后缀收集）
_M6_DETAIL_ROW_PREFIX = "M6-2-row-"
_M6_DETAIL_ROW_SUFFIX = "-data"
#: 结转链各段的行分类（``useM6Detail.distributionSummary``）：期末 = 调整后期初 + 净利润 − 盈余公积 − 股利
_M6_BEGIN_CATEGORIES = ("retained-beginning", "prior-error", "policy-change")
_M6_PROFIT_CATEGORIES = ("net-profit",)
_M6_SURPLUS_CATEGORIES = ("statutory-surplus", "discretionary-surplus")
_M6_DIVIDEND_CATEGORIES = ("ordinary-dividend", "preferred-dividend", "other-distribution")


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _remark(entries: Mapping[str, Any], item: Any) -> Any:
    """条目的 remark：推送叠加层给 ``{remark, conclusion}``，门禁取数给 remark 本身。"""
    raw = entries.get(item)
    return raw.get("remark") if isinstance(raw, Mapping) else raw


def _scalar(entries: Mapping[str, Any], item: str) -> float | None:
    """标量条目 remark（前端 ``parseNum(remark)``）；条目缺 / 空白 / 非数值 ⇒ None（宁缺勿造）。"""
    text = _remark(entries, item)
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return float(text.strip())
    except ValueError:
        return None


def m6_detail_retained_end(entries: Mapping[str, Any]) -> float | None:
    """M6-2 结转后期末未分配利润，照页面 ``distributionSummary.retainedEnd`` 从明细行现算；没有明细行 ⇒ None。

    行审定数 = 未审 + AJE + RJE（页面 ``Number(x) || 0``）；公式行（``isFormula``，页面恢复后审定数为 0、
    金额不可编辑）不计；只汇总结转链用到的分类，「调整项目」等其余分类不进期末（与页面一致）。
    行解析同页面 ``_restoreRows``：JSON 解析失败或为 null 的条目跳过。
    """
    by_category: dict[str, float] = {}
    found = False
    for key in entries:
        item = str(key)
        if not (item.startswith(_M6_DETAIL_ROW_PREFIX) and item.endswith(_M6_DETAIL_ROW_SUFFIX)):
            continue
        text = _remark(entries, key)
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if row is None:
            continue
        found = True
        if not isinstance(row, dict) or row.get("isFormula"):
            continue
        amount = (js_or_zero(row.get("unadjustedAmount")) + js_or_zero(row.get("ajeAmount"))
                  + js_or_zero(row.get("rjeAmount")))
        category = str(row.get("category") or "adjustment")
        by_category[category] = by_category.get(category, 0.0) + amount
    if not found:
        return None

    def total(categories: tuple[str, ...]) -> float:
        return sum(by_category.get(c, 0.0) for c in categories)

    return (total(_M6_BEGIN_CATEGORIES) + total(_M6_PROFIT_CATEGORIES)
            - total(_M6_SURPLUS_CATEGORIES) - total(_M6_DIVIDEND_CATEGORIES))


def m6_adjudication_vs_detail_check(entries: Mapping[str, Any],
                                   tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """M6-1 期末审定数 − M6-2 结转后期末未分配利润；任一侧缺 ⇒ None（三态）。

    右值按 M6-2 明细行现算，没有明细行才用明细页保存的结转后期末（消息里注明）。
    与旧 VR-M6-01 口径不同：本科审定链（M6-1 期末 vs M6-2 结转）vs 跨科汇总三角（期初+净利润−公积−股利），
    并存不退役（CHECKS_FINAL §4）。
    """
    left = _scalar(entries, _M6_ADJ_LEFT_ITEM)
    right = m6_detail_retained_end(entries)
    source = ""
    if right is None:
        right = _scalar(entries, _M6_SAVED_RETAINED_END_ITEM)
        source = "（取明细页保存的结转后期末）"
    if left is None or right is None:
        return None
    diff = left - right
    ok = abs(diff) < _M6_ADJ_TOL
    return _quiet(CHECK_M6_ADJ_VS_DETAIL, ok, diff,
                  f"M6-1 期末审定数 {left:,.2f} 与 M6-2 结转后期末未分配利润 {right:,.2f}{source}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}")


# ── 科目分派 ───────────────────────────────────────────────────────────────────

def m6_subject_checks(entries: Mapping[str, Any],
                      tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """M6 的 Check_Producer（``formula_subjects.SUBJECTS["M6"].check_producer``）。

    其余 M 科目不产出：M1/M3/M7/M8/M10 全 0（三态不产出）、M2 旧 VR-M2-01 同口径覆盖不建、
    M4/M5/M9/M10 无候选（CHECKS_FINAL §2/§5）。
    """
    out = [m6_adjudication_vs_detail_check(entries, tb_rows)]
    return [c for c in out if c is not None]