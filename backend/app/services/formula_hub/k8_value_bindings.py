"""K8 销售费用：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K8"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K8 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k8.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K8 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K8 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K8"

#: 值绑定（共享库现扫 0 条记录、后端没有 K8 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K8 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k8-1.income-statement-occurrence": '按页面当前数据现算，后端没有存这个值',
    "k8-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k8-1.yo-y-change-amount": '按页面当前数据现算，后端没有存这个值',
    "k8-1.change-rate": '比率由页面现算，后端没有存比率值',
    "k8-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k8-1.pull-from-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-1.detail-cross-validation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-1.writeback": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-1.apply-auto-fill": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k8-2.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k8-2.yo-y-change": '按页面当前数据现算，后端没有存这个值',
    "k8-2.ratio-to-revenue": '比率由页面现算，后端没有存比率值',
    "k8-2.rows-with-ratio": '按页面当前数据现算，后端没有存这个值',
    "k8-2.rows-with-ratio-2": '按页面当前数据现算，后端没有存这个值',
    "k8-2.rows-with-ratio-3": '按页面当前数据现算，后端没有存这个值',
    "k8-2.subtotal-2": '按页面当前数据现算，后端没有存这个值',
    "k8-2.apply-monthly-rows": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-2.persist": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "k8-3.category-to-bucket": '按页面当前数据现算，后端没有存这个值',
    "k8-3.total-debits": '按页面当前数据现算，后端没有存这个值',
    "k8-3.total-credits": '按页面当前数据现算，后端没有存这个值',
    "k8-3.is-balanced": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-3.handle-save-writeback": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-3.handle-save-writeback-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-4.change-amount": '按页面当前数据现算，后端没有存这个值',
    "k8-4.yo-y-change": '按页面当前数据现算，后端没有存这个值',
    "k8-4.ratio-to-revenue": '比率由页面现算，后端没有存比率值',
    "k8-4.ratio-to-revenue-2": '比率由页面现算，后端没有存比率值',
    "k8-4.ratio-deviation": '比率由页面现算，后端没有存比率值',
    "k8-4.structure-ratio": '比率由页面现算，后端没有存比率值',
    "k8-4.is-abnormal-fluctuation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-4.populate-from-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-4.use-k8-cross-sheet": '按页面当前数据现算，后端没有存这个值',
    "k8-5.months-inclusive": '按页面当前数据现算，后端没有存这个值',
    "k8-5.accrual-months-in-period": '按页面当前数据现算，后端没有存这个值',
    "k8-5.accrued-pl": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k8-5.computed-rows": '按页面当前数据现算，后端没有存这个值',
    "k8-5.diff-warnings": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-5.diff-adjustment-drafts": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-5.totals": '按页面当前数据现算，后端没有存这个值',
    "k8-6.is-cross-period": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-6.default-conclusion": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-6.post-cutoff-samples": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-6.auto-sample": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-6.cutoff-summary": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-7.is-cross-period": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-7.default-conclusion": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-7.auto-sample": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k8-8.criteria": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k8-8.abnormal-rows": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "note.apply-auto-fill": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.disclosure-current-total": '按页面当前数据现算，后端没有存这个值',
    "note.disclosure-reconcile": '按页面当前数据现算，后端没有存这个值',
    "note.format-rate": '按页面当前数据现算，后端没有存这个值',
    "note.apply-auto-fill-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.disclosure-current-total-2": '按页面当前数据现算，后端没有存这个值',
    "note.disclosure-reconcile-2": '按页面当前数据现算，后端没有存这个值',
}

#: K8 登记（登记进 ``formula_subjects.SUBJECTS["K8"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
