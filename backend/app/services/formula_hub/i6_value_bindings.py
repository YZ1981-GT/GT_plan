"""I6 研发费用：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 5）。

经 ``formula_subjects.SUBJECTS["I6"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 I6 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/i6.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：I6 循环后端没有登记值来源写入方——底稿保存后后端不落任何 I6 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "I6"

#: 值绑定（共享库现扫 0 条记录、后端没有 I6 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（I6 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "i6-1.apply-aje-from-i63": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.audited-amount-2": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.computed-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.detail-cross-validation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-1.i6-change-rate": '比率由页面现算，后端没有存比率值',
    "i6-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.sync-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-1.tb-difference": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-1.validate-vri601": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-2.detail-monthly-totals": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-2.i6-expense-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-2.monthly-total": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-3.apply-aje-from-i63": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-3.debit-credit-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-4.summarize-i6-targeted": '页面打开时按录入数据现算，后端没有存这个值',
    "i6-5.cutoff-samples": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i6-5.is-cutoff-crossover": '页面打开时按录入数据现算，后端没有存这个值',
    "note.aggregate-i6-detail-for-disclosure": '页面打开时按录入数据现算，后端没有存这个值',
    "note.aggregate-i6-detail-for-disclosure-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.build-i6-disclosure-reconcile-view": '核对与勾稽结果由页面按当前数据现算，后端没有存结果'}

#: I6 登记（登记进 ``formula_subjects.SUBJECTS["I6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
