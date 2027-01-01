"""G 循环（投资）首批后端勾稽（spec g-cycle-formula-second-tier-closure 任务 4.2，2026-12-18）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d6_extra_checks`）；
``g{c}_subject_checks`` 是 ``formula_subjects.SUBJECTS["G{c}"].check_producer`` 的产出入口
（G 系经 ``formula_push/bindings/balance_adj.BalanceAdjudicationBinding.entry_checks`` 调用，
结果进运行记录 ``detail.checks``）。

口径唯一来源 ``tmp_g_formula_review/CHECK_FACTS.md``（2026-12-18 逐条读前端钉死）。
首批 7 条必建（4.1 裁决），单文件按科分节（CHECK_FACTS §5.1 裁决：借贷平衡 + tb_diff
两族共用解析工具，单文件更省；一科一节的注释边界照 D 循环语义）：

* ``g1.tb_diff``（元数据 ``g1-1.trial-balance-diff``）：G1-1 账面余额合计（审定）− TB 1101。
  左值从 ``G1-1-rows`` keyed store 复算「carrying 小计 − 超过一年到期行」；右值 = 实时试算表 1101
  （``tb_rows``，推送与门禁都传），取不到时回退推送键 ``G1-1-tb-amount``（``G{c}.tb_amount`` 规则落库快照），
  快照与实时不一致时说明里写出两个数（2027-01-01，G4/G5 同）。🔴 不用 ``G1-1-adjudicated-amount``
  事件链——G1 科目码双源冲突（审定表发 1101、宿主只收 1501）致该键从未写入（CHECK_FACTS §0.1）。
* ``g1.voucher_balance``（``g1-3.voucher-balance-check``）：G1-3 Σ借 − Σ贷，|diff| < 0.005。
* ``g4.tb_diff``：G4-1 净值（审定）− TB 1504。左值 = 原值审定 − 减值审定 − 原值一年内到期
  （页面 footer-variance = net__net.closingAudited − trialBalanceAmount 的等价展开）。
* ``g4.balance_tolerance``（``g4-3.balance-tolerance``）：G4-3 Σ借 − Σ贷，|diff| < 0.005。
* ``g5.tb_check``（``g5-1.tb-check``）：G5-1 净额审定 − TB 1531。净额 =（余额小计 − 一年内）
  −（坏账小计 − 一年内），审定 = 未审 + AJE + RJE。
* ``g5.voucher_balance``（``g5-3.balanced``）：G5-4 Σ借 − Σ贷，|diff| < **0.01**
  （前端 ``isDebitCreditBalanced`` 容差，与 G1/G4 的 0.005 不同——容差逐条不同不抽常量）。
* ``g6.voucher_balance``（``g6-4.balance-tolerance``）：G6-4 Σ借 − Σ贷，|diff| < 0.005。

4.1 裁决**不建**：``g6.tb_diff``（可选缓建，G6 页面键科目码混乱）、``g13.fv_cross``
（语义与 design 假设不符 + 数据链空，改期；若后续做改做 ``g13.writeback_mismatch``）、
``g4.rate_warnings``（预警非勾稽，留 REALTIME）、其余科目借贷平衡族（数据链未就绪）。

纪律（D7 教训 + CHECK_FACTS §5）：三态（数据不足不产出，宁缺勿造）；金额 round 2；
``warn=False``（只进运行记录与公式中心，不新增推送告警）；diff 符号 = 本表 − 对方；
借贷平衡全 0 分录视为未录入不产出（G6 ``loadEntries`` 空表给一条全 0 空行，后端侧规避）。
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub.tb_side import resolve_tb_side
from app.services.formula_push.js_compat import parse_num

CHECK_G1_TB_DIFF = "g1.tb_diff"
CHECK_G1_VOUCHER_BALANCE = "g1.voucher_balance"
CHECK_G4_TB_DIFF = "g4.tb_diff"
CHECK_G4_BALANCE_TOLERANCE = "g4.balance_tolerance"
CHECK_G5_TB_CHECK = "g5.tb_check"
CHECK_G5_VOUCHER_BALANCE = "g5.voucher_balance"
CHECK_G6_VOUCHER_BALANCE = "g6.voucher_balance"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (
    CHECK_G1_TB_DIFF, CHECK_G1_VOUCHER_BALANCE,
    CHECK_G4_TB_DIFF, CHECK_G4_BALANCE_TOLERANCE,
    CHECK_G5_TB_CHECK, CHECK_G5_VOUCHER_BALANCE,
    CHECK_G6_VOUCHER_BALANCE,
)

# ── 共用工具 ────────────────────────────────────────────────────────────────


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2),
            "message": message, "warn": False}


def _keyed_store(remark: Any) -> dict[str, dict[str, Any]] | None:
    """keyed store（``{rowKey: cell}``）；键缺失 / 空 / 解析失败 / 数组 / 空对象 ⇒ None（三态不产出）。

    与 I 系 ``_json_rows`` 同语义：「没存过」与「存了空对象」都视为无数据。
    🔴 只做「是对象」的浅判：G1/G4/G5 审定表 store 的键集合由前端行定义决定，
    后端不复制行定义（行定义变更时后端复算式跟着改，见各科目注记）。
    """
    if not remark or not isinstance(remark, str):
        return None
    try:
        data = json.loads(remark)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not data:
        return None
    # 值必须是 dict；值全空 dict 的条目仍算有内容（G5 等前端把占位行也落库，与 I 系
    # 「dict 行即有行」同语义——判定无数据交给各科目复算链的 leaf 存在性检查）
    return {str(k): v for k, v in data.items() if isinstance(v, dict)} or None


def _voucher_rows(remark: Any) -> list[dict[str, Any]] | None:
    """调整分录行数组（``[{debitAmount, creditAmount, ...}]``）；键缺失 / 解析失败 / 非数组 ⇒ None。

    前端 normalize 的回退链 ``debitAmount ?? debit`` 在此复刻（G1-3/G4-3/G5-4/G6-4 同构）。
    """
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


def _amount(cell: Mapping[str, Any], *fields: str) -> float:
    """行/单元格上第一个出现过的字段求和（前端回退链 ``primary ?? fallback`` 同语义）。"""
    for field in fields:
        if cell.get(field) is not None:
            return parse_num(cell[field])
    return 0.0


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


def _tb_side(entries: Mapping[str, Any], items: tuple[str, ...], tb_rows: list[dict] | None,
             code: str) -> tuple[float | None, str, str]:
    """右值：实时 TB 该科目优先，取不到按 ``items`` 顺序取页面 / 推送键；末项是推送快照键。"""
    return resolve_tb_side([(item, _number(entries.get(item))) for item in items],
                           _tb_ending(tb_rows, code), f"TB {code}", pushed_item=items[-1])


def _tb_ending(tb_rows: list[dict] | None, code: str) -> float | None:
    """``code_note_rows`` 中某科目的期末值；缺码或未解析不当 0。"""
    if not tb_rows:
        return None
    for row in tb_rows:
        key = str(row.get("key") or "")
        if key.rpartition("-note-")[2] == code and not row.get("is_total") and not row.get("is_memo"):
            return float(row.get("ending") or 0) if row.get("ending_resolved") else None
    return None


def _tb_diff(check_id: str, mine_label: str, mine_item: str, mine: float | None,
             tb_item: str, tb_raw: Any, tol_note: str = "") -> dict[str, Any] | None:
    """审定合计 − TB 推送键通用体；两侧任一读不到 ⇒ None。diff = 本表 − 对方（页面同向）。"""
    if mine is None:
        return None
    tb = _number(tb_raw)
    if tb is None:
        return None
    raw_diff = mine - tb
    ok = abs(raw_diff) <= 0.005  # 前端 |variance| > 0.005 才告警 ⇒ ≤ 判过；round 只用于展示
    diff = round(raw_diff, 2)
    return _quiet(check_id, ok, diff,
                  f"{mine_label} {mine:,.2f} 与试算表 {tb:,.2f}（{tb_item}）"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}{tol_note}")


def _verdict(diff: float, tol: float) -> str:
    return " 借贷平衡" if abs(diff) < tol else f" 不平衡，差 {diff:,.2f}"


def _balance(check_id: str, item: str, label: str, debit: float, credit: float, tol: float) -> dict[str, Any]:
    raw_diff = debit - credit
    ok = abs(raw_diff) < tol  # 前端比较的是未 round 的差（round 只用于展示）
    diff = round(raw_diff, 2)
    return _quiet(check_id, ok, diff,
                  f"{label} Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}{_verdict(diff, tol)}")


# ── G1（交易性金融资产） ────────────────────────────────────────────────────
# 审定合计复算链（useG1Adjudication.buildRows，前端权威）：
#   leaf 审定 = closingUnadjusted + closingAdjustment（carrying 层不可编辑，纯派生）
#   carrying 小计 = Σ cost/fv 全 leaf 审定（carrying leaf = cost leaf + fv leaf 逐格相加）
#   合计 = carrying 小计 − footer-over-one-year 审定
# ⇒ 等价于「Σ cost 审定 + Σ fv 审定 − 超一年审定」；leaf 集合由前端行定义决定，
#   这里按「carrying 前缀行不重复计」过滤（rowKey 形如 carrying-trading-debt）。


def _g1_closing_audited_total(store: Mapping[str, Mapping[str, Any]]) -> float | None:
    """G1-1 账面余额（公允价值）合计（审定，期末）；没有任何可编辑 leaf ⇒ None（未录入）。"""
    def audited(prefix: str) -> float:
        return sum(parse_num(cell.get("closingUnadjusted")) + parse_num(cell.get("closingAdjustment"))
                   for key, cell in store.items()
                   if key.startswith(prefix) and key.count("-") >= 2
                   and not key.endswith("__class") and not key.endswith("__subtotal")
                   and key != "footer-over-one-year" and not key.startswith("footer-"))
    total = audited("cost-") + audited("fv-")
    total -= parse_num((store.get("footer-over-one-year") or {}).get("closingUnadjusted"))
    total -= parse_num((store.get("footer-over-one-year") or {}).get("closingAdjustment"))
    has_leaf = any(k.startswith(("cost-", "fv-")) and k.count("-") >= 2
                   and not k.endswith("__class") and not k.endswith("__subtotal") for k in store)
    return round(total, 2) if has_leaf else None


def g1_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """G1-1 审定合计 − TB 1101；实时 TB 优先，取不到时页面键 → 推送键（:func:`resolve_tb_side`）。"""
    store = _keyed_store(entries.get("G1-1-rows"))
    total = _g1_closing_audited_total(store) if store else None
    tb, tb_item, note = _tb_side(entries, ("G1-1-tb", "G1-1-tb-amount"), tb_rows, "1101")
    return _tb_diff(CHECK_G1_TB_DIFF, "G1-1 账面余额合计（审定）", "G1-1-rows",
                    total, tb_item, tb,
                    "（页面口径为精确比较，后端按 0.005 判）" + note)


def g1_voucher_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """G1-3 Σ借 − Σ贷，|diff| < 0.005（``useG1Adjustment.isBalanced`` 严格小于）；无分录 ⇒ None。"""
    rows = _voucher_rows(entries.get("G1-3-rows"))
    if rows is None:
        return None
    debit = sum(_amount(r, "debitAmount", "debit") for r in rows)
    credit = sum(_amount(r, "creditAmount", "credit") for r in rows)
    if debit == 0 and credit == 0:
        return None
    return _balance(CHECK_G1_VOUCHER_BALANCE, "G1-3-rows", "G1-3 调整分录", debit, credit, 0.005)


# ── G4（债权投资） ─────────────────────────────────────────────────────────
# 净值复算链（useG4MainAdjudication）：
#   leaf 审定 = closingUnadjusted + closingAdjustment（audited()）
#   净值审定 = 原值审定（individual + portfolio）− 减值审定（individual + portfolio）
#              − 原值一年内到期审定（original__one-year 也是 cell，走同式）
#   （页面 footer-variance = net__net.closingAudited − trialBalanceAmount；net__net = 净值
#     两 leaf 之和，每个 leaf = 对应 original − impairment，再减 original__one-year）


def _g4_net_audited_total(store: Mapping[str, Mapping[str, Any]]) -> float | None:
    """G4-1 债权投资净值（审定，期末）；原值 leaf 都没有 ⇒ None（未录入）。"""
    def audited(row_key: str) -> float:
        cell = store.get(row_key) or {}
        return parse_num(cell.get("closingUnadjusted")) + parse_num(cell.get("closingAdjustment"))

    has_leaf = any(store.get(k) for k in ("original-individual", "original-portfolio"))
    if not has_leaf:
        return None
    total = audited("original-individual") + audited("original-portfolio")
    total -= audited("impairment-individual") + audited("impairment-portfolio")
    total -= audited("original__one-year")
    return round(total, 2)


def _g4_component_live(tb_rows: list[dict] | None) -> float | None:
    """门禁传入的原值 − 减值（尚未扣一年内到期）。旧的 ``G4-note-1504`` 行不走这里。"""
    from app.services.four_table.g4_tb_net import TB_NET_KEY

    if not tb_rows:
        return None
    for row in tb_rows:
        if str(row.get("key") or "") == TB_NET_KEY and row.get("ending_resolved") and not row.get("is_total"):
            return float(row.get("ending") or 0)
    return None


def g4_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """G4-1 净值（审定）−（原值试算 − 减值试算 − 一年内到期）；没有净额行时仍认旧的 1504 行。"""
    store = _keyed_store(entries.get("G4-1-rows"))
    total = _g4_net_audited_total(store) if store else None
    component = _g4_component_live(tb_rows)
    if component is not None:
        from app.services.formula_hub.tb_side import resolve_tb_side
        from app.services.four_table.g4_tb_net import one_year_audited

        live = round(component - float(one_year_audited(entries)), 2)
        tb, tb_item, note = resolve_tb_side(
            [("G4-1-tb-amount", _number(entries.get("G4-1-tb-amount")))],
            live, "TB净额", pushed_item="G4-1-tb-amount",
        )
    else:
        tb, tb_item, note = _tb_side(entries, ("G4-1-tb-amount",), tb_rows, "1504")
    return _tb_diff(CHECK_G4_TB_DIFF, "G4-1 债权投资净值（审定）", "G4-1-rows",
                    total, tb_item, tb, note)


def g4_balance_tolerance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """G4-3 Σ借 − Σ贷，|diff| < 0.005（``useG4MainAdjustment.isBalanced`` 严格小于）；无分录 ⇒ None。"""
    rows = _voucher_rows(entries.get("G4-3-rows"))
    if rows is None:
        return None
    debit = sum(_amount(r, "debitAmount", "debit") for r in rows)
    credit = sum(_amount(r, "creditAmount", "credit") for r in rows)
    if debit == 0 and credit == 0:
        return None
    return _balance(CHECK_G4_BALANCE_TOLERANCE, "G4-3-rows", "G4-3 调整分录", debit, credit, 0.005)


# ── G5（长期应收款） ───────────────────────────────────────────────────────


def _g5_section_audited(store: Mapping[str, Mapping[str, Any]], section: str) -> float:
    """G5 某区块（gross / provision）一年以上审定 = 小计审定 − 一年内到期审定；

    小计审定 = Σ leaf（individual + collective-business + collective-customer）
               ×（未审 + AJE + RJE）；leaf 集合照前端 ``leafKeysForSection``。
    """
    def audited(row_key: str) -> float:
        cell = store.get(row_key) or {}
        return (parse_num(cell.get("closingUnadjusted")) + parse_num(cell.get("closingAJE"))
                + parse_num(cell.get("closingRJE")))

    subtotal = sum(audited(f"{section}-{k}") for k in
                   ("individual", "collective-business", "collective-customer"))
    return subtotal - audited(f"{section}-one-year")


def _g5_net_audited_total(store: Mapping[str, Mapping[str, Any]]) -> float | None:
    """G5-1 长期应收款净额（审定，期末）= 余额一年以上 − 坏账一年以上；无 leaf ⇒ None。"""
    has_leaf = any(store.get(f"gross-{k}") for k in
                   ("individual", "collective-business", "collective-customer"))
    if not has_leaf:
        return None
    net = _g5_section_audited(store, "gross") - _g5_section_audited(store, "provision")
    return round(net, 2)


def g5_tb_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """G5-1 净额（审定）− TB 1531；实时 TB 优先，取不到时回退推送键。"""
    store = _keyed_store(entries.get("G5-1-rows"))
    total = _g5_net_audited_total(store) if store else None
    tb, tb_item, note = _tb_side(entries, ("G5-1-tb-amount",), tb_rows, "1531")
    return _tb_diff(CHECK_G5_TB_CHECK, "G5-1 长期应收款净额（审定）", "G5-1-rows",
                    total, tb_item, tb,
                    "（页面无告警阈值，后端按平台惯例 0.005）" + note)


def g5_voucher_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """G5-4 Σ借 − Σ贷，|diff| < **0.01**（``useG5FormulaEngine.isDebitCreditBalanced`` 严格小于，
    与 G1/G4/G6 的 0.005 不同）；无分录 ⇒ None。"""
    rows = _voucher_rows(entries.get("G5-4-rows"))
    if rows is None:
        return None
    debit = sum(_amount(r, "debitAmount", "debit") for r in rows)
    credit = sum(_amount(r, "creditAmount", "credit") for r in rows)
    if debit == 0 and credit == 0:
        return None
    return _balance(CHECK_G5_VOUCHER_BALANCE, "G5-4-rows", "G5-4 调整分录", debit, credit, 0.01)


# ── G6（其他债权投资） ─────────────────────────────────────────────────────


def g6_voucher_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """G6-4 Σ借 − Σ贷，|diff| < 0.005（``useG6MainAdjustment.isBalanced`` 严格小于）；
    无分录 / 全 0（前端 ``loadEntries`` 空表给一条全 0 空行，后端视为未录入）⇒ None。"""
    rows = _voucher_rows(entries.get("G6-4-rows"))
    if rows is None:
        return None
    debit = sum(_amount(r, "debitAmount", "debit") for r in rows)
    credit = sum(_amount(r, "creditAmount", "credit") for r in rows)
    if debit == 0 and credit == 0:
        return None
    return _balance(CHECK_G6_VOUCHER_BALANCE, "G6-4-rows", "G6-4 调整分录", debit, credit, 0.005)


# ── check_producer 入口（任务 4.3 登记 SUBJECTS["G{c}"].check_producer 后生效） ──

_PRODUCERS: dict[str, tuple] = {
    "G1": (g1_tb_diff_check, g1_voucher_balance_check),
    "G4": (g4_tb_diff_check, g4_balance_tolerance_check),
    "G5": (g5_tb_check, g5_voucher_balance_check),
    "G6": (g6_voucher_balance_check,),
}


def g1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """G1 的 Check_Producer（``formula_subjects.SUBJECTS["G1"].check_producer``）。

    调用约定 ``(entries, tb_rows)`` 双参（同 f/i 系）；tb_diff 族右值以 ``tb_rows`` 的实时试算表为准，
    取不到时回退 ``G{c}-1-tb-amount`` 推送快照（:func:`_tb_side`）。
    """
    out = [g1_tb_diff_check(entries, tb_rows), g1_voucher_balance_check(entries)]
    return [c for c in out if c is not None]


def g4_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """G4 的 Check_Producer（同 G1，右值实时 TB 1504 优先）。"""
    out = [g4_tb_diff_check(entries, tb_rows), g4_balance_tolerance_check(entries)]
    return [c for c in out if c is not None]


def g5_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """G5 的 Check_Producer（同 G1，右值实时 TB 1531 优先）。"""
    out = [g5_tb_check(entries, tb_rows), g5_voucher_balance_check(entries)]
    return [c for c in out if c is not None]


def g6_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """G6 的 Check_Producer（只有借贷平衡，不消费 ``tb_rows``）。"""
    out = [g6_voucher_balance_check(entries)]
    return [c for c in out if c is not None]


def subject_checks_for(wp_code: str, entries: Mapping[str, Any]) -> list[dict[str, Any]]:
    """按科目产出勾稽结果（不传 ``tb_rows`` ⇒ tb_diff 族右值只取 ``G{c}-1-tb-amount`` 推送快照；
    要按实时试算表核对用 ``g{c}_subject_checks(entries, tb_rows)``）。"""
    producers = _PRODUCERS.get(wp_code)
    if producers is None:
        return []
    return [c for c in (p(entries) for p in producers) if c is not None]