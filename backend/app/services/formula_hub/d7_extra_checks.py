"""D7 合同负债的后端勾稽（spec d-cycle-formula-second-tier-closure R1，2026-12-17）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d5_extra_checks` /
:mod:`d6_extra_checks`）与试算表行 ``tb_rows``；:func:`subject_checks` 是
``formula_subjects.SUBJECTS["D7"].check_producer`` 的产出入口（经
``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

六条勾稽全部 ``warn=False``（只进运行记录与公式中心、不新增推送告警，同 D5/D6 样板）。口径逐条钉死
（证据 ``tmp_d_cycle_verification/D7_FACTS.md``，2026-12-17 读前端源码核实），**容差逐条不同，勿抽成单一常量**：

* :func:`aging_tb_check`（``d7.aging_tb_diff``，``|diff| < 0.005``）：D7-1 账龄合计期末审定 − 试算平衡表数，
  前端权威 ``useD7Adjudication.trialBalanceDiff``（只比期末：模型 ``trialBalance.current`` 手工格优先，
  其次推送传入的 ``tb_rows`` 2205 期末审定——页面 ``tbSeedAmount`` 种子后端快照拿不到，宁缺勿造）；
* :func:`cross_validation_check`（``d7.cross_validation``，``|diff| <= 0.01``）：性质小计期末审定 − 账龄合计
  期末审定；两个可被独立覆盖的模型段，非恒真，前端权威 ``useD7Adjudication`` 交叉校验行；
* :func:`detail_tb_check`（``d7.detail_tb_check``，``|diff| < 0.005``）：D7-2 明细合计期末 / 期初审定 −
  试算平衡表 2205 期末 / 年初（与 D7-1 账龄核对同源：D7-1 审定表的试算表锚点优先，其次 ``tb_rows``；
  前端 ``useD7Detail.verificationRow`` 同读锚点）；明细没有行 / 两期都取不到试算表数不产出。🔴 2026-12-22 前读
  ``D7-2-tb-*Audited`` 两个没有写入方的键、缺失当 0 ⇒ 有明细即恒判不一致；
* :func:`debit_split_check` / :func:`credit_split_check`（``d7.debit_split_diff`` / ``d7.credit_split_diff``，
  ``|diff| < 0.005``）：``D7-4-*-total`` − Σ ``D7-4-*-rows[].amount``（🔴 方向是 total 减行合计；total 由
  公式管理刷新按 2205 叶子发生额写入，rows 由页面落库）；任一侧缺失不产出；
* :func:`adjustment_balance_check`（``d7.adjustment_balance``，``|diff| <= 0.01``）：D7-3 Σ借 − Σ贷
  （🔴 **≤ 0.01** 不是严格小于，与 ``checklist_aggregates._aggregate_d7_adjustment_balance`` 同判定）。

**不建** ``d7.aging_tb_diff_prior``：前端只有 ``trialBalance.current`` 期末权威，无期初 ⇒ 宁缺勿造
（design §2 修正记录 1）。D7-1 变动额 / 变动率不建独立勾稽，随波次 2 值绑定转正（design §3）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

# 🔴 导入顺序即依赖顺序：checklist_aggregates ↔ checklist_value_sources 互相导入，
# 先经 checklist_value_sources 进入才能完成初始化（同 d6_extra_checks）
from app.services.formula_hub.checklist_value_sources import _SUMMARY_ROW_ID  # noqa: F401 确保初始化
from app.services.formula_hub import d7_adjudication as m
from app.services.formula_push.js_compat import parse_num

CHECK_AGING_TB_DIFF = "d7.aging_tb_diff"
CHECK_CROSS_VALIDATION = "d7.cross_validation"
CHECK_DETAIL_TB_CHECK = "d7.detail_tb_check"
CHECK_DEBIT_SPLIT_DIFF = "d7.debit_split_diff"
CHECK_CREDIT_SPLIT_DIFF = "d7.credit_split_diff"
CHECK_ADJUSTMENT_BALANCE = "d7.adjustment_balance"
EXTRA_CHECK_IDS = (CHECK_AGING_TB_DIFF, CHECK_CROSS_VALIDATION, CHECK_DETAIL_TB_CHECK,
                   CHECK_DEBIT_SPLIT_DIFF, CHECK_CREDIT_SPLIT_DIFF, CHECK_ADJUSTMENT_BALANCE)

#: 账龄↔试算表 / 明细核对 / 分拆核对容差（前端页面无显式容差，照 D3/D5 先例 ``< 0.005``）
_TOL_STRICT = 0.005
#: 交叉验证 / 借贷平衡容差（前端 ``Math.abs(diff) <= 0.01``，含等号）
_TOL_LOOSE = 0.01
#: 试算表科目（D7 = 合同负债 2205；``tb_rows`` 按 code_note_rows 单码合成）
_TB_CODE = "2205"
#: ``tb_rows`` 2205 行按期取值的字段（code_note_rows 审定口径：期末 ``ending`` / 期初 ``opening``）
_TB_ROW_FIELDS = {"current": ("ending", "ending_resolved"), "prior": ("opening", "opening_resolved")}


def _quiet(check_id: str, ok: bool, diff: float, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": round(diff, 2), "message": message, "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]]:
    if not remark or not isinstance(remark, str):
        return []
    try:
        data = json.loads(remark)
    except (TypeError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


# ── d7.aging_tb_diff（D7-1 账龄合计 ↔ 试算平衡表数） ──────────────────────


def _tb_amount(model: Mapping[str, Any], tb_rows: list[dict] | None, period: str = "current") -> float | None:
    """试算平衡表数（2205 审定口径）：D7-1 审定表的试算表锚点优先，其次推送传入的 ``tb_rows`` 2205 行。

    ``period`` = ``current``（期末）/ ``prior``（期初）。锚点即模型 ``trialBalance.current`` / ``.prior``
    （``D7-1-adj-aging-trial-balance-currentAudited`` / ``-priorAudited``，公式推送写入
    ``TB('2205','期末余额')`` / ``TB('2205','年初余额')``）。前端审定表回退链第三级 ``tbSeedAmount`` 是 render
    下发的四表种子，推送快照拿不到 ⇒ 前两级都没有时返回 None（不产出）。
    """
    manual = model["trialBalance"][period]
    if manual is not None:
        return float(manual)
    if not tb_rows:
        return None
    row = next((r for r in tb_rows if str(r.get("key") or "").endswith(f"-note-{_TB_CODE}")
                and not r.get("is_total") and not r.get("is_memo")), None)
    field, resolved = _TB_ROW_FIELDS[period]
    if row is None or not row.get(resolved):
        return None
    return float(row.get(field) or 0)


def aging_tb_check(entries: Mapping[str, Any], tb_rows: list[dict] | None,
                   segments: Sequence[Sequence[Any]] | None = None) -> dict[str, Any] | None:
    """D7-1 账龄合计期末审定 − 试算平衡表数（``< 0.005`` 一致）；明细没有行 / TB 两级都缺 ⇒ None。"""
    model = m.totals_from_remarks(entries, _segments_or_default(segments))
    if not model["hasDetail"]:
        return None  # 账龄合计来自手工录入，与试算表核对没有意义（同 gap_reason）
    tb = _tb_amount(model, tb_rows)
    if tb is None:
        return None
    mine = round(float(model["aging"]["total"]["current"]["audited"]), 2)
    diff = round(mine - round(tb, 2), 2)
    ok = abs(diff) < _TOL_STRICT
    return _quiet(CHECK_AGING_TB_DIFF, ok, diff,
                  f"D7-1 账龄合计期末审定 {mine:,.2f} 与试算平衡表 2205 {round(tb, 2):,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── d7.cross_validation（性质小计 ↔ 账龄合计） ────────────────────────────


def cross_validation_check(entries: Mapping[str, Any],
                           segments: Sequence[Sequence[Any]] | None = None) -> dict[str, Any] | None:
    """性质小计期末审定 − 账龄合计期末审定（``<= 0.01`` 一致）；明细没有行 ⇒ None。

    两段来自同一批明细但可被独立覆盖（override）⇒ 非恒真（前端权威同为两段相减，容差 0.01）。
    """
    model = m.totals_from_remarks(entries, _segments_or_default(segments))
    if not model["hasDetail"]:
        return None
    nature = round(float(model["nature"]["subtotal"]["current"]["audited"]), 2)
    aging = round(float(model["aging"]["total"]["current"]["audited"]), 2)
    diff = round(nature - aging, 2)
    ok = abs(diff) <= _TOL_LOOSE
    return _quiet(CHECK_CROSS_VALIDATION, ok, diff,
                  f"D7-1 按性质小计期末审定 {nature:,.2f} 与按账龄合计期末审定 {aging:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── d7.detail_tb_check（D7-2 明细合计 ↔ 试算平衡表 2205） ─────────────────


def detail_tb_check(entries: Mapping[str, Any], tb_rows: list[dict] | None = None,
                    segments: Sequence[Sequence[Any]] | None = None) -> dict[str, Any] | None:
    """D7-2 明细合计期末 / 期初审定 − 试算平衡表 2205 期末 / 年初；明细没有行 / 两期都取不到试算表数 ⇒ None。

    试算平衡表数与 D7-1 账龄核对同源（:func:`_tb_amount`），某一期取不到就只比另一期。
    🔴 2026-12-22 修：原先读 ``D7-2-tb-priorAudited`` / ``D7-2-tb-currentAudited``，这两个键全仓没有写入方、
    页面也没有输入框，缺失又按 0 比 ⇒ D7-2 一有明细，这条 blocking 勾稽就恒判「不一致」、差额 = 明细合计。
    """
    model = m.totals_from_remarks(entries, _segments_or_default(segments))
    if not model["hasDetail"]:
        return None
    total = model["detailTotal"]  # {endAudited, priorAudited, endUnadjusted, priorUnadjusted}（class_model.detail_total）
    out: dict[str, Any] | None = None
    for side, mine_raw, period in (("期末", total["endAudited"], "current"),
                                   ("期初", total["priorAudited"], "prior")):
        tb = _tb_amount(model, tb_rows, period)
        if tb is None:
            continue
        mine = round(float(mine_raw), 2)
        diff = round(mine - round(tb, 2), 2)
        ok = abs(diff) < _TOL_STRICT
        item = _quiet(CHECK_DETAIL_TB_CHECK, ok, diff,
                      f"D7-2 明细合计{side}审定 {mine:,.2f} 与试算平衡表 2205 {side} {round(tb, 2):,.2f}"
                      f"{' 一致' if ok else f' 差 {diff:,.2f}'}")
        # 两期都不一致时保留先算的（期末）；期末一致而期初不一致时报期初那期
        out = item if out is None or (not ok and out["ok"]) else out
    return out


# ── d7.debit_split_diff / d7.credit_split_diff（D7-4 分拆 ↔ TB total） ────


def _split_check(entries: Mapping[str, Any], side: str, check_id: str, label: str) -> dict[str, Any] | None:
    total_raw = str(entries.get(f"D7-4-{side}-total") or "").strip()
    rows = _json_rows(entries.get(f"D7-4-{side}-rows"))
    if not total_raw or not rows:
        return None  # total 由公式管理刷新写入、rows 由页面落库；任一侧缺失无从比较
    total = round(parse_num(total_raw), 2)
    rows_sum = round(sum(parse_num(r.get("amount")) for r in rows), 2)
    diff = round(total - rows_sum, 2)
    ok = abs(diff) < _TOL_STRICT
    return _quiet(check_id, ok, diff,
                  f"D7-4 {label}发生额合计 {rows_sum:,.2f} 与试算表 {label}方发生额 {total:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


def debit_split_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``D7-4-debit-total − Σ debit-rows[].amount``（``< 0.005``）；任一侧缺失 ⇒ None。"""
    return _split_check(entries, "debit", CHECK_DEBIT_SPLIT_DIFF, "借方")


def credit_split_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """``D7-4-credit-total − Σ credit-rows[].amount``（``< 0.005``）；任一侧缺失 ⇒ None。"""
    return _split_check(entries, "credit", CHECK_CREDIT_SPLIT_DIFF, "贷方")


# ── d7.adjustment_balance（D7-3 借贷平衡） ────────────────────────────────


def adjustment_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ D7-3 借 − Σ 贷（``<= 0.01`` 平衡，含等号，与聚合器同判定）；没有分录行 ⇒ None。"""
    rows = _json_rows(entries.get("D7-3-rows"))
    if not rows:
        return None
    debit = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = round(debit - credit, 2)
    ok = abs(diff) <= _TOL_LOOSE
    return _quiet(CHECK_ADJUSTMENT_BALANCE, ok, diff,
                  f"D7-3 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── Check_Producer 入口 ──────────────────────────────────────────────────


def default_segments() -> list[tuple]:
    """账龄段读不到时的兜底（与 ``linkage_d7`` 的 ``lc.segments`` 同一回退：D7 默认 THREE_YEAR）。"""
    from app.services import aging_config_service as acs

    return [(s.key, s.label, s.dayFrom)
            for s in acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D7"]]]


def _segments_or_default(segments: Sequence[Sequence[Any]] | None) -> Sequence[Sequence[Any]]:
    return segments if segments else default_segments()


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D7 的 Check_Producer（``formula_subjects.SUBJECTS["D7"].check_producer``）。

    账龄段不传按 D7 默认段（THREE_YEAR）兜底——段配置只影响「手工录入审定表」时账龄行读哪些格，
    明细在时账龄合计只按明细行算（同 :mod:`d3_aging_tb_check.subject_checks`）。
    """
    out = [aging_tb_check(entries, tb_rows), cross_validation_check(entries),
           detail_tb_check(entries, tb_rows), debit_split_check(entries), credit_split_check(entries),
           adjustment_balance_check(entries)]
    return [c for c in out if c is not None]