"""F2 存货：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

经 ``formula_subjects.SUBJECTS["F2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 F2 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/f2.txt`` 为空）⇒ ``BINDINGS = ()``，47 条元数据全部登记 REALTIME。

写入方已经有：``checklist_f2_sources``（经 ``f_cycle_registry``，统一刷新时逐行记 F2-47 跌价测试 / F2-48 长库龄呆滞 /
F2-3~13 各明细表的 ``endingAmount`` 等；空白行与汇总行跳过——宁缺勿造）。库里有了这些记录后，按 F3/F4 的做法登记
逐行绑定（``EACH_ROW``）并把对应 id 从 REALTIME 删掉。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F2"

#: 值绑定（共享库现扫 0 条记录 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（F2 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

_PAGE = "由页面按录入数据现算，后端没有存这个值"
_ROW = "明细逐行由页面现算，公式中心暂不显示逐行值"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_CHECK = "核对结果由页面按当前数据现算，后端没有存核对结论"
_PULL = "由页面从其他底稿的明细现取现算，后端没有存这个汇总值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # ── F2-1 存货审定表 ──
    "f2-1.end-unadjusted": _ROW,
    "f2-1.audited-end": _ROW,
    "f2-1.impairment-audited": _ROW,
    "f2-1.net-value": _ROW,
    "f2-1.net-inventory": _PAGE,
    "f2-1.sum-gross-aje-by-row-key": _PULL,
    "f2-1.summary-for-row-key": _PULL,
    "f2-1.gross-cross-validation": _CHECK,
    "f2-1.trial-balance-diff": _CHECK,
    "f2-1.detail-cross-validation": _CHECK,
    # ── F2-2 明细汇总表 ──
    "f2-2.detail-closing": _PULL,
    "f2-2.detail-opening": _PULL,
    "f2-2.detail-increase": _PULL,
    "f2-2.detail-decrease": _PULL,
    "f2-2.imp-movement": _PULL,
    "f2-2.book-value": _PAGE,
    # ── F2-3 各类别明细表（F2-4/6/8/9 共用同一份条目）──
    "f2-3.closing-amount": _ROW,
    "f2-3.category-total": _TOTAL,
    # ── F2-14 调整分录汇总 ──
    "f2-14.is-debit-credit-balanced": _CHECK,
    "f2-14.aje-by-account": _PULL,
    # ── F2-38 计价方法测试（加权平均）──
    "f2-38.weighted-avg-price": _PAGE,
    "f2-38.standard-cost": _PAGE,
    "f2-38.audit-issue-amount": _PAGE,
    "f2-38.variance": _CHECK,
    "f2-38.variance-total": _TOTAL,
    # ── F2-40 计价方法测试（标准成本差异）──
    "f2-40.standard-cost": _PAGE,
    "f2-40.exceed-diff": _CHECK,
    # ── F2-41 / F2-44 生产成本组 ──
    "f2-41.production-period-end": _PAGE,
    "f2-41.allocation-ratio": _PAGE,
    "f2-44.allocation-ratio": _PAGE,
    "f2-44.pool-verify": _CHECK,
    # ── F2-47 跌价准备测试表 ──
    "f2-47.nrv": _ROW,
    "f2-47.effective-unit-price": _ROW,
    "f2-47.impairment-provision": _ROW,
    "f2-47.audited-amount": _ROW,
    "f2-47.additional-provision": _ROW,
    "f2-47.reversal": _ROW,
    "f2-47.aging-mismatch": _CHECK,
    # ── F2-48 长库龄 / 呆滞 / 超过保质期存货明细表 ──
    "f2-48.enrich-obsolete-item": _ROW,
    "f2-48.aging-mismatch": _CHECK,
    # ── F2-62 原材料单价分析 ──
    "f2-62.unit-price": _PAGE,
    "f2-62.group-deviation-threshold": _CHECK,
    "f2-62.year-change-threshold": _CHECK,
    # ── F2-64 主要产品生产成本及单耗分析 ──
    "f2-64.enrich-cost-flow-row": _PAGE,
    "f2-64.unit-cost": _PAGE,
    "f2-64.material-consumption": _PAGE,
    "f2-64.enrich-cost-structure-row": _PAGE,
}

#: F2 登记（登记进 ``formula_subjects.SUBJECTS["F2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)