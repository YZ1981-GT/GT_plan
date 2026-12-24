"""E1 货币资金的后端勾稽（2026-12-24：布尔门禁 + rich 运行记录双出口）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d6_extra_checks`）；
:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["E1"].check_producer`` 的旧布尔入口，
只供一致性门禁消费已执行结果；:func:`subject_check_outcomes` 始终返回五项，E1Binding 用它把
数据不足原因写进运行记录 ``detail.checks``。

五条勾稽（全部 ``warn=False``，只进运行记录与公式中心、不新增推送告警）：

* :func:`tb_diff_check`（``e1.tb_diff``）：E1-1 审定合计期末审定 − 试算平衡表数
  （``e1_calc.TB_AMOUNT_ENDING_KEY``，推送引擎写入的后端独占键），前端权威 ``useE1Adjudication.diffRow``
  （``|diff| > 0.005`` 才有差异，即容差同值）；审定合计按 ``totalRow`` 口径由
  :func:`e1_adjudication_values.total_ending_audited` 现算，审定表一行输入都没有才不产出（宁缺勿造）；
* :func:`check_balance_check`（``e1.check_balance``）：E1-5 调整分录 Σ借 − Σ贷，
  ``|diff| < 0.001`` 为平衡（前端 ``useE1FormulaEngine.isBalanced`` 容差 0.001，非 D5/D6 的 0.01），
  权威 ``useE1Adjustment.balanced``；没有分录行不产出；
* :func:`reconciliation_diff_check`（``e1.reconciliation_diff``）：E1-6 逐行调节后企业余额 −
  调节后银行余额，逐行 ``|diff| > 0.005`` 预警（前端 ``useE1Reconciliation.hasDiff`` 同容差），
  ``diff`` 记绝对值最大行的差额；没有调节行不产出；
* :func:`statement_cross_check`（``e1.statement_cross_check``）：E1-6 对账单余额 ↔ E1-3 同账号
  对账单余额，同账号 ``|diff| > 0.01`` 记不一致（前端 ``reconciliationCrossCheck`` 同容差），
  ``diff`` 记最大不一致差额；两表任一无行 / 没有可配对账号不产出；
* :func:`adjudication_vs_stored_total_check`（``e1.adjudication_vs_stored_total``）：E1-1 逐行审定汇总 ↔
  页面库存的按科目码审定合计。该项无空闲元数据映射，只留在运行记录。

E1-3 账户-对账单差异 / 函证差异（``e1-3.statement-diff`` / ``e1-3.confirmation-diff``）**不转**：
真库明细行（账户级种子）``statementBalance`` / ``confirmAmount`` 恒 0，对不出有信息的差异
（宁缺勿造；明细侧值来源转正后如需再议）。E1-1 审定表逐行值的写入方是
:mod:`e1_adjudication_values`（2026-12-22 转正，仍留 REALTIME 的条目见 ``e1_value_bindings.REALTIME`` 理由）。

条目名一律从 :mod:`app.services.formula_push.bindings.e1_calc` 取：推送写入的 E1 独占键只许推送层持有
（守卫 ``tests/test_formula_push_owned_keys_baseline.py`` 扫 ``app/`` 下字面量）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.bindings import e1_calc
from app.services.formula_push.js_compat import parse_num

CHECK_TB_DIFF = "e1.tb_diff"
CHECK_BALANCE = "e1.check_balance"
CHECK_RECONCILIATION_DIFF = "e1.reconciliation_diff"
CHECK_STATEMENT_CROSS = "e1.statement_cross_check"
#: 逐行审定数按科目码汇总 ↔ 库里已存的审定合计（spec e1-value-coverage-and-crosscheck R4）。
#: 不登记 ``CHECK_BINDINGS``（E1 元数据没有空闲的 logic_check 条目，新建条目要改前端 ⇒ 越界）；
#: 先例：``d7_extra_checks`` 的 ``d7.adjustment_balance`` 同样只进 EXTRA_CHECK_IDS 不进映射。
CHECK_ADJUDICATION_VS_STORED = "e1.adjudication_vs_stored_total"
EXTRA_CHECK_IDS = (CHECK_TB_DIFF, CHECK_BALANCE, CHECK_RECONCILIATION_DIFF, CHECK_STATEMENT_CROSS,
                   CHECK_ADJUDICATION_VS_STORED)

TB_ENDING_ITEM = e1_calc.TB_AMOUNT_ENDING_KEY
ADJ_ROWS_ITEM = "E1-adjustment-rows"
RECON_ITEM = "E1-reconciliation-rows"
BANK_DETAIL_ITEM = e1_calc.BANK_ROWS_KEY

#: 审定表差异容差（前端 ``useE1Adjudication.BALANCE_TOLERANCE`` / ``hasDifference`` 同值）
_TB_TOL = 0.005
#: E1-5 借贷平衡容差（前端 ``useE1FormulaEngine.isBalanced`` 0.001，🔴 与 D5/D6 的 0.01 不同）
_BALANCE_TOL = 0.001
#: E1-6 调节差异 / 对账单交叉核对容差（前端 ``hasDiff`` 0.005 / ``reconciliationCrossCheck`` 0.01）
_RECON_TOL = 0.005
_CROSS_TOL = 0.01
#: 逐行汇总 ↔ 库存审定合计容差（合计级，比 tb_diff 的 0.005 宽一档；严格小于）
_STORED_TOTAL_TOL = 0.01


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
    """E1-1 审定合计期末审定 —— 委托给 :mod:`e1_adjudication_values`（值来源层同一份实现）。

    🔴 **2026-12-22 修一个恒不产出的勾稽**（spec e1-value-coverage-and-crosscheck R4 附带）：
    本函数原先自带一份审定合计算法副本，且要求审定表八个跨表键（已删的 ``_CROSS_KEYS``，含
    ``E1-digital-opening-unaudited`` / ``E1-digital-total-unaudited``）**全部非空**才出值。
    真库现扫：8 个有 E1 底稿的项目**全都没有**这两个键（企业无数字货币业务是常态）
    ⇒ ``e1.tb_diff`` 在 8/8 项目恒 ``not_executed``，而它正在一致性门禁的 blocking 白名单里
    （``consistency_gate/_e1_cycle_checks.E1_CYCLE_BLOCKING_CHECK_IDS``）—— 恒不产出的门禁等于没门禁。

    改法：口径改走「行级宁缺勿造」（缺某行就不计该行，与前端 ``parseNum(undefined) === 0`` 等效；
    一行都没有才 ``None``），实现收敛到 :func:`e1_adjudication_values.total_ending_audited` 一处。
    真库实证：8/8 项目算出的合计与库里 ``E1-adj-total-{1001,1002,1012}`` 之和分毫不差（差 0.00）。
    """
    from app.services.formula_hub.e1_adjudication_values import total_ending_audited

    return total_ending_audited(entries)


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


def adjudication_vs_stored_total_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """后端逐行审定数按科目码汇总 ↔ 前端写入库里的 ``E1-adj-total-{1001,1002,1012}``。

    两侧都是真库已有数据，差额 ≠ 0 暴露「库里存的审定合计是旧会话写的、与当前明细已不一致」
    （前端自己算不出这个差 —— 它的行与合计出自同一次计算，恒相等）。

    三态：明细行取不到（``audited_by_code`` 返回 None）或三个合计键一个都没落库 ⇒ 不产出。
    容差 0.01（合计级，比 ``e1.tb_diff`` 的 0.005 宽一档）；``warn=False`` 只留痕。
    """
    from app.services.formula_hub.e1_adjudication_values import STORED_TOTAL_ITEMS, audited_by_code

    by_code = audited_by_code(entries)
    stored_raw = [str(entries.get(item) or "").strip() for item in STORED_TOTAL_ITEMS]
    if by_code is None or not any(stored_raw):
        return None
    computed = round(sum(by_code.values()), 2)
    stored = round(sum(parse_num(raw) for raw in stored_raw), 2)
    diff = round(computed - stored, 2)
    ok = abs(diff) < _STORED_TOTAL_TOL
    return _quiet(CHECK_ADJUDICATION_VS_STORED, ok, diff,
                  f"E1-1 逐行审定数汇总 {computed:,.2f} 与库存审定合计 {stored:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}（库存合计可能是旧会话写入，需重新打开审定表刷新）'}")


def _not_executed(check_id: str, reason_code: str, reason: str) -> dict[str, Any]:
    """运行记录专用的结构化数据不足结果；门禁入口会过滤它。"""
    return {"check_id": check_id, "status": "not_executed", "ok": None, "diff": None,
            "reason_code": reason_code, "reason": reason, "message": f"数据不足：{reason}", "warn": False}


def _statement_missing(entries: Mapping[str, Any]) -> tuple[str, str]:
    recon_rows = _json_rows(entries.get(RECON_ITEM))
    if not recon_rows:
        return "missing_reconciliation_rows", "E1-6 银行存款余额调节表尚未填写"
    bank_rows = _json_rows(entries.get(BANK_DETAIL_ITEM))
    if not bank_rows:
        return "missing_bank_rows", "E1-3 银行存款明细表尚未填写"
    bank_accounts = {str(row.get("accountNo") or "").strip() for row in bank_rows}
    recon_accounts = {str(row.get("accountNo") or "").strip() for row in recon_rows}
    if not ((bank_accounts - {""}) & (recon_accounts - {""})):
        return "no_matching_account", "E1-6 与 E1-3 没有可按账号配对的银行账户"
    return "not_executed", "当前数据不足以完成 E1-6 与 E1-3 交叉核对"


def subject_check_outcomes(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """E1 推送运行记录的完整五项结果；缺数据也保留具体原因。"""
    tb = tb_diff_check(entries)
    if tb is None:
        if _adjudication_total_ending(entries) is None:
            tb = _not_executed(CHECK_TB_DIFF, "missing_adjudication_rows", "E1-1 审定表尚无可汇总的明细行")
        else:
            tb = _not_executed(CHECK_TB_DIFF, "missing_tb_amount", "E1-1 尚无试算平衡表数，请先统一刷新")
    balance = check_balance_check(entries) or _not_executed(
        CHECK_BALANCE, "missing_adjustment_rows", "E1-5 调整分录表尚未填写")
    reconciliation = reconciliation_diff_check(entries) or _not_executed(
        CHECK_RECONCILIATION_DIFF, "missing_reconciliation_rows", "E1-6 银行存款余额调节表尚未填写")
    statement = statement_cross_check(entries)
    if statement is None:
        code, reason = _statement_missing(entries)
        statement = _not_executed(CHECK_STATEMENT_CROSS, code, reason)
    stored = adjudication_vs_stored_total_check(entries)
    if stored is None:
        from app.services.formula_hub.e1_adjudication_values import STORED_TOTAL_ITEMS, audited_by_code

        if audited_by_code(entries) is None:
            stored = _not_executed(CHECK_ADJUDICATION_VS_STORED, "missing_adjudication_rows",
                                   "E1-1 审定表尚无可汇总的明细行")
        elif not any(str(entries.get(item) or "").strip() for item in STORED_TOTAL_ITEMS):
            stored = _not_executed(CHECK_ADJUDICATION_VS_STORED, "missing_stored_totals",
                                   "E1-1 尚无按科目码保存的审定合计")
        else:
            stored = _not_executed(CHECK_ADJUDICATION_VS_STORED, "not_executed",
                                   "当前数据不足以核对逐行汇总与库存审定合计")
    return [tb, balance, reconciliation, statement, stored]


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """一致性门禁的旧契约：只返回已有布尔结论，数据不足不进入门禁。"""
    return [c for c in subject_check_outcomes(entries, tb_rows) if c.get("status") != "not_executed"]