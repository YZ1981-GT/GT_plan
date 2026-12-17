"""N5 所得税费用：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 7）。

经 ``formula_subjects.SUBJECTS["N5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 N5 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/n5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：N5 循环后端没有登记值来源写入方——底稿保存后后端不落任何 N5 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "N5"

#: 值绑定（共享库现扫 0 条记录、后端没有 N5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（N5 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "n5-1.effective-tax-rate": '比率由页面现算，后端没有存比率值',
    "n5-1.income-tax-expense": '按页面当前数据现算，后端没有存这个值',
    "n5-1.publish-income-tax-updated": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "n5-1.sync-current-tax-to-adjudication": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-1.sync-deferred-expense-to-adjudication": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.accounting-profit": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.add-back-total": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.current-tax": '按页面当前数据现算，后端没有存这个值',
    "n5-4.current-tax-2": '按页面当前数据现算，后端没有存这个值',
    "n5-4.is-loss": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n5-4.super-deduction": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.sync-current-tax-to-adjudication": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.tax-relief": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-4.taxable-income": '按页面当前数据现算，后端没有存这个值',
    "n5-5.category-subtotals": '按页面当前数据现算，后端没有存这个值',
    "n5-5.net-adjustment": '按页面当前数据现算，后端没有存这个值',
    "n5-5.subtotal": '按页面当前数据现算，后端没有存这个值',
    "n5-5.subtotal-2": '按页面当前数据现算，后端没有存这个值',
    "n5-5.sync-totals-to-current-tax-calc": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-5.use-n5-tax-adjustment": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-6.total": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-8.asset-change": '按页面当前数据现算，后端没有存这个值',
    "n5-8.deferred-tax-expense": '按页面当前数据现算，后端没有存这个值',
    "n5-8.is-reconciled": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n5-8.liability-change": '按页面当前数据现算，后端没有存这个值',
    "n5-8.n1-asset-change": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-8.n1-diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n5-8.n3-diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n5-8.n3-liability-change": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-8.sync-deferred-expense-to-adjudication": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-x.rd-super-deduction": '按页面当前数据现算，后端没有存这个值',
    "n5-x.rd-super-deduction-2": '按页面当前数据现算，后端没有存这个值',
    "n5-x.set-from-i6-i2": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-x.sync-deduction-to-tax-adjustment": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n5-x.total-deduction": '按页面当前数据现算，后端没有存这个值',
    "n5-x.total-expense": '按页面当前数据现算，后端没有存这个值',
}

#: N5 登记（登记进 ``formula_subjects.SUBJECTS["N5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
