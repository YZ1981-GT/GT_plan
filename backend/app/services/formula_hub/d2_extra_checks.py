"""D2 应收账款的后端勾稽（spec formula-center-subject-rollout 批 8 / R8：第二档只做收益明确项）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d1_extra_checks` /
:mod:`d5_extra_checks`）；:func:`subject_checks` 与 :mod:`d2_note_main` 的 ``d2.tb_gap`` 合并后作为
``formula_subjects.SUBJECTS["D2"].check_producer`` 的产出（经 ``formula_push/bindings/tier_a.entry_checks``
调用，结果进运行记录 ``detail.checks``）。

* :func:`reconciliation_check`：D2-1 原值合计 ↔ D2-2 明细合计（元数据 ``d2-1.vs-d2-2``）——
  Σ明细期末审定 − D2-1 原值审定合计，前端权威 ``useD2CrossSheet.reconciliationDiff``
  （``|diff| ≤ 0.01`` 为平）；审定表模型不完整（D2-2 还没有行 / 有未分类行）时不产出；
* :func:`bad_debt_vs_ecl_check`：D2-3 坏账准备 ↔ D2-9 单项 ECL 应计提（元数据
  ``d2-1.bad-debt-vs-d2-9``）——D2-9 ΣshouldProvision − D2-3 三区期末审定小计，前端权威
  ``useD2CrossSheet.eclVsBadDebtDiff``（``|diff| ≤ 0.01`` 为平）；D2-9 没有行或 D2-3 没有小计行 ⇒ 不产出。
* :func:`adjustment_balance_check`：D2-4 调整分录借贷平衡（元数据 ``d2-4.balance-check``）——
  Σ``debitAmount`` − Σ``creditAmount``，前端权威 ``useD2Adjustment``（``BALANCE_TOLERANCE`` = 0.005，
  **严格小于**为平，同 D4-4 口径）；``D2-entry-rows`` 没有行 ⇒ 不产出。

同型但**不做**的（数据链断，见 ``tmp_formula_center_rollout/ROI_D2D3.md`` §三）：
``d2-3.ecl-difference``（前端比的是 D2-10 折扣法 ECL 测试总额，宿主 ``eclTestTotal`` 恒 0，同型复刻会把
「假一致」搬进运行记录）；``d2-11.reversal-vs-d2-3``（D2-3 侧本期转回无 checklist 聚合键）。
（``d2-4.balance-check`` 原剔除理由「D2-4 行不在 checklist responses」经 2026-12-17 真库核实**不成立**：
``D2-entry-rows`` 由 ``useD2Adjustment`` 经 saveItems 落 ``checklist_responses``，已补做见下。）

``warn=False``：只进运行记录与公式中心，不新增推送告警（告警仍由 :func:`d2_note_main.warnings` 出，文字不变）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d2_adjudication as model_mod
from app.services.formula_hub.d2_note_main import subject_checks as note_subject_checks
from app.services.formula_push.js_compat import parse_num

CHECK_VS_D2_2 = "d2.vs_d2_2"
CHECK_BAD_DEBT_VS_ECL = "d2.bad_debt_vs_d2_9"
CHECK_ADJUSTMENT_BALANCE = "d2.adjustment_balance"
#: 平/不平容差（前端两处均 ``Math.abs(diff) <= 0.01``）
_TOL = 0.01
#: D2-4 借贷平衡容差（前端 ``BALANCE_TOLERANCE`` = 0.005，**严格小于**为平，同 D4-4 口径）
_BALANCE_TOL = 0.005
#: D2-3 三区固定行（``isFixed`` 小计行；同前端 ``badDebtByCategory`` 取 fixedRow 的口径）
_BD_ITEMS = (("D2-bd-individual-rows", "单项计提"), ("D2-bd-aging-rows", "账龄组合"),
             ("D2-bd-customer-rows", "客户类型组合"))


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]]:
    if not remark or not isinstance(remark, str):
        return []
    try:
        data = json.loads(remark)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _verdict(diff: float) -> str:
    return " 一致" if abs(diff) <= _TOL else f" 差 {diff:,.2f}"


# ── D2-1 ↔ D2-2 明细合计核对（reconciliationDiff） ────────────────────────


def reconciliation_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ明细期末审定 − D2-1 原值审定合计；明细没有行 / 审定表模型不完整 ⇒ None（无从比较）。

    审定合计取 :func:`d2_adjudication.totals_from_remarks`（与附注 / ``d2.tb_gap`` 同一模型：明细有行时
    SUMIF 优先、手工兜底）；模型不完整（未分类行金额超容差 / 坏账没小计行）时不产出——
    此时页面差异提示本身建立在不全的合计上，运行记录里报「不平」会误导。
    """
    detail_rows = _json_rows(entries.get(model_mod.DETAIL_ITEM))
    if not detail_rows:
        return None
    model = model_mod.totals_from_remarks(entries)
    if model_mod.gap_reason(model) is not None:
        return None
    detail_total = sum(parse_num(r.get("currentAudited")) for r in detail_rows)
    adj_total = float(model["total"]["current"]["audited"])
    diff = round(detail_total - adj_total, 2)
    ok = abs(diff) <= _TOL
    return _quiet(CHECK_VS_D2_2, ok, diff,
                  f"D2-2 明细期末审定合计 {detail_total:,.2f} 与 D2-1 原值审定合计 {adj_total:,.2f}"
                  f"{_verdict(diff)}")


# ── D2-3 ↔ D2-9 坏账准备核对（eclVsBadDebtDiff） ─────────────────────────


def _fixed_current_audited(entries: Mapping[str, Any], item: str) -> float | None:
    """某区固定小计行的期末审定（没有固定行 / JSON 读不出 ⇒ None，不当 0）。"""
    for row in _json_rows(entries.get(item)):
        if row.get("isFixed"):
            return parse_num(row.get("currentAudited"))
    return None


def bad_debt_vs_ecl_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """D2-9 Σ应计提 − D2-3 三区期末审定小计；D2-9 没有行 / 任一区没有固定小计行 ⇒ None。

    D2-9 侧同前端 ``eclSingleTotal``：Σ``shouldProvision``（行上原始列，前端保存时经
    ``recalcSingleRow`` 落库；读不出按 0，与前端 ``parseNum`` 同口径）。
    """
    ecl_rows = _json_rows(entries.get("D2-ecl-single-rows"))
    if not ecl_rows:
        return None
    bd_total = 0.0
    for item, _label in _BD_ITEMS:
        value = _fixed_current_audited(entries, item)
        if value is None:
            return None  # 任一区没有固定小计行：模型不完整，不产出（同 gap_reason 的「没有小计行」）
        bd_total += value
    ecl_total = sum(parse_num(r.get("shouldProvision")) for r in ecl_rows)
    diff = round(ecl_total - bd_total, 2)
    ok = abs(diff) <= _TOL
    return _quiet(CHECK_BAD_DEBT_VS_ECL, ok, diff,
                  f"D2-9 单项 ECL 应计提合计 {ecl_total:,.2f} 与 D2-3 坏账准备期末审定小计 {bd_total:,.2f}"
                  f"{_verdict(diff)}")


# ── D2-4 调整分录借贷平衡（balanceDiff） ──────────────────────────────────


def adjustment_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ``debitAmount`` − Σ``creditAmount``；``D2-entry-rows`` 没有行 ⇒ None（无从比较）。

    前端权威 :func:`useD2Adjustment` 的 ``balanceDiff`` / ``isBalanced``（``BALANCE_TOLERANCE``
    = 0.005，**严格小于**为平，同 D4-4 口径；区别于 :data:`_TOL` 的 ≤0.01）。
    """
    rows = _json_rows(entries.get("D2-entry-rows"))
    if not rows:
        return None
    debit_total = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit_total = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = round(debit_total - credit_total, 2)
    ok = abs(diff) < _BALANCE_TOL
    verdict = "借贷平衡" if ok else f"借贷不平，差额 {diff:,.2f}"
    return _quiet(CHECK_ADJUSTMENT_BALANCE, ok, diff,
                  f"D2-4 调整分录借方合计 {debit_total:,.2f}、贷方合计 {credit_total:,.2f}，{verdict}")


EXTRA_CHECK_IDS = (CHECK_VS_D2_2, CHECK_BAD_DEBT_VS_ECL, CHECK_ADJUSTMENT_BALANCE)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D2 的 Check_Producer（``formula_subjects.SUBJECTS["D2"].check_producer``）。

    = :mod:`d2_note_main` 的 ``d2.tb_gap``（原样委托，行为不变）+ 本模块三条金额勾稽。
    """
    out = list(note_subject_checks(entries, tb_rows))
    out.extend(c for c in (reconciliation_check(entries), bad_debt_vs_ecl_check(entries),
                           adjustment_balance_check(entries)) if c is not None)
    return out