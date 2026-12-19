"""J/K 循环（应付职工薪酬 / 其他应收款坏账）的后端勾稽（spec jk-cycle-formula-second-tier-closure 波次 3）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`i_extra_checks`）与试算表行
``tb_rows``；``j1_subject_checks`` / ``k1_subject_checks`` 是 ``formula_subjects.SUBJECTS[...].check_producer``
的产出入口（经 ``formula_push/bindings/{note_direct,balance_adj}.entry_checks`` 与 K1Binding.entry_checks 调用，
结果进运行记录 ``detail.checks``）。

口径唯一来源 ``tmp_jk_formula_review/CHECKS.md``（波次 1.3 钉死 + 波次 3 实施前复核修正——原表 4 处
与前端实码不符已改判，修正表为准）。五条勾稽（全部 ``warn=False``，三态宁缺勿造）：

* ``j1.allocation_closure``：J1-7 分配检查表逐非 section 行 ``rowTotal``（五分配列之和）vs
  ``actualAccrual``（本期实际计提数），|diff| < 0.01（``J1TabAllocationCheck.recalcRow`` +
  ``validateAllocationClosure`` 同容差；CHECKS 原引 creditIncrease 字段属死路径 composable）；
* ``k1.tb_reconciliation``：审定合计 vs TB 审定数两段 AND——``K1-1-audited-receivable`` vs 1221 期末、
  ``K1-1-audited-baddebt`` vs 1231-03 期末（备抵存正数），各自 |diff| < 0.01
  （``useK1Adjudication.tbReconciliation``；tb_rows 缺 ⇒ 不产出）；
* ``k1.aging_check``：K1-2 明细逐行 ``sum(agingAudited 各段值)`` vs ``endBalance``，>0.01 不通过
  （``useK1Detail.agingMismatches``；账龄段 key 随项目配置动态 ⇒ 对对象值求和；legacy flat 行跳过）；
* ``k1.baddebt_cross``：``K1-8-calc-provision-total`` vs ``K1-3-bad-debt-end``，|diff| < 0.01
  （``useK1CrossSheet.badDebtVsCalc`` / ``useK1BadDebt.crossValidation`` 同容差）；
* ``k1.index_cross``（fs-reconcile 段）：``K1-1-fs-other-total`` > 0 时
  |``K1-1-audited-net`` − fs-other-total| ≥ 0.01 ⇒ 差异（``k1IndexCrossCheck`` 镜像语义）；
  k19-reversal / k19-writeoff 退役（K1-3 侧键全仓无写入方，CHECKS 修正表）。

退役项（CHECKS 修正表）：j1.tb_triangle（J1 行无借/贷字段、三角不成立）、k1.tb_triangle
（``K1-1-*-end`` 全仓无写入方，照抄恒真）、k8/k9.detail_sum、k11.impairment_sum、index_cross 内
k19 两段。旧体系 A 的 VR-J1-01 / VR-K8-01 / VR-K9-01 / VR-K11-01 并存不退役（F 先例）。
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_J1_ALLOCATION_CLOSURE = "j1.allocation_closure"
CHECK_K1_TB_RECONCILIATION = "k1.tb_reconciliation"
CHECK_K1_AGING_CHECK = "k1.aging_check"
CHECK_K1_BADDEBT_CROSS = "k1.baddebt_cross"
CHECK_K1_INDEX_CROSS = "k1.index_cross"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (
    CHECK_J1_ALLOCATION_CLOSURE,
    CHECK_K1_TB_RECONCILIATION, CHECK_K1_AGING_CHECK,
    CHECK_K1_BADDEBT_CROSS, CHECK_K1_INDEX_CROSS,
)

#: 分配闭合 / TB 核对 / 交叉验证容差（前端 ``Math.abs(diff) < 0.01`` 字面量）
_TOL = 0.01
#: K1 TB 核对科目码（口径单一来源 ``bindings.k1``：1221 原值 / 1231-03 坏账备抵，试算表存正数）
_K1_GROSS_CODE = "1221"
_K1_PROVISION_CODE = "1231-03"

#: J1-7 分配行字段（``J1TabAllocationCheck.vue`` interface AllocRow；rowTotal 由前端 recalcRow
#: 落库前算好，后端不信派生列、按五分配列现算防陈旧）
_J1_ALLOC_COLUMNS = ("productionCost", "manufacturing", "adminExpense", "sellingExpense", "otherExpense")
#: K1-2 明细行账龄嵌套对象的旧 flat 字段（legacy 行无 agingAudited 对象 ⇒ 跳过不核）
_K1_LEGACY_FLAT_KEYS = ("aging1y", "aging1to2", "aging2to3", "aging3to4", "aging4to5", "aging5plus")


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2),
            "message": message, "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]] | None:
    """行清单 JSON 数组；缺失 / 空白 / 解析失败 / 非数组 / 空数组 ⇒ None（三态：不产出，同 I 系）。"""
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


def _verdict(diff: float, tol: float = _TOL) -> str:
    return " 一致" if abs(diff) < tol else f" 差 {diff:,.2f}"


def _tb_ending(tb_rows: list[dict] | None, code: str) -> float | None:
    """``code_note_rows`` 里某码的期末值；科目缺 / 未解析 ⇒ None（三态）。"""
    if not tb_rows:
        return None
    for row in tb_rows:
        key = str(row.get("key") or "")
        if key.rpartition("-note-")[2] == code and not row.get("is_total") and not row.get("is_memo"):
            return float(row.get("ending") or 0) if row.get("ending_resolved") else None
    return None


# ── j1.allocation_closure ────────────────────────────────────────────────────


def j1_allocation_closure_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """J1-7 逐非 section 行「五分配列合计 vs 本期实际计提数」，|diff| < 0.01；无行不产出。

    前端权威 ``J1TabAllocationCheck.recalcRow``（rowTotal = 五列和，diff = actualAccrual − rowTotal）
    与 ``validateAllocationClosure``（0.01 容差）。section 行（分类标题）不参与。
    """
    rows = _json_rows(entries.get("J1-7-alloc-rows"))
    if rows is None:
        return None
    data_rows = [r for r in rows if not r.get("isSection")]
    if not data_rows:
        return None
    bad: list[str] = []
    worst = 0.0
    for row in data_rows:
        total = round(sum(parse_num(row.get(col)) for col in _J1_ALLOC_COLUMNS), 2)
        accrual = parse_num(row.get("actualAccrual"))
        diff = round(accrual - total, 2)
        if abs(diff) >= _TOL:
            label = str(row.get("label") or "?")
            bad.append(f"「{label}」差 {diff:,.2f}")
            worst = max(worst, abs(diff))
    ok = not bad
    return _quiet(CHECK_J1_ALLOCATION_CLOSURE, ok, worst if bad else None,
                  "J1-7 分配闭合核对（各费用科目分配合计 vs 本期实际计提数）："
                  + ("全部闭合" if ok else "；".join(bad)))


# ── k1.tb_reconciliation ─────────────────────────────────────────────────────


def k1_tb_reconciliation_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """K1-1 审定合计 vs TB(1221 / 1231-03) 期末审定，两段各自 |diff| < 0.01（AND）；任一侧缺 ⇒ 不产出。

    前端权威 ``useK1Adjudication.tbReconciliation``（isBalanced = 两段都过）；tb_rows 来自
    ``code_note_rows``（K1Binding.entry_checks 与 note_rows 同源），试算表不可用时不产出。
    """
    audited_receivable = _number(entries.get("K1-1-audited-receivable"))
    audited_baddebt = _number(entries.get("K1-1-audited-baddebt"))
    tb_receivable = _tb_ending(tb_rows, _K1_GROSS_CODE)
    tb_baddebt = _tb_ending(tb_rows, _K1_PROVISION_CODE)
    if audited_receivable is None or audited_baddebt is None:
        return None
    if tb_receivable is None or tb_baddebt is None:
        return None
    rec_diff = round(audited_receivable - tb_receivable, 2)
    bd_diff = round(audited_baddebt - tb_baddebt, 2)
    ok = abs(rec_diff) < _TOL and abs(bd_diff) < _TOL
    worst = max(abs(rec_diff), abs(bd_diff))
    detail = f"原值 {audited_receivable:,.2f} vs 试算表 {_K1_GROSS_CODE} {tb_receivable:,.2f}{_verdict(rec_diff)}；" \
             f"坏账 {audited_baddebt:,.2f} vs 试算表 {_K1_PROVISION_CODE} {tb_baddebt:,.2f}{_verdict(bd_diff)}"
    return _quiet(CHECK_K1_TB_RECONCILIATION, ok, worst,
                  f"K1-1 审定合计与试算平衡表数核对：{detail}"
                  + (" 两段一致" if ok else " 存在差异，请核对"))


# ── k1.aging_check ───────────────────────────────────────────────────────────


def _aging_sum(row: Mapping[str, Any]) -> float | None:
    """行账龄审定合计 = ``agingAudited`` 嵌套对象各段值之和；段 key 随项目账龄配置动态
    （FIVE_YEAR 6 段 / THREE_YEAR 4 段 / CUSTOM），对对象值求和天然兼容。

    legacy flat 行（``aging1y`` 等旧字段、无 agingAudited 对象）⇒ None（跳过不核，宁缺勿造）。
    """
    aging = row.get("agingAudited")
    if not isinstance(aging, dict) or not aging:
        return None
    if any(k in row for k in _K1_LEGACY_FLAT_KEYS):
        return None
    return round(sum(parse_num(v) for v in aging.values()), 2)


def k1_aging_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """K1-2 明细逐行「账龄审定合计 vs 期末余额」，>0.01 不通过；无行 / 全部 legacy 不产出。

    前端权威 ``useK1Detail.agingMismatches``（逐行 ``|agingSum − endBalance| > 0.01`` 产 issues）。
    """
    rows = _json_rows(entries.get("K1-2-detail-rows"))
    if rows is None:
        return None
    bad: list[str] = []
    checked = 0
    worst = 0.0
    for row in rows:
        aging_sum = _aging_sum(row)
        if aging_sum is None:
            continue
        checked += 1
        end_balance = parse_num(row.get("endBalance"))
        diff = round(aging_sum - end_balance, 2)
        if abs(diff) > _TOL:
            name = str(row.get("counterparty") or row.get("id") or "?")
            bad.append(f"「{name}」账龄合计与期末差 {diff:,.2f}")
            worst = max(worst, abs(diff))
    if checked == 0:
        return None
    ok = not bad
    return _quiet(CHECK_K1_AGING_CHECK, ok, worst if bad else None,
                  f"K1-2 明细账龄勾稽（{checked} 行）："
                  + ("账龄合计与期末余额全部一致" if ok else "；".join(bad)))


# ── k1.baddebt_cross ─────────────────────────────────────────────────────────


def k1_baddebt_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """K1-8 测算应计提合计 vs K1-3 期末坏账合计，|diff| < 0.01；任一侧缺 ⇒ 不产出。

    前端权威 ``useK1CrossSheet.badDebtVsCalc`` 与 ``useK1BadDebt.crossValidation``（同容差）；
    两侧都是现成标量（K1TabBadDebtCalc / K1TabBadDebtDetail persist 写入）。
    回退键 ``K1-8-calc-total-provision`` 全仓无写入方，不读（CHECKS 修正表）。
    """
    calc = _number(entries.get("K1-8-calc-provision-total"))
    booked = _number(entries.get("K1-3-bad-debt-end"))
    if calc is None or booked is None:
        return None
    diff = round(calc - booked, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_K1_BADDEBT_CROSS, ok, diff,
                  f"K1-8 测算应计提 {calc:,.2f} 与 K1-3 期末坏账 {booked:,.2f}{_verdict(diff)}")


# ── k1.index_cross（fs-reconcile 段） ────────────────────────────────────────


def k1_index_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """K1-1 净值审定 vs 经审计财报其他应收款合计（fs-reconcile），两侧任一侧缺 ⇒ 不产出。

    前端权威 ``k1IndexCrossCheck`` fs-reconcile：``fsTotal > 0`` 时 |diff| ≥ 0.01 报差异；
    fs-other-total ≤ 0（没录）⇒ 不产出（前端 ``isBalanced: fsOtherTotal <= 0 || ...`` 同语义）。
    k19-reversal / k19-writeoff 两段退役（K1-3 侧键全仓无写入方，CHECKS 修正表）。
    """
    fs_total = _number(entries.get("K1-1-fs-other-total"))
    net = _number(entries.get("K1-1-audited-net"))
    if fs_total is None or net is None:
        return None
    if fs_total <= 0:
        return None
    diff = round(net - fs_total, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_K1_INDEX_CROSS, ok, diff,
                  f"K1-1 净值审定 {net:,.2f} 与经审计财报其他应收款合计 {fs_total:,.2f}{_verdict(diff)}")


# ── Check_Producer 入口（登记进 formula_subjects.SUBJECTS） ──────────────────


def j1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """J1 的 Check_Producer（``formula_subjects.SUBJECTS["J1"].check_producer``）。"""
    out = [j1_allocation_closure_check(entries)]
    return [c for c in out if c is not None]


def k1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """K1 的 Check_Producer（``formula_subjects.SUBJECTS["K1"].check_producer``）。"""
    out = [k1_tb_reconciliation_check(entries, tb_rows), k1_aging_check(entries),
           k1_baddebt_cross_check(entries), k1_index_cross_check(entries)]
    return [c for c in out if c is not None]