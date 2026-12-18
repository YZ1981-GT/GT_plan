"""H2 在建工程的后端勾稽（spec h-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}`` 与试算表行 ``tb_rows``；:func:`subject_checks` 是
``formula_subjects.SUBJECTS["H2"].check_producer`` 的产出入口（经 ``tier_a.entry_checks`` 调用）。

口径摘自 ``tmp_h_formula_review/CHECKS_FINAL.md``（唯一口径来源）：

* :func:`detail_cross_check`：H2-2 明细期末合计 ↔ H2-1 审定合计（元数据 ``h2-2.cross-validation-h1``，
  id 里的 h1 是命名遗留=H2-1）——前端权威 ``useH2Detail.crossValidationH1``（容差 ``0.01`` 严格 ``<``）；
* :func:`tb_diff_check`：在建工程审定 ↔ TB 1604（元数据 ``h2-1.tb-compare-rows``）——前端权威
  ``useH2Adjudication.tbCompareRows`` / ``diffRow``（``0.01`` 字面量）。前端「TB 审定 0 回退未审」是
  编制期兜底，后端按审定数一条口径（CHECKS_FINAL 已裁决）。

三态：行键缺失 / JSON 解析失败 / TB 没取到 ⇒ 该条**不产出**（宁缺勿造）。``warn=False`` 留痕级。

不建（CHECKS_FINAL 已裁决）：``h2-10.exceeds-interest-ceiling``（要重演整条月度加权计算链）、
``h2-1.detail-diff``（与 detail_cross 同数据同型反向，二选一即够）、工程物资 1605（无独立科目规格）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_DETAIL_CROSS = "h2.detail_cross"
CHECK_TB_DIFF = "h2.tb_diff"
#: 两条勾稽容差（前端 ``Math.abs(diff) < 0.01`` 字面量）
_TOL = 0.01

_DETAIL_ITEM = "H2-2-rows"
_ADJUDICATION_ITEM = "H2-1-rows"
#: 科目码来源：``formula_push/bindings/balance_adj._SPECS["H2"].account_codes``（推送同源）＝ ('1604',)
_TB_CODE = "1604"


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]] | None:
    """行清单解析；键缺失 / 非数组 / 解析失败 / 空数组 ⇒ ``None``（三态：不产出）。"""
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


# ── h2.detail_cross（H2-2 明细期末 ↔ H2-1 审定合计） ─────────────────────────


def detail_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """Σ H2-2 审定期末 − Σ H2-1 行审定期末；任一行键缺失 / 没行 ⇒ None。

    H2-1 侧照前端 ``crossValidationH1``：逐行 ``endAudited``，为 0 时回退 ``endUnadjusted + endAdjustment``
    （``_getNum(r.endAudited) || (…+…)`` 的 JS 语义）。H2-2 侧取 ``endAudited``（回退 ``cipEnd``，
    同前端 h22Totals 的 ``Number(row.endAudited) || Number(row.cipEnd)``）。
    """
    detail = _json_rows(entries.get(_DETAIL_ITEM))
    adj_rows = _json_rows(entries.get(_ADJUDICATION_ITEM))
    if detail is None or adj_rows is None:
        return None
    detail_total = sum(parse_num(r.get("endAudited")) or parse_num(r.get("cipEnd")) for r in detail)
    adj_total = sum(parse_num(r.get("endAudited")) or (parse_num(r.get("endUnadjusted"))
                                                       + parse_num(r.get("endAdjustment")))
                    for r in adj_rows)
    diff = round(detail_total - adj_total, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_DETAIL_CROSS, ok, diff,
                  f"H2-2 明细审定期末合计 {detail_total:,.2f} 与 H2-1 审定合计 {adj_total:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── h2.tb_diff（在建工程审定 ↔ TB 1604） ─────────────────────────────────────


def tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """H2-1 审定合计期末审定 − 试算表 1604；行键缺失 / TB 没取到 / 该码没解析到数 ⇒ None。"""
    rows = _json_rows(entries.get(_ADJUDICATION_ITEM))
    if rows is None:
        return None
    mine = round(sum(parse_num(r.get("endAudited")) or (parse_num(r.get("endUnadjusted"))
                                                        + parse_num(r.get("endAdjustment")))
                     for r in rows), 2)
    if not tb_rows:
        return None
    tb = None
    suffix = "-note-" + _TB_CODE
    for row in tb_rows:
        key = str(row.get("key") or "")
        if not key.endswith(suffix) or row.get("is_total") or row.get("is_memo") or not row.get("ending_resolved"):
            continue
        tb = float(row.get("ending") or 0)
        break
    if tb is None:
        return None
    diff = round(mine - tb, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_TB_DIFF, ok, diff,
                  f"H2-1 在建工程审定合计 {mine:,.2f} 与试算表 1604 {tb:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


EXTRA_CHECK_IDS = (CHECK_DETAIL_CROSS, CHECK_TB_DIFF)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """H2 的 Check_Producer（``formula_subjects.SUBJECTS["H2"].check_producer``）。"""
    out = [detail_cross_check(entries), tb_diff_check(entries, tb_rows)]
    return [c for c in out if c is not None]