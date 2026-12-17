"""E1 货币资金的后端勾稽（2026-12-17，参照 D1/D5/D6 样板补第二档；前端零改动）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d6_extra_checks`）；
:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["E1"].check_producer`` 的产出入口
（经 ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

四条勾稽（全部 ``warn=False``，只进运行记录与公式中心、不新增推送告警，同 D5/D6 样板）：

* :func:`tb_diff_check`（``e1.tb_diff``）：E1-1 审定合计期末审定 − 试算平衡表数
  （``E1-adj-tb-amount-ending``，推送引擎写入的后端独占键），前端权威 ``useE1Adjudication.diffRow``
  （``|diff| > 0.005`` 才有差异，即容差同值）；审定合计由前端 ``totalRow`` 现算、后端没有存
  ⇒ 审定表跨表键（``E1-cash/bank/digital-detail-*-unaudited``）任一为空不产出（宁缺勿造）；
* :func:`check_balance_check`（``e1.check_balance``）：E1-5 调整分录 Σ借 − Σ贷，
  ``|diff| < 0.001`` 为平衡（前端 ``useE1FormulaEngine.isBalanced`` 容差 0.001，非 D5/D6 的 0.01），
  权威 ``useE1Adjustment.balanced``；没有分录行不产出；
* :func:`reconciliation_diff_check`（``e1.reconciliation_diff``）：E1-6 逐行调节后企业余额 −
  调节后银行余额，逐行 ``|diff| > 0.005`` 预警（前端 ``useE1Reconciliation.hasDiff`` 同容差），
  ``diff`` 记绝对值最大行的差额；没有调节行不产出；
* :func:`statement_cross_check`（``e1.statement_cross_check``）：E1-6 对账单余额 ↔ E1-3 同账号
  对账单余额，同账号 ``|diff| > 0.01`` 记不一致（前端 ``reconciliationCrossCheck`` 同容差），
  ``diff`` 记最大不一致差额；两表任一无行 / 没有可配对账号不产出。

E1-3 账户-对账单差异 / 函证差异（``e1-3.statement-diff`` / ``e1-3.confirmation-diff``）**不转**：
真库明细行（账户级种子）``statementBalance`` / ``confirmAmount`` 恒 0，对不出有信息的差异
（宁缺勿造；明细侧值来源转正后如需再议）。E1-1 变动率 / 合计 / 跨表取数等仍留 REALTIME
（写入方未建，见 ``e1_value_bindings.REALTIME`` 理由）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_TB_DIFF = "e1.tb_diff"
CHECK_BALANCE = "e1.check_balance"
CHECK_RECONCILIATION_DIFF = "e1.reconciliation_diff"
CHECK_STATEMENT_CROSS = "e1.statement_cross_check"
EXTRA_CHECK_IDS = (CHECK_TB_DIFF, CHECK_BALANCE, CHECK_RECONCILIATION_DIFF, CHECK_STATEMENT_CROSS)

TB_ENDING_ITEM = "E1-adj-tb-amount-ending"
ADJ_ROWS_ITEM = "E1-adjustment-rows"
RECON_ITEM = "E1-reconciliation-rows"
BANK_DETAIL_ITEM = "E1-bank-detail-rows"
#: 大厅已确认调整进入的审定表行（前端 ``E1_HALL_ADJ_ITEM_KEYS`` 同源；其余行不加大厅项）
_HALL_ADJ_KEYS = frozenset({"cash", "bank_principal", "other_mf"})

#: 审定表差异容差（前端 ``useE1Adjudication.BALANCE_TOLERANCE`` / ``hasDifference`` 同值）
_TB_TOL = 0.005
#: E1-5 借贷平衡容差（前端 ``useE1FormulaEngine.isBalanced`` 0.001，🔴 与 D5/D6 的 0.01 不同）
_BALANCE_TOL = 0.001
#: E1-6 调节差异 / 对账单交叉核对容差（前端 ``hasDiff`` 0.005 / ``reconciliationCrossCheck`` 0.01）
_RECON_TOL = 0.005
_CROSS_TOL = 0.01

#: 审定表跨表键（E1-1 未审数的数据源；任一为空 ⇒ tb_diff 不产出。应计利息不在内：
#: 页面缺 E1-20 行时回落手工键 ``E1-adj-accrued_interest-ending-unadj``，口径分支多、真库无行，
#: 其值按 0 参与合计会造出假差异 —— 宁缺勿造）
_CROSS_KEYS = (
    "E1-cash-detail-opening-unaudited", "E1-cash-detail-total-unaudited",
    "E1-bank-detail-principal-opening-unaudited", "E1-bank-detail-principal-total-unaudited",
    "E1-bank-detail-other-opening-unaudited", "E1-bank-detail-other-total-unaudited",
    "E1-digital-opening-unaudited", "E1-digital-total-unaudited",
)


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


# ── e1.tb_diff（E1-1 审定合计 ↔ 试算平衡表数） ─────────────────────────────


def _adjudication_total_ending(entries: Mapping[str, Any]) -> float | None:
    """E1-1 审定合计期末审定（前端 ``totalRow.endingAudited`` 同口径移植）。

    Σ 五个可加项（库存现金 / 银行存款本金 / 其他货币资金 / 数字货币 / 应计利息）的
    （未审数 + 账项调整）；未审数取跨表键（任一为空 ⇒ None），账项调整取
    ``E1-adjustment-by-item-{key}-ending``（前端 ``e1AdjustmentFor`` 同键）加大厅已确认
    ``E1-hall-adj-{key}-ending``；应计利息 = 四子项调整之和（前端 accrued_interest 特例）。
    """
    if any(not str(entries.get(key) or "").strip() for key in _CROSS_KEYS):
        return None  # 跨表键没落库：审定合计取不到数（宁缺勿造）
    items = (
        ("cash", "E1-cash-detail-total-unaudited"),
        ("bank_principal", "E1-bank-detail-principal-total-unaudited"),
        ("other_mf", "E1-bank-detail-other-total-unaudited"),
        ("digital", "E1-digital-total-unaudited"),
    )
    total = sum(parse_num(entries.get(key)) for _, key in items)
    # 应计利息：E1-20 行按 category 汇总 accruedRmb；没有行回落四个子项手工键之和
    # （前端 accruedTotalValues 期末同口径——legacy 汇总键只有期初用，期末没有）
    interest_rows = _json_rows(entries.get("E1-accrued-interest-rows"))
    if interest_rows:
        total += sum(parse_num(r.get("accruedRmb")) for r in interest_rows)
    else:
        total += sum(parse_num(entries.get(f"E1-adj-accrued_{sub}-ending-unadj"))
                     for sub in ("finance", "bank", "other", "digital"))
    adjustment = sum(_item_adjustment(entries, key)
                     for key in ("cash", "bank_principal", "other_mf", "digital",
                                 "accrued_finance", "accrued_bank", "accrued_other", "accrued_digital"))
    return round(total + adjustment, 2)


def _item_adjustment(entries: Mapping[str, Any], item_key: str) -> float:
    """某项目的期末账项调整（前端 ``e1AdjustmentFor``：归集键 + 大厅已确认调整）。

    大厅项 ``E1-hall-adj-{key}-ending`` 只进三个可加行（前端 ``E1_HALL_ADJ_ITEM_KEYS``），
    应计利息四子项不加大厅（防双计）。
    """
    gathered = parse_num(entries.get(f"E1-adjustment-by-item-{item_key}-ending"))
    hall = parse_num(entries.get(f"E1-hall-adj-{item_key}-ending")) if item_key in _HALL_ADJ_KEYS else 0.0
    return gathered + hall


def tb_diff_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """E1-1 审定合计期末审定 − 试算平衡表数；跨表键没落库 / TB 键没落库 ⇒ None。"""
    total = _adjudication_total_ending(entries)
    tb_raw = str(entries.get(TB_ENDING_ITEM) or "").strip()
    if total is None or not tb_raw:
        return None
    tb = parse_num(tb_raw)
    diff = round(total - tb, 2)
    ok = abs(diff) <= _TB_TOL
    return _quiet(CHECK_TB_DIFF, ok, diff,
                  f"E1-1 审定合计期末审定 {total:,.2f} 与试算平衡表数 {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── e1.check_balance（E1-5 借贷平衡） ──────────────────────────────────────


def check_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ借 − Σ贷（E1-5 调整分录），``|diff| < 0.001`` 为平衡；没有分录行 ⇒ None（无从比较）。"""
    rows = _json_rows(entries.get(ADJ_ROWS_ITEM))
    if not rows:
        return None
    debit = sum(parse_num(r.get("debit")) for r in rows)
    credit = sum(parse_num(r.get("credit")) for r in rows)
    raw = debit - credit
    ok = abs(raw) < _BALANCE_TOL  # 🔴 判定用 round 前的原始差（round 到分后 0.0011 → 0.0 会误判平衡）
    diff = round(raw, 2)
    return _quiet(CHECK_BALANCE, ok, diff,
                  f"E1-5 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── e1.reconciliation_diff（E1-6 逐行调节差异） ────────────────────────────


def _recon_row_diff(row: Mapping[str, Any]) -> float | None:
    """一行调节差异（前端 ``recalcRow`` 同口径：四类未达项数组 Σamount，数组缺失回落旧汇总字段）。"""
    def items_sum(key: str, legacy: str) -> float:
        raw = row.get(key)
        if isinstance(raw, list):
            return sum(parse_num(i.get("amount")) for i in raw if isinstance(i, dict))
        value = parse_num(row.get(legacy))
        return value if abs(value) > _RECON_TOL else 0.0  # 前端 legacyPlaceholder 同阈值

    book = parse_num(row.get("bookBalance")) + items_sum("bankReceivedCompanyUnreceivedItems", "companyReceived") \
        - items_sum("bankPaidCompanyUnpaidItems", "companyPaid")
    statement = parse_num(row.get("statementBalance")) \
        + items_sum("companyReceivedBankUnreceivedItems", "bankReceived") \
        - items_sum("companyPaidBankUnpaidItems", "bankPaid")
    return book - statement


def reconciliation_diff_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """E1-6 逐行调节后企业余额 − 银行余额；任一行 ``|diff| > 0.005`` ⇒ 不通过；没有行 ⇒ None。"""
    rows = _json_rows(entries.get(RECON_ITEM))
    if not rows:
        return None
    worst_diff = 0.0
    worst_account = ""
    bad = 0
    for row in rows:
        diff = _recon_row_diff(row)
        if diff is None:
            continue
        if abs(diff) > _RECON_TOL:
            bad += 1
            if abs(diff) > abs(worst_diff):
                worst_diff = diff
                worst_account = str(row.get("accountNo") or "").strip()
    if bad == 0:
        return _quiet(CHECK_RECONCILIATION_DIFF, True, 0.0,
                      f"E1-6 余额调节表 {len(rows)} 个账户两侧调节后余额一致")
    return _quiet(CHECK_RECONCILIATION_DIFF, False, worst_diff,
                  f"E1-6 余额调节表有 {bad} 个账户调节后两侧余额不一致"
                  f"（最大差额账户 {worst_account or '未填账号'}，差 {worst_diff:,.2f}）")


# ── e1.statement_cross_check（E1-6 ↔ E1-3 同账号对账单余额） ───────────────


def statement_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """E1-6 对账单余额 ↔ E1-3 同账号对账单余额（前端 ``reconciliationCrossCheck`` 同口径）；
    两表任一无行 / 没有可配对账号 / 全部一致 ⇒ 一致或 None（一致产出 ok=True 留痕，无从比较不产出）。"""
    recon_rows = _json_rows(entries.get(RECON_ITEM))
    bank_rows = _json_rows(entries.get(BANK_DETAIL_ITEM))
    if not recon_rows or not bank_rows:
        return None
    bank_map: dict[str, float] = {}
    for row in bank_rows:
        no = str(row.get("accountNo") or "").strip()
        if no:
            bank_map[no] = parse_num(row.get("statementBalance"))
    worst: tuple[float, str] | None = None
    bad = 0
    matched = 0
    for row in recon_rows:
        no = str(row.get("accountNo") or "").strip()
        if not no or no not in bank_map:
            continue
        matched += 1
        diff = abs(parse_num(row.get("statementBalance")) - bank_map[no])
        if diff > _CROSS_TOL:
            bad += 1
            if worst is None or diff > worst[0]:
                worst = (diff, no)
    if matched == 0:
        return None  # 没有可配对账号：两表账号对不上，比不出结论
    if bad == 0:
        return _quiet(CHECK_STATEMENT_CROSS, True, 0.0,
                      f"E1-6 与 E1-3 同账号对账单余额核对 {matched} 个账户一致")
    diff_value = worst[0] if worst else None
    detail = (f"（最大差额账户 {worst[1]}，差 {worst[0]:,.2f}）" if worst else "")
    return _quiet(CHECK_STATEMENT_CROSS, False, diff_value,
                  f"E1-6 与 E1-3 对账单余额核对有 {bad} 个账户不一致{detail}")


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """E1 的 Check_Producer（``formula_subjects.SUBJECTS["E1"].check_producer``）。

    ``tb_rows`` 形参与 D1/D5/D6 同签名（分派方统一传），E1 的试算平衡表数读推送写入的
    ``E1-adj-tb-amount-ending`` 键，不用它。
    """
    out = [tb_diff_check(entries), check_balance_check(entries),
           reconciliation_diff_check(entries), statement_cross_check(entries)]
    return [c for c in out if c is not None]