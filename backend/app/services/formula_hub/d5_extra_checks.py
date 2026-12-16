"""D5 应收款项融资的后端勾稽（2026-12-16，用户拍板 P1a：公式中心「只在页面算」条目前两条补后端值）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d1_extra_checks`）与试算表行
``tb_rows``；:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["D5"].check_producer`` 的产出入口
（经 ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

* :func:`tb_diff_check`：D5-1 试算平衡表数核对（元数据 ``d5-1.trial-balance-diff``）——
  公允价值合计审定数（期末）− 试算表 1124 审定数（期末），前端权威 ``useD5Adjudication.trialBalanceDiff``
  （只比期末；手工 TB 格 ``D5-1-tb-amount`` 优先，其次 render 下发口径，后端这里用推送传入的 ``tb_rows``）；
* :func:`check_balance_check`：D5-3 调整分录借贷平衡（元数据 ``d5-3.check-balance``）——
  Σ借方 − Σ贷方，``|diff| < 0.01`` 为平衡，前端权威 ``useD5Adjustment.checkBalance``；
* :func:`oci_diff_check`：D5-4 公允价值测算覆盖核对（元数据 ``d5-4.oci-diff``，2026-12-16 批 3）——
  D5-2 期末审定合计 − D5-4 票面金额合计，前端权威 ``useD5FairValue.ociDiffMessage``
  （``|diff| < 0.01`` 不产出；D5-4 没有行不产出，此时 OCI 走手工录入）；
* :func:`rate_reasonability_check`：D5-4 贴现利率合理性预警（元数据 ``d5-4.rate-reasonability``，批 3）——
  逐行 |贴现利率 − 按票面加权平均利率| > 0.02（200bp）预警，前端权威
  ``useD5FairValue.rateReasonabilityWarnings``（无利率行 / 加权平均为 0 / 没有偏离行 ⇒ ok=True）。

``warn=False``：只进运行记录与公式中心，不新增推送告警（同 D1 ``_quiet``）；两侧缺一无从比较的项不产出。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d5_adjudication as m
from app.services.formula_push.js_compat import parse_num

CHECK_TB_DIFF = "d5.tb_diff"
CHECK_BALANCE = "d5.check_balance"
CHECK_OCI_DIFF = "d5.oci_diff"
CHECK_RATE_REASONABILITY = "d5.rate_reasonability"
#: 借贷平衡容差（前端 ``Math.abs(balanceDiff) < 0.01``）
_BALANCE_TOL = 0.01
#: 试算表核对容差（与 :mod:`d5_adjudication` 小计核对同口径）
_TB_TOL = 0.01
#: 覆盖核对容差（前端 ``Math.abs(diff) < 0.01``）与利率预警阈值（前端 ``threshold = 0.02``，200bp）
_OCI_DIFF_TOL = 0.01
_RATE_THRESHOLD = 0.02
ADJUSTMENT_ITEMS = ("D5-3-rows",)


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _quiet_ratio(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    """比率口径的勾稽结果：``diff`` 保留 4 位（金额口径 :func:`_quiet` 保留 2 位）。"""
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 4), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]]:
    if not remark or not isinstance(remark, str):
        return []
    try:
        data = json.loads(remark)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


# ── D5-1 试算平衡表数核对（trialBalanceDiff） ─────────────────────────────


def tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """公允价值合计审定数（期末）− 试算表 1124（期末审定）；试算表没取到 / 没有 1124 行 / 明细没行 ⇒ None。

    前端 ``trialBalanceDiff`` 只比期末（期初在页面上单列差异行、不是这条勾稽）；审定表模型不完整
    （D5-2 还没有行）时公允价值合计取手工格，与试算表核对没有意义 ⇒ 不产出（同 :func:`d5_adjudication.gap_reason`
    的「明细表还没有行」）。
    """
    if not tb_rows:
        return None
    model = m.totals_from_remarks(entries)
    if not model["hasDetail"]:
        return None
    gross = next((r for r in tb_rows if not r.get("is_total") and not r.get("contra")), None)
    if gross is None or not gross.get("ending_resolved"):
        return None
    mine = float(model["fairValueTotal"]["current"]["audited"])
    tb = float(gross.get("ending") or 0)
    diff = round(mine - tb, 2)
    ok = abs(diff) < _TB_TOL
    return _quiet(CHECK_TB_DIFF, ok, diff,
                  f"D5-1 公允价值合计期末审定 {mine:,.2f} 与试算表 1124 {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── D5-3 调整分录借贷平衡（checkBalance） ─────────────────────────────────


def check_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ 借方金额 − Σ 贷方金额，``|diff| < 0.01`` 为平衡；D5-3 没有分录行 ⇒ None（无从比较）。

    前端 ``checkBalance`` 对空数组返回 0/0/平衡，这里没有行时不产出（运行记录里没这条比「平衡」更诚实）。
    """
    rows: list[dict[str, Any]] = []
    for item in ADJUSTMENT_ITEMS:
        rows.extend(_json_rows(entries.get(item)))
    if not rows:
        return None
    debit = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = round(debit - credit, 2)
    ok = abs(diff) < _BALANCE_TOL
    return _quiet(CHECK_BALANCE, ok, diff,
                  f"D5-3 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── D5-4 公允价值测算覆盖核对（ociDiffMessage）与利率合理性预警（rateReasonabilityWarnings） ──


def _fair_value_rows(entries: Mapping[str, Any]) -> list[dict[str, Any]]:
    return _json_rows(entries.get(m.FAIR_VALUE_ITEM))


def oci_diff_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """D5-2 期末审定合计 − D5-4 票面金额合计；``|diff| < 0.01`` / D5-4 没有行 ⇒ None（前端不提示）。

    前端 ``ociDiffMessage`` 对 D5-2 侧 JSON 解析失败按 0 继续（差额成负、提示「票面多录」）；
    后端宁缺勿造：明细快照读不出行 ⇒ 不产出。
    """
    fv_rows = _fair_value_rows(entries)
    if not fv_rows:
        return None  # 本表还没有行：D5-1 公允价值变动走手工录入，不提示（同前端 rows.length === 0）
    # 🔴 前端 ociDiffMessage 对原始行直接 parseNum(row.endAudited)（行上的原始列）；m.detail_rows 返回的
    # dict 只含 ClassSpec 映射后的键（"T"），没有原始列 ⇒ 直接读原始行 JSON，与前端同列
    detail = _json_rows(entries.get(m.DETAIL_ITEM))
    if not detail:
        return None
    d52_total = sum(parse_num(r.get("endAudited")) for r in detail)
    face_total = sum(parse_num(r.get("faceValue")) for r in fv_rows)
    diff = round(d52_total - face_total, 2)
    if abs(diff) < _OCI_DIFF_TOL:
        return None
    if diff > 0:
        message = (f"D5-4 票面合计 {face_total:,.2f} 比 D5-2 期末审定合计 {d52_total:,.2f} 少 {diff:,.2f}："
                   f"这部分明细没有测算公允价值，按账面计入公允价值合计，不产生公允价值变动")
    else:
        message = (f"D5-4 票面合计 {face_total:,.2f} 比 D5-2 期末审定合计 {d52_total:,.2f} 多 {-diff:,.2f}："
                   f"请检查票面金额是否录错或重复测算")
    return _quiet(CHECK_OCI_DIFF, False, diff, message)


def rate_reasonability_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """逐行 |贴现利率 − 按票面加权平均利率| > 0.02（200bp）预警；D5-4 没有行 ⇒ None（无从比较）。

    前端 ``rateReasonabilityWarnings``：只有票面与利率都 > 0 的行参与加权平均；平均利率为 0（没有可比基准）
    不预警；有利率但零票面的行仍参与偏离比对。ok = 没有预警行；``diff`` 记最大偏离度（4 位，比率口径）。
    """
    fv_rows = _fair_value_rows(entries)
    if not fv_rows:
        return None
    total_face = 0.0
    weighted_rate = 0.0
    for row in fv_rows:
        face, rate = parse_num(row.get("faceValue")), parse_num(row.get("discountRate"))
        if face > 0 and rate > 0:
            total_face += face
            weighted_rate += face * rate
    avg_rate = weighted_rate / total_face if total_face > 0 else 0.0
    deviations = [abs(parse_num(r.get("discountRate")) - avg_rate) for r in fv_rows
                  if parse_num(r.get("discountRate")) > 0]
    worst = max(deviations) if deviations else 0.0
    warned = avg_rate > 0 and worst > _RATE_THRESHOLD
    if warned:
        message = (f"D5-4 有 {sum(1 for d in deviations if d > _RATE_THRESHOLD)} 行贴现利率偏离"
                   f"按票面加权平均利率（{avg_rate:.2%}）超过 200 个基点（最大 {worst:.2%}）")
    else:
        message = (f"D5-4 贴现利率与按票面加权平均利率（{avg_rate:.2%}）偏离均在 200 个基点以内"
                   if deviations else "D5-4 没有填贴现利率的行，利率预警无从比较")
    return _quiet_ratio(CHECK_RATE_REASONABILITY, not warned, worst, message)


EXTRA_CHECK_IDS = (CHECK_TB_DIFF, CHECK_BALANCE, CHECK_OCI_DIFF, CHECK_RATE_REASONABILITY)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D5 的 Check_Producer（``formula_subjects.SUBJECTS["D5"].check_producer``）。"""
    out = [tb_diff_check(entries, tb_rows), check_balance_check(entries),
           oci_diff_check(entries), rate_reasonability_check(entries)]
    return [c for c in out if c is not None]