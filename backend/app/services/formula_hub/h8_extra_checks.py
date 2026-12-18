"""H8 使用权资产的后端勾稽（spec h-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}``；:func:`subject_checks` 是
``formula_subjects.SUBJECTS["H8"].check_producer`` 的产出入口（经 ``tier_a.entry_checks`` 调用）。

口径摘自 ``tmp_h_formula_review/CHECKS_FINAL.md``（唯一口径来源）；前端权威 ``useH8CrossSheet``
（容差 ``0.01`` 严格 ``<``，``_checkMatch``）：

* :func:`detail_cross_check`：H8-1 原值审定合计 ↔ H8-2 明细入账值合计（元数据
  ``h8-1.adjudication-vs-detail``）——左键 ``H8-1-cost-audited-total``（真库已见）；右侧照前端
  ``detailTotal`` 回退链：汇总键 ``H8-2-initial-total`` / ``H8-2-detail-total``（**为 0 也走回退**）
  → 行键 ``H8-2-rows`` 逐行 ``initialAmount ?? costEndAud ?? rouAmount``；
* :func:`dep_reconcile_check`：H8-8 折旧合计 ↔ H8-1 累计折旧本期计提（元数据
  ``h8-8.h81-dep-reconcile``）——左键 ``H8-8-depreciation-total`` 回退 ``H8-8-dep-total``；
  右键 🔴 ``H8-1-dep-current-provision``（**不是** ``H8-1-dep-provision``：孪生核对
  ``depreciationVsAdjudication`` 读前者；后者键真库不存在，``h81DepReconcile`` 前端版恒取 0——
  照孪生口径做，CHECKS_FINAL 已裁决）。前端 ``h81DepReconcile`` 非零分支是 ``<=``，本批按孪生
  ``<`` 口径（CHECKS_FINAL 裁决，差异已在口径文档注明）。

三态：右侧两汇总键与行键全缺 / 左键缺失 ⇒ 不产出。``warn=False`` 留痕级。

不建（CHECKS_FINAL 已裁决）：``h8-x.h8-vs-h9-linkage``（跨底稿 + ±1 元容差 + 体系 A VR-H8-01 已同型）、
``h8-2.cross-validation``（四合计双向，第二批候选）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_DETAIL_CROSS = "h8.detail_cross"
CHECK_DEP_RECONCILE = "h8.dep_reconcile"
#: 两条勾稽容差（前端 ``_checkMatch``：``Math.abs(diff) < 0.01`` 字面量）
_TOL = 0.01


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _scalar(entries: Mapping[str, Any], item: str) -> float | None:
    """标量键；键缺失 / 空 ⇒ ``None``（三态）。键在但内容脏 ⇒ parse_num 回 0（与前端同型）。"""
    raw = entries.get(item)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return float(parse_num(raw))


def _json_rows(remark: Any) -> list[dict[str, Any]]:
    """行清单解析；缺失 / 解析失败 / 非数组 ⇒ ``[]``（回退链继续，全空才三态）。"""
    if not remark or not isinstance(remark, str):
        return []
    try:
        data = json.loads(remark)
    except ValueError:
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


# ── h8.detail_cross（H8-1 原值审定合计 ↔ H8-2 明细入账值合计） ────────────────


def _h82_detail_total(entries: Mapping[str, Any]) -> float | None:
    """H8-2 入账值合计（前端 ``detailTotal`` 同链）；汇总键与行键全缺 ⇒ None。

    汇总键「为 0 也走回退」才等价前端（``_getResponseNumAny`` 把 0 当没值）；行侧逐行
    ``initialAmount ?? costEndAud ?? rouAmount``（``??`` = nullish：只有 None/缺键才回退，0 不回退）。
    """
    for key in ("H8-2-initial-total", "H8-2-detail-total"):
        value = _scalar(entries, key)
        if value:  # 0 / None 都走回退（前端 _getResponseNumAny 语义）
            return value
    rows = _json_rows(entries.get("H8-2-rows"))
    if not rows:
        return None
    total = 0.0
    for row in rows:
        value = row.get("initialAmount")
        if value is None:
            value = row.get("costEndAud")
        if value is None:
            value = row.get("rouAmount")
        total += parse_num(value)
    return total


def detail_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """adjTotal − detTotal；左键缺失或右侧全缺 ⇒ None。"""
    adj = _scalar(entries, "H8-1-cost-audited-total")
    detail = _h82_detail_total(entries)
    if adj is None or detail is None:
        return None
    diff = round(adj - detail, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_DETAIL_CROSS, ok, diff,
                  f"H8-1 原值审定合计 {adj:,.2f} 与 H8-2 明细入账值合计 {detail:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── h8.dep_reconcile（H8-8 折旧合计 ↔ H8-1 累计折旧本期计提） ────────────────


def _dep_total(entries: Mapping[str, Any]) -> float | None:
    """折旧合计（前端 ``depreciationTotal``）：主键非 0 优先，否则旧兼容键（键存在即可，0 也算）；
    两键全缺 ⇒ None。"""
    primary = _scalar(entries, "H8-8-depreciation-total")
    alias = _scalar(entries, "H8-8-dep-total")
    if primary:
        return primary
    return alias if alias is not None else primary


def dep_reconcile_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """depTotal − provision；任一侧键缺失 ⇒ None。

    🔴 右键读 ``H8-1-dep-current-provision``（孪生口径），不读 ``H8-1-dep-provision``（真库不存在，
    读了恒 0=假绿）。
    """
    dep = _dep_total(entries)
    provision = _scalar(entries, "H8-1-dep-current-provision")
    if dep is None or provision is None:
        return None
    diff = round(dep - provision, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_DEP_RECONCILE, ok, diff,
                  f"H8-8 本期折旧合计 {dep:,.2f} 与 H8-1 累计折旧本期计提 {provision:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


EXTRA_CHECK_IDS = (CHECK_DETAIL_CROSS, CHECK_DEP_RECONCILE)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """H8 的 Check_Producer（``formula_subjects.SUBJECTS["H8"].check_producer``）。"""
    out = [detail_cross_check(entries), dep_reconcile_check(entries)]
    return [c for c in out if c is not None]