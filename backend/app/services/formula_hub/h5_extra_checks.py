"""H5 油气资产的后端勾稽（spec h-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}``；:func:`subject_checks` 是
``formula_subjects.SUBJECTS["H5"].check_producer`` 的产出入口（经 ``tier_a.entry_checks`` 调用）。

口径摘自 ``tmp_h_formula_review/CHECKS_FINAL.md``（唯一口径来源）；前端权威
``useH5CrossSheet``（两条都是标量对标量，容差 ``0.01`` 严格 ``<``）：

* :func:`detail_cross_check`：H5-1 原值审定合计 ↔ H5-2 明细期末合计（元数据 ``h5-1.adjudication-vs-detail``
  与镜像 ``h5-2.adjudication-vs-detail`` 共用一条计算）——左键 ``H5-1-cost-total``（真库已见）、
  右键 ``H5-2-cost-total``。🔴 右键写入方未确证（生产代码只见消费端，真库无此键）⇒ 本条上线初期
  不产出属预期；CHECKS_FINAL 给的第二选项（改读 ``H5-2-rows`` 现算 Σ originalCostEnd）经核实**不可行**：
  ``H5-2-rows`` 走 ``hManagedSheets`` 同步链、行内 ``originalCostEnd`` 是前端公式列，落库形态未确证，
  照 D 系先例宁缺勿造（等写入方确证后再接）。
* :func:`depletion_check`：H5-1 累计折耗本期贷方 ↔ H5-12 折耗计提合计（元数据 ``h5-12.depletion-reconcile``）
  ——左键 ``H5-1-depletion-credit``（真库已见）、右键 ``H5-12-depletion-total``（同样未确证写入方）。

三态：任一侧键缺失 / 非有限数 ⇒ 不产出。``warn=False`` 留痕级。

不建（CHECKS_FINAL 已裁决）：addition / disposal（右键无写入方证据、元数据 id 不在 check 清单）、
减值应计提（前端无此勾稽）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_DETAIL_CROSS = "h5.detail_cross"
CHECK_DEPLETION = "h5.depletion"
#: 两条勾稽容差（前端 ``Math.abs(diff) < 0.01`` 字面量）
_TOL = 0.01


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _scalar_text(entries: Mapping[str, Any], item: str) -> float | None:
    """标量条目原文（推送叠加层的值就是 remark 字符串）；键缺失 / 空 ⇒ ``None``（三态：不产出）。

    与前端「键缺失当 0」不同：后端宁缺勿造，键缺失才三态；键在但内容脏 ⇒ parse_num 回 0（与前端同型）。
    """
    raw = entries.get(item)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return float(parse_num(raw))


# ── h5.detail_cross（H5-1 审定合计 ↔ H5-2 明细期末合计） ─────────────────────


def detail_cross_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """adjTotal − detailSubtotal；任一键缺失 ⇒ None（H5-2 侧键当前恒缺 ⇒ 初期不产出属预期）。"""
    adj = _scalar_text(entries, "H5-1-cost-total")
    detail = _scalar_text(entries, "H5-2-cost-total")
    if adj is None or detail is None:
        return None
    diff = round(adj - detail, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_DETAIL_CROSS, ok, diff,
                  f"H5-1 原值审定合计 {adj:,.2f} 与 H5-2 明细期末合计 {detail:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


# ── h5.depletion（累计折耗本期贷方 ↔ 折耗计提合计） ──────────────────────────


def depletion_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """credit − calc；任一键缺失 ⇒ None。差异>0=审定表贷方大于折耗测算；<0=折耗少计提。"""
    credit = _scalar_text(entries, "H5-1-depletion-credit")
    calc = _scalar_text(entries, "H5-12-depletion-total")
    if credit is None or calc is None:
        return None
    diff = round(credit - calc, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_DEPLETION, ok, diff,
                  f"H5-1 累计折耗本期贷方 {credit:,.2f} 与 H5-12 折耗计提合计 {calc:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}'}")


EXTRA_CHECK_IDS = (CHECK_DETAIL_CROSS, CHECK_DEPLETION)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """H5 的 Check_Producer（``formula_subjects.SUBJECTS["H5"].check_producer``）。"""
    out = [detail_cross_check(entries), depletion_check(entries)]
    return [c for c in out if c is not None]