"""M 循环（股东权益）后端勾稽（2026-12-18，spec m-n-cycle-formula-second-tier-closure 波次 3）。

口径钉死表 ``tmp_mn_formula_review/CHECKS_FINAL.md``（波次 1 逐条读前端源码核实，§0/§5/§6 裁决）。
纯函数，输入是 checklist 快照 ``{条目: {remark, conclusion}}``（推送叠加层，同 :mod:`f_extra_checks`）；
科目分派入口 :func:`m6_subject_checks` 供 ``formula_subjects.SUBJECTS["M6"].check_producer`` 登记。

不读 ``tb_rows``：M 循环勾稽纪律是「只读 responses 标量、不取试算表」（design §3.3，note_direct
``entry_checks`` 传 ``None``）；TB 侧核对由推送链路与旧 VR-M6-01（体系 A）覆盖。

一条产出（三态：任一侧缺数据不产出，宁缺勿造；CHECKS_FINAL §2 其余 12 条候选全部留 REALTIME）：

* :func:`m6_adjudication_vs_detail_check`：M6-1 审定表期末 − M6-2 结转后期末，
  ``|diff| < 1``（前端 ``MATCH_THRESHOLD = 1`` 严格小于）。
  🔴 键重定向（CHECKS_FINAL §6 更正 1 方案 (a)）：页面读 ``M6-M6-1-end-audited``，但该键全前端
  只有读没有写、真库 0 行 ⇒ 改读审定表保存写入的活键 ``M6-1-total-endBalance``
  （``useM6Adjudication`` saveAdjudication 落库，两侧同源自同一次保存）；
  修前端写入缺口属前端算法改动，本 spec「明确不做」清单排除。

``warn=False``：只进运行记录与公式中心，不新增推送告警（同 F/D 系先例）；diff 保留 2 位。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CHECK_M6_ADJ_VS_DETAIL = "m6.adjudication_vs_detail"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (CHECK_M6_ADJ_VS_DETAIL,)

#: M6 审定↔明细勾稽容差（前端 ``useM6CrossSheet.MATCH_THRESHOLD = 1``，``Math.abs(diff) < 1`` 严格小于）
_M6_ADJ_TOL = 1

#: 审定表期末（活键：saveAdjudication 保存写入；页面读的 ``M6-M6-1-end-audited`` 无写入方，见模块注释）
_M6_ADJ_LEFT_ITEM = "M6-1-total-endBalance"
#: 明细表结转后期末（活键：M6TabDetail debouncedSave 保存写入）
_M6_ADJ_RIGHT_ITEM = "M6-M6-2-retained-end"
#: 审定合计（页面 ``totalRow.audited`` = Σ未审+ΣAJE+ΣRJE，**与期末审定是两列**）；明细期末缺失时的回退右值
_M6_ADJ_FALLBACK_LEFT_ITEM = "M6-1-total-audited"


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _scalar(entries: Mapping[str, Any], item: str) -> float | None:
    """标量条目 remark（前端 ``parseNum(remark)``）；条目缺 / 空白 / 非数值 ⇒ None（宁缺勿造）。"""
    raw = entries.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return float(text.strip())
    except ValueError:
        return None


def m6_adjudication_vs_detail_check(entries: Mapping[str, Any],
                                   tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """M6-1 审定表期末 − M6-2 结转后期末；两侧都缺 ⇒ None（三态）。

    与旧 VR-M6-01 口径不同：本科审定链（M6-1 期末 vs M6-2 结转）vs 跨科汇总三角（期初+净利润−公积−股利），
    并存不退役（CHECKS_FINAL §4）。

    🔴 回退口径（现扫真库后定，CHECKS_FINAL §6 方案 (a) 的补强）：右值键 ``M6-M6-2-retained-end`` 只由
    M6-2 明细页保存写入——真库全库 0 键、只有【测试】安徽 1 键（页面打开过明细页签）；左值键
    ``M6-1-total-endBalance`` 与 ``M6-1-total-audited`` 同由审定表保存写入、覆盖面一致。右值缺 ⇒ 回退比
    「审定合计 vs 审定表期末」，两者同源自同一次保存的合计行两列（未审+AJE+RJE vs 期初+贷−借），差异即
    真实勾稽差异（【测试】安徽：210,542,513.14 vs 212,442,513.14，差 1,900,000 正是要抓的「损益类调整
    不进未分配利润」缺陷形态）；两侧都缺才不产出。回退路径在 message 里注明，审计员可区分。
    """
    left = _scalar(entries, _M6_ADJ_LEFT_ITEM)
    right = _scalar(entries, _M6_ADJ_RIGHT_ITEM)
    if right is None:
        fallback = _scalar(entries, _M6_ADJ_FALLBACK_LEFT_ITEM)
        if left is None or fallback is None:
            return None
        diff = left - fallback
        ok = abs(diff) < _M6_ADJ_TOL
        return _quiet(CHECK_M6_ADJ_VS_DETAIL, ok, diff,
                      f"M6-1 审定表期末 {left:,.2f} 与审定合计 {fallback:,.2f}"
                      f"（明细结转后期末未保存，按审定合计回退比对）"
                      f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}")
    if left is None:
        return None
    diff = left - right
    ok = abs(diff) < _M6_ADJ_TOL
    return _quiet(CHECK_M6_ADJ_VS_DETAIL, ok, diff,
                  f"M6-1 审定表期末 {left:,.2f} 与 M6-2 结转后期末未分配利润 {right:,.2f}"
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