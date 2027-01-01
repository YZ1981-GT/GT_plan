"""N 循环（税费）后端勾稽（2026-12-18，spec m-n-cycle-formula-second-tier-closure 波次 3）。

口径钉死表 ``tmp_mn_formula_review/CHECKS_FINAL.md``（波次 1 逐条读前端源码核实，§1/§2/§5 裁决）。
纯函数，输入是 checklist 快照 ``{条目: {remark, conclusion}}``（推送叠加层，同 :mod:`f_extra_checks`）；
科目分派入口 :func:`n4_subject_checks` 供 ``formula_subjects.SUBJECTS["N4"].check_producer`` 登记。

🔴 N3 出口处置（tasks 3.3 空转记录）：N3 经 :class:`formula_push.bindings.n3.N3Binding`（继承
``NoteDirectBinding``、仅覆写 ``storage_field="conclusion"``）天然继承 ``entry_checks`` 出口——N3 本批
零勾稽不是出口问题，是数据问题（CHECKS_FINAL 预裁决：N3 只有 conclusion 列 end-balance-total 一个
标量，无勾稽数据两侧），故不登记 check_producer、不补薄壳。

不读 ``tb_rows``：N 循环勾稽纪律同 M（note_direct ``entry_checks`` 传 ``None``）。

一条产出（三态：任一侧缺数据不产出，宁缺勿造；CHECKS_FINAL §2 其余候选全部留 REALTIME）：

* :func:`n4_detail_cross_validation_check`：N4-1 审定表 Σaudited − 明细侧合计，``|diff| < 0.01``
  （前端 ``useN4Adjudication.detailCrossValidation``「差异绝对值小于 0.01」严格小于）。
  🔴 右值键裁决（实施时对 CHECKS_FINAL §1 #3 的更正）：前端右值读的是持久化键 ``N4-2-subtotal``
  （useN4Detail 保存写入，N4-2 明细页产物），不是「N4-1-rows 行内交叉」——照页面口径直读该键，
  后端不做行内 Σaudited vs Σ(unadjusted+aje+rje) 的恒真复算。``N4-2-subtotal`` 缺（明细页从未保存）
  ⇒ 不产出，宁缺勿造。
  【测试】安徽 N4-1-rows 有真值但 N4-2-subtotal 全库 0 键 ⇒ 真库零产出属预期（三态）。

``warn=False``：只进运行记录与公式中心，不新增推送告警（同 F/D 系先例）；diff 保留 2 位。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

CHECK_N4_DETAIL_CROSS = "n4.detail_cross_validation"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (CHECK_N4_DETAIL_CROSS,)

#: 交叉验证容差（前端 ``useN4Adjudication`` L268 ``Math.abs(diff) < 0.01`` 严格小于）
_N4_CROSS_TOL = 0.01

#: 审定表行清单（useN4Adjudication ROWS_KEY，保存写入；行含 unadjusted/aje/rje/audited）
_N4_ADJ_ROWS_ITEM = "N4-1-rows"
#: 明细侧合计（useN4Detail 保存写入的持久化键；前端右值直读它，见模块注释裁决）
_N4_DETAIL_SUBTOTAL_ITEM = "N4-2-subtotal"


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _remark(entries: Mapping[str, Any], item: str) -> Any:
    raw = entries.get(item)
    return raw.get("remark") if isinstance(raw, Mapping) else raw


def _json_rows(entries: Mapping[str, Any], item: str) -> list[dict[str, Any]] | None:
    """行清单 JSON 数组；键缺失 / 空白 / 解析失败 / 非数组 / 空数组 ⇒ ``None``（三态：不产出）。"""
    text = _remark(entries, item)
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    rows = [r for r in data if isinstance(r, dict)]
    return rows if rows else None


def _scalar(entries: Mapping[str, Any], item: str) -> float | None:
    """标量条目 remark（前端 ``parseNum(remark ?? conclusion)``）；条目缺 / 空白 / 非数值 ⇒ None。"""
    raw = entries.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return float(text.strip())
    except ValueError:
        return None


def _n4_audited_total(rows: list[dict[str, Any]]) -> float:
    """审定合计 = Σ(calcAuditedAmount(unadjusted, aje, rje))（前端 totalRow.audited 同式；
    parseNum 语义：缺列 / 非数值按 0）。"""
    total = 0.0
    for row in rows:
        for field in ("unadjusted", "aje", "rje"):
            value = row.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total += float(value)
    return total


def _n4_detail_total(entries: Mapping[str, Any]) -> float | None:
    """明细行是权威来源；旧 subtotal 仅供历史数据兼容。"""
    rows = _json_rows(entries, "N4-2-detail-rows")
    if rows is not None:
        total = 0.0
        for row in rows:
            try:
                basis = 0.0 if isinstance(row.get("taxBasis"), bool) else float(row.get("taxBasis") or 0)
                rate = 0.0 if isinstance(row.get("taxRate"), bool) else float(row.get("taxRate") or 0)
            except (TypeError, ValueError):
                continue
            total += basis * rate
        return total
    return _scalar(entries, _N4_DETAIL_SUBTOTAL_ITEM)


def n4_detail_cross_validation_check(entries: Mapping[str, Any],
                                     tb_rows: list[dict] | None = None) -> dict[str, Any] | None:
    """N4-1 审定表 Σaudited − N4-2 明细现算合计；任一侧缺失则不产出。"""
    rows = _json_rows(entries, _N4_ADJ_ROWS_ITEM)
    detail = _n4_detail_total(entries)
    if rows is None or detail is None:
        return None
    adj_total = _n4_audited_total(rows)
    diff = adj_total - detail
    ok = abs(diff) < _N4_CROSS_TOL
    return _quiet(CHECK_N4_DETAIL_CROSS, ok, diff,
                  f"N4-1 审定合计 {adj_total:,.2f} 与 N4-2 明细合计 {detail:,.2f}"
                  f"{' 一致' if ok else f' 差 {diff:,.2f}，须查明'}")


# ── 科目分派 ───────────────────────────────────────────────────────────────────

def n4_subject_checks(entries: Mapping[str, Any],
                      tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """N4 的 Check_Producer（``formula_subjects.SUBJECTS["N4"].check_producer``）。

    其余 N 科目不产出：N1/N2/N5 无落库数据两侧（CHECKS_FINAL §2 #5~#8）、N3 数据问题不建（模块注释）。
    """
    out = [n4_detail_cross_validation_check(entries, tb_rows)]
    return [c for c in out if c is not None]