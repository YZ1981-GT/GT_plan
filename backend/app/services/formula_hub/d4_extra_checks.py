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

D4-1 小计 = 派生行（D4-2/D4-3 按产品/项目归并，经 :mod:`d4_adjudication` 同口径重算）+ 手工行
（``D4-1-rows`` 里 ``source != 'tb'`` 的行，按科目码归段：6051 前缀 = 其他、其余 = 主营，与前端
``sections`` computed 同规则）；派生行按名去重（同名手工行让位，前端 ``labelKey`` 同构）。
``source == 'tb'`` 的行是落库副本、跳过（防双计）。
"""
from __future__ import annotations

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
EXTRA_CHECK_IDS = (CHECK_TB_6001, CHECK_TB_6051, CHECK_MAIN_CROSS, CHECK_OTHER_CROSS)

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


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D4 的 Check_Producer（``formula_subjects.SUBJECTS["D4"].check_producer``）。"""
    out = [tb_6001_check(entries, tb_rows), tb_6051_check(entries, tb_rows),
           main_cross_check(entries, tb_rows), other_cross_check(entries, tb_rows)]
    return [c for c in out if c is not None]