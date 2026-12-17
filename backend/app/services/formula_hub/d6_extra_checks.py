"""D6 合同资产的后端勾稽（spec d6-value-coverage-and-crosscheck R1，2026-12-17）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d5_extra_checks`）与试算表行
``tb_rows``；:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["D6"].check_producer`` 的产出入口
（经 ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

六条勾稽（全部 ``warn=False``，只进运行记录与公式中心、不新增推送告警，同 D5 样板）：

* :func:`tb_reconciliation_check`（``d6.tb_reconciliation``）：D6-3 明细期末审定合计 − D6-1 坏账准备
  **小计**（扣减「列示于其他非流动资产」之前，与页面 ``blockTotals.block2.subtotal`` 同锚），前端权威
  ``useD6ImpairmentDetail.reconciliation``；D6-3 无行不产出；
* :func:`reversal_vs_d63_check`（``d6.reversal_vs_d6_3``）：|Σ D6-9 转回 − Σ D6-3 转回列| < 0.01，
  前端权威 ``D6TabWriteoffCheck`` 勾稽校验；两区任一为空不产出；
* :func:`writeoff_vs_d63_check`（``d6.writeoff_vs_d6_3``）：同上核销列（前端同一校验分开记两条）；
* :func:`ecl_vs_impairment_check`（``d6.ecl_vs_impairment``）：D6-8 应计提合计（单项 + 组合，排除
  ``archived`` 行，同 ``d6_disclosure_extract.build_groups_end`` 口径）− D6-1 坏账准备小计，
  |diff| > 1 元视为重大（页面「差异>1元视为重大」），前端权威 ``useD6CrossSheet.eclVsImpairmentDiff``；
* :func:`check_balance_check`（``d6.check_balance``）：D6-4 Σ借 − Σ贷，|diff| < 0.01，前端权威
  ``useD6Adjustment.isBalanced``；无分录行不产出；
* :func:`tb_diff_check`（``d6.tb_diff``）：D6-1 净值合计期末审定 − 试算表三码合成（1141 − 1142 − 1231-05，
  与审定表锚点同码，``table_linkage.ADJUSTMENT_LINKED["D6"]``）；手工格 ``D6-1-tb-amount`` 非空优先
  （同前端 ``resolveTbAmountWithSeed`` 的手工优先）；试算表不可用 / 某码没解析到数 / D6-2 无行不产出。

D6-1 净值交叉验证（``d6-1.net-value-validation``）**不转**：两侧同源（审定表模型派生）恒真，留 REALTIME。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序即依赖顺序：checklist_aggregates ↔ checklist_value_sources 互相导入，
# 先经 checklist_value_sources 进入才能完成初始化（直接 import checklist_aggregates 会循环 ImportError）
from app.services.formula_hub.checklist_value_sources import _SUMMARY_ROW_ID  # noqa: F401 确保初始化
from app.services.formula_hub import d6_adjudication as m
from app.services.formula_hub.checklist_aggregates import _rows_of
from app.services.formula_push.js_compat import parse_num

CHECK_TB_RECONCILIATION = "d6.tb_reconciliation"
CHECK_REVERSAL_VS_D6_3 = "d6.reversal_vs_d6_3"
CHECK_WRITEOFF_VS_D6_3 = "d6.writeoff_vs_d6_3"
CHECK_ECL_VS_IMPAIRMENT = "d6.ecl_vs_impairment"
CHECK_BALANCE = "d6.check_balance"
CHECK_TB_DIFF = "d6.tb_diff"
EXTRA_CHECK_IDS = (CHECK_TB_RECONCILIATION, CHECK_REVERSAL_VS_D6_3, CHECK_WRITEOFF_VS_D6_3,
                   CHECK_ECL_VS_IMPAIRMENT, CHECK_BALANCE, CHECK_TB_DIFF)

#: 借贷平衡 / 转回核销 / 试算表核对容差（前端 ``Math.abs(diff) < 0.01``）
_TOL = 0.01
#: ECL ↔ 账面减值重大差异阈值（前端 ``Math.abs(diff) > 1`` 才算重大）
_ECL_SIGNIFICANT = 1.0
#: 试算表三码（净额 = 1141 − 1142 − 1231-05；后两码是备抵，取正数相减）
_TB_CODES = ("1141", "1142", "1231-05")
#: D6-3 核销列的备用字段名（前端 ``row.writeOff || row.writeOffAmount || row.writeoffAmount``）
_WRITEOFF_FALLBACKS = ("writeOff", "writeOffAmount", "writeoffAmount")


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]]:
    if not remark or not isinstance(remark, str):
        return []
    try:
        data = json.loads(remark)
    except (TypeError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _verdict(diff: float) -> str:
    return " 一致" if abs(diff) < _TOL else f" 差 {diff:,.2f}"


# ── 坏账准备小计（扣减前，页面 blockTotals.block2.subtotal 同锚） ──────────


def _provision_subtotal(entries: Mapping[str, Any]) -> float | None:
    """D6-1 坏账准备区块小计（期末审定、扣减前）；D6-3 没有明细行 ⇒ None（模型不完整，无从比较）。"""
    if not _json_rows(entries.get(m.PROVISION_ITEM)):
        return None
    return float(m.totals_from_remarks(entries)["provision"]["subtotal"]["current"]["audited"])


# ── d6.tb_reconciliation（D6-3 合计 ↔ D6-1 坏账准备小计） ─────────────────


def tb_reconciliation_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """D6-3 明细期末审定合计 − D6-1 坏账准备小计（扣减前）；D6-3 无行 ⇒ None。

    比小计不比合计：审定表「合计」已减「列示于其他非流动资产的部分」，与明细比差异恒等于扣减行
    （前端 ``useD6ImpairmentDetail.reconciliation`` 同口径注释）。
    """
    rows = _json_rows(entries.get(m.PROVISION_ITEM))
    if not rows:
        return None
    subtotal = _provision_subtotal(entries)
    if subtotal is None:
        return None
    d63_total = round(sum(parse_num(r.get("endAudited")) for r in rows), 2)
    diff = round(d63_total - subtotal, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_TB_RECONCILIATION, ok, diff,
                  f"D6-3 减值明细期末审定合计 {d63_total:,.2f} 与 D6-1 坏账准备小计 {subtotal:,.2f}"
                  f"{_verdict(diff)}")


# ── d6.reversal_vs_d6_3 / d6.writeoff_vs_d6_3（D6-9 ↔ D6-3） ─────────────


def _d63_column_total(entries: Mapping[str, Any], field: str, fallbacks: tuple[str, ...] = ()) -> float | None:
    """Σ D6-3 某列（主字段缺失时按前端回退链取备用名）；没有行 ⇒ None。"""
    rows = _json_rows(entries.get(m.PROVISION_ITEM))
    if not rows:
        return None
    names = (field, *fallbacks)
    return sum(parse_num(next((r[n] for n in names if r.get(n) is not None), None)) for r in rows)


def _cross_side(entries: Mapping[str, Any], item: str, field: str, counterpart: float | None,
                check_id: str, label: str) -> dict[str, Any] | None:
    """D6-9 某区合计 ↔ D6-3 对应列合计；两区任一为空不产出。"""
    side = _json_rows(entries.get(item))
    if not side or counterpart is None:
        return None
    mine = round(sum(parse_num(r.get(field)) for r in side), 2)
    diff = round(mine - counterpart, 2)
    ok = abs(diff) < _TOL
    return _quiet(check_id, ok, diff,
                  f"D6-9 {label}合计 {mine:,.2f} 与 D6-3 {label}合计 {counterpart:,.2f}"
                  f"{_verdict(diff)}")


def reversal_vs_d63_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """|Σ D6-9 转回 − Σ D6-3 转回列| < 0.01；转回区 / D6-3 任一为空 ⇒ None。"""
    return _cross_side(entries, "D6-9-reversal-rows", "reversalAmount",
                       _d63_column_total(entries, "reversal"), CHECK_REVERSAL_VS_D6_3, "转回")


def writeoff_vs_d63_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """|Σ D6-9 核销 − Σ D6-3 核销列| < 0.01；核销区 / D6-3 任一为空 ⇒ None。"""
    return _cross_side(entries, "D6-9-writeoff-rows", "writeoffAmount",
                       _d63_column_total(entries, "writeOff", _WRITEOFF_FALLBACKS), CHECK_WRITEOFF_VS_D6_3, "核销")


# ── d6.ecl_vs_impairment（D6-8 应计提合计 ↔ D6-3 账面减值） ───────────────


def ecl_expected_total(entries: Mapping[str, Any]) -> float | None:
    """D6-8 应计提合计（单项 + 组合各段，排除 ``archived`` 行）；没有任何行 ⇒ None。

    行级应计提读行上持久化的 ``expectedProvision``（前端载入即 ``recalcSingleRow`` / ``recalcAgingRow``
    重算后随保存落库，与页面显示同源）；组合嵌套行排除 ``archived`` 与披露推送同口径
    （``d6_disclosure_extract.build_groups_end``）。
    """
    single = _json_rows(entries.get("D6-8-single-rows"))
    groups = [g for g in _json_rows(entries.get("D6-8-groups")) if isinstance(g.get("rows"), list)]
    if not single and not groups:
        return None
    total = sum(parse_num(r.get("expectedProvision")) for r in single)
    for g in groups:
        total += sum(parse_num(r.get("expectedProvision")) for r in g["rows"]
                     if isinstance(r, dict) and not r.get("archived"))
    return round(total, 2)


def ecl_vs_impairment_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """D6-8 应计提合计 − D6-1 坏账准备小计（扣减前）；|diff| > 1 元为重大；D6-8 或 D6-3 无行 ⇒ None。"""
    subtotal = _provision_subtotal(entries)
    if subtotal is None:
        return None
    ecl_total = ecl_expected_total(entries)
    if ecl_total is None:
        return None
    diff = round(ecl_total - subtotal, 2)
    significant = abs(diff) > _ECL_SIGNIFICANT
    return _quiet(CHECK_ECL_VS_IMPAIRMENT, not significant, diff,
                  f"D6-8 应计提合计 {ecl_total:,.2f} 与 D6-3 账面减值合计 {subtotal:,.2f}"
                  + ("，差异超过 1 元，请关注计提充分性" if significant else "，差异在 1 元以内"))


# ── d6.check_balance（D6-4 借贷平衡） ─────────────────────────────────────


def check_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ借 − Σ贷（D6-4 调整分录），|diff| < 0.01 为平衡；没有分录行 ⇒ None（无从比较）。"""
    rows = _json_rows(entries.get("D6-4-rows"))
    if not rows:
        return None
    debit = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = round(debit - credit, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_BALANCE, ok, diff,
                  f"D6-4 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── d6.tb_diff（D6-1 净值合计 ↔ 试算表三码合成） ─────────────────────────


def _tb_endings(tb_rows: list[dict] | None) -> float | None:
    """试算表三码合成的账面价值（1141 − 1142 − 1231-05，期末审定）；某码缺 / 没解析到数 ⇒ None。"""
    if not tb_rows:
        return None
    by_code: dict[str, float] = {}
    for row in tb_rows:
        key = str(row.get("key") or "")
        code = key.rpartition("-note-")[2]
        if code not in _TB_CODES or row.get("is_total") or row.get("is_memo") or not row.get("ending_resolved"):
            continue
        by_code[code] = float(row.get("ending") or 0)
    if any(code not in by_code for code in _TB_CODES):
        return None
    return by_code["1141"] - by_code["1142"] - by_code["1231-05"]


def tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """D6-1 净值合计期末审定 − 试算表账面价值；手工格 ``D6-1-tb-amount`` 非空优先（同前端手工优先）。

    前端回退链（``resolveTbAmountWithSeed``）的第二级是 render 下发的四表种子，后端推送快照拿不到 ⇒
    手工格为空且试算表没取到数时不产出（宁缺勿造）。
    """
    if not m.totals_from_remarks(entries)["hasDetail"]:
        return None  # D6-2 没有行：净值合计来自手工格，与试算表核对没有意义（同 gap_reason）
    manual = str(entries.get(m.TB_CURRENT) or "").strip()
    if manual:
        tb = round(parse_num(manual), 2)
    else:
        composed = _tb_endings(tb_rows)
        if composed is None:
            return None
        tb = round(composed, 2)
    mine = round(float(m.totals_from_remarks(entries)["net"]["total"]["current"]["audited"]), 2)
    diff = round(mine - tb, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_TB_DIFF, ok, diff,
                  f"D6-1 净值合计期末审定 {mine:,.2f} 与试算表账面价值 {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D6 的 Check_Producer（``formula_subjects.SUBJECTS["D6"].check_producer``）。"""
    out = [tb_reconciliation_check(entries), reversal_vs_d63_check(entries),
           writeoff_vs_d63_check(entries), ecl_vs_impairment_check(entries),
           check_balance_check(entries), tb_diff_check(entries, tb_rows)]
    return [c for c in out if c is not None]