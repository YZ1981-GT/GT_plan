"""L2 应付利息：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 7）。

经 ``formula_subjects.SUBJECTS["L2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 L2 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/l2.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：L2 循环后端没有登记值来源写入方——底稿保存后后端不落任何 L2 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "L2"

#: 值绑定（共享库现扫 0 条记录、后端没有 L2 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（spec l-cycle-formula-second-tier-closure 波次 3，照 WAVE3_KEYS_VERIFIED §4）
CHECK_BINDINGS: dict[str, str] = {
    "l2-1.adjudication-vs-detail": "l2.adjudication_vs_detail",
    "l2-3.current-balance-check": "l2.balance_check",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "l2-1.begin-audited": '按页面当前数据现算，后端没有存这个值',
    "l2-1.import-from-detail": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "l2-1.preferred-sub-keys": '按页面当前数据现算，后端没有存这个值',
    "l2-1.recon-rows": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l2-1.submit-adjudication": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "l2-1.total-row": '按页面当前数据现算，后端没有存这个值',
    "l2-1.unadj-change": '比率由页面现算，后端没有存比率值',
    "l2-2.accrued": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "l2-2.adjusted-end": '按页面当前数据现算，后端没有存这个值',
    "l2-2.audited": '按页面当前数据现算，后端没有存这个值',
    "l2-2.end-unadjusted": '按页面当前数据现算，后端没有存这个值',
    "l2-2.recalc-row-formulas": '按页面当前数据现算，后端没有存这个值',
    "l2-2.subtotal-by-source": '按页面当前数据现算，后端没有存这个值',
    "l2-3.aje-net-amount": '按页面当前数据现算，后端没有存这个值',
    "l2-3.submit-adjustment": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "l2-4.checked-debit-total": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l2-4.debit-check-ratio": '比率由页面现算，后端没有存比率值',
    "l2-4.incomplete-rows": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l2-4.period-debit-occurrence": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.disclosure-rows": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.disclosure-rows-2": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.overdue-rows": '页面打开时按录入数据带入或汇总，后端没有存这个值',
}

#: L2 登记（登记进 ``formula_subjects.SUBJECTS["L2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
