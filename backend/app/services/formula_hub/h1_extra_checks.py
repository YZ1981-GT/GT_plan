"""H1 固定资产的后端勾稽（spec h-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d5_extra_checks`）与试算表行
``tb_rows``；:func:`subject_checks` 是 ``formula_subjects.SUBJECTS["H1"].check_producer`` 的产出入口
（经 ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

口径全部摘自 ``tmp_h_formula_review/CHECKS_FINAL.md``（唯一口径来源，键名/容差写错=恒不产出）：

* :func:`triangle_check`：三层滚动核对（元数据 ``h1-1.triangle-reconciliation``）——
  期末 = 期初 + 增 − 减，原值层 inc=debit / dec=credit，备抵层反向（inc=credit / dec=debit）；
  前端权威 ``useH1Adjudication.reconciliationResults``（容差 ``0.01`` 严格 ``<``）；
* :func:`difference_check`：审定合计 ↔ TB 1601/1602/1603（元数据 ``h1-1.difference-rows``）——
  前端权威 ``useH1Adjudication.differenceRows``（该 computed 无判据 ⇒ 容差定 ``0.01``，D 系先例）；
  🔴 前端 TB 侧走 render seed 不落库，后端直查推送传入的 ``tb_rows`` 属**不同读点**；
* :func:`aje_rje_check`：H1-3 汇总 AJE/RJE ↔ 本表 AJE/RJE（元数据 ``h1-1.adjustment-check``）——
  前端权威 ``useH1Adjudication.adjustmentCheck``，告警双门槛（h3 合计非零且差额超容差才报）。

三态：任一侧行键缺失 / JSON 解析失败 ⇒ 该条**不产出**（H 系前端把键缺失当 0，后端必须补，宁缺勿造）。
``warn=False``：只进运行记录与公式中心，不新增推送告警（同 D1 ``_quiet``）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_TRIANGLE = "h1.triangle"
CHECK_TB_DIFF = "h1.tb_diff"
CHECK_AJE_RJE = "h1.aje_rje_check"
#: 三层滚动 / TB 核对 / 调整核对容差（前端 ``Math.abs(difference) < 0.01`` 字面量）
_TOL = 0.01

#: 三区块行清单（前端 useH1Adjudication 保存时已 filter 掉 isSubtotal ⇒ 落库行都是明细行）
_BLOCKS: tuple[tuple[str, str], ...] = (
    ("H1-1-cost-rows", "原值"),
    ("H1-1-dep-rows", "累计折旧"),
    ("H1-1-impair-rows", "减值准备"),
)
#: 调整分录表（H1-3；行字段 category/entryType/debitAmount/creditAmount 同 useH1Adjustment）
_ADJ_ITEM = "H1-3-rows"

#: 科目码来源：``formula_push/bindings/balance_adj._SPECS["H1"].account_codes``
#: （推送同源，不在这里另抄一份——CHECKS_FINAL 铁律）；本条勾稽按三区块逐码核对，逐码字面量
#: 与审定表分类一一对应（1601 原值 / 1602 累计折旧 / 1603 减值准备），与前端 differenceRows 相同。
_TB_CODES: tuple[tuple[str, str], ...] = (
    ("1601", "原值"), ("1602", "累计折旧"), ("1603", "减值准备"),
)


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]] | None:
    """行清单解析；键缺失 / 非数组 / 解析失败 ⇒ ``None``（三态：不产出）。"""
    if not remark or not isinstance(remark, str):
        return None
    try:
        data = json.loads(remark)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    rows = [r for r in data if isinstance(r, dict)]
    return rows or None


def _sum_field(rows: list[dict[str, Any]], field: str) -> float:
    return sum(parse_num(r.get(field)) for r in rows)


# ── h1.triangle（三层滚动核对） ─────────────────────────────────────────────


def triangle_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """期末 −（期初 + 增 − 减），三层逐层核对；任一层行键缺失 ⇒ None。

    前端 ``reconciliationResults`` 对三层各算一个 difference、逐层判 ``|difference| < 0.01``；
    后端把三层合成一条勾稽（``diff`` 记最大偏离、``ok`` = 三层全平衡），三区块缺一层不产出。
    """
    layers: list[tuple[str, float, float, float, float]] = []
    worst = 0.0
    ok_all = True
    for item, label in _BLOCKS:
        rows = _json_rows(entries.get(item))
        if rows is None:
            return None
        begin = _sum_field(rows, "beginBalance")
        debit = _sum_field(rows, "debit")
        credit = _sum_field(rows, "credit")
        end = _sum_field(rows, "endBalance")
        # 备抵层（累计折旧 / 减值准备）方向相反：贷方增加、借方减少
        inc, dec = (debit, credit) if label == "原值" else (credit, debit)
        diff = round(begin + inc - dec - end, 2)
        layers.append((label, begin, inc, dec, end))
        worst = max(worst, abs(diff))
        ok_all = ok_all and abs(diff) < _TOL
    detail = "；".join(f"{label} 差 {round(b + i - d - e, 2):,.2f}" for label, b, i, d, e in layers)
    return _quiet(CHECK_TRIANGLE, ok_all, worst,
                  f"H1-1 三层滚动核对（期末=期初+增−减）：{detail}"
                  f"{' 全部平衡' if ok_all else ' 存在不平'}")


# ── h1.tb_diff（审定合计 ↔ TB 1601/1602/1603） ──────────────────────────────


def _tb_ending(tb_rows: list[dict] | None, code: str) -> float | None:
    """试算表某科目的期末审定数；试算表不可用 / 没有该科目行 / 没解析到数 ⇒ None。"""
    if not tb_rows:
        return None
    suffix = "-note-" + code
    for row in tb_rows:
        key = str(row.get("key") or "")
        if not key.endswith(suffix) or row.get("is_total") or row.get("is_memo") or not row.get("ending_resolved"):
            continue
        return float(row.get("ending") or 0)
    return None


def difference_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """三区块审定合计分别 − TB 1601/1602/1603；行键或某码 TB 缺 ⇒ None（一条勾稽覆盖三行差异）。"""
    audited: dict[str, float] = {}
    for item, label in _BLOCKS:
        rows = _json_rows(entries.get(item))
        if rows is None:
            return None
        audited[label] = _sum_field(rows, "audited")
    diffs: list[tuple[str, float]] = []
    for code, label in _TB_CODES:
        tb = _tb_ending(tb_rows, code)
        if tb is None:
            return None
        diffs.append((label, round(audited[label] - tb, 2)))
    ok = all(abs(d) < _TOL for _, d in diffs)
    detail = "；".join(f"{label} 差 {d:,.2f}" for label, d in diffs)
    worst = max((abs(d) for _, d in diffs), default=0.0)
    return _quiet(CHECK_TB_DIFF, ok, worst,
                  f"H1-1 审定合计与试算表 1601/1602/1603 核对：{detail}"
                  f"{' 全部一致' if ok else ' 存在差异'}")


# ── h1.aje_rje_check（H1-3 汇总 ↔ 本表 AJE/RJE） ────────────────────────────


def _h3_totals(entries: Mapping[str, Any]) -> tuple[float, float] | None:
    """H1-3 逐行按类别汇总（useH1CrossSheet.adjustmentSync 同口径：净额=借−贷；报表调整→RJE，其余→AJE）。

    类别判定照 ``categoryFromLegacy`` 的收窄版：``category`` 命中「报表调整 / 重分类」或 ``entryType``
    为 RJE ⇒ RJE，其余（含「账项调整 / 其他 / 空」）⇒ AJE。
    """
    rows = _json_rows(entries.get(_ADJ_ITEM))
    if rows is None:
        return None
    aje = rje = 0.0
    for row in rows:
        net = parse_num(row.get("debitAmount")) - parse_num(row.get("creditAmount"))
        cat = str(row.get("category") or "").strip()
        entry_type = str(row.get("entryType") or "").upper()
        if cat == "报表调整" or "报表" in cat or "重分类" in cat or entry_type == "RJE":
            rje += net
        else:
            aje += net
    return aje, rje


def aje_rje_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """本表三区块 Σaje / Σrje − H1-3 汇总；双门槛告警（h3 合计非零且 |差| > 容差才报不通过）。

    前端 ``adjustmentCheck``：``hasAjeWarning = |h3Aje| > 0.01 && |localAje - h3Aje| > 0.01``
    （RJE 同型）；两侧都是 0 时不报（没有可核对的分录）。H1-3 行键缺失 ⇒ None。
    """
    h3 = _h3_totals(entries)
    if h3 is None:
        return None
    h3_aje, h3_rje = h3
    local_aje = local_rje = 0.0
    for item, _label in _BLOCKS:
        rows = _json_rows(entries.get(item))
        if rows is None:
            return None
        local_aje += _sum_field(rows, "aje")
        local_rje += _sum_field(rows, "rje")
    aje_diff = round(local_aje - h3_aje, 2)
    rje_diff = round(local_rje - h3_rje, 2)
    aje_bad = abs(h3_aje) > _TOL and abs(aje_diff) > _TOL
    rje_bad = abs(h3_rje) > _TOL and abs(rje_diff) > _TOL
    worst = max(abs(aje_diff) if aje_bad else 0.0, abs(rje_diff) if rje_bad else 0.0)
    return _quiet(CHECK_AJE_RJE, not (aje_bad or rje_bad), worst,
                  f"H1-1 本表 AJE {local_aje:,.2f} / RJE {local_rje:,.2f} 与 H1-3 汇总 "
                  f"AJE {h3_aje:,.2f} / RJE {h3_rje:,.2f}"
                  f"{' 一致' if not (aje_bad or rje_bad) else f' 不一致（AJE 差 {aje_diff:,.2f}、RJE 差 {rje_diff:,.2f}）'}")


EXTRA_CHECK_IDS = (CHECK_TRIANGLE, CHECK_TB_DIFF, CHECK_AJE_RJE)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """H1 的 Check_Producer（``formula_subjects.SUBJECTS["H1"].check_producer``）。"""
    out = [triangle_check(entries), difference_check(entries, tb_rows), aje_rje_check(entries)]
    return [c for c in out if c is not None]