"""K3 其他应付款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K3"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K3 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k3.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K3 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K3 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K3"

#: 值绑定（共享库现扫 0 条记录、后端没有 K3 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K3 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k3-1.build-row": '按页面当前数据现算，后端没有存这个值',
    "k3-1.liability-end-balance": '按页面当前数据现算，后端没有存这个值',
    "k3-1.nature-subtotal": '按页面当前数据现算，后端没有存这个值',
    "k3-1.aging-subtotal": '按页面当前数据现算，后端没有存这个值',
    "k3-1.build-row-2": '按页面当前数据现算，后端没有存这个值',
    "k3-1.triangle-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k3-1.seed-from-tb-if-empty": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k3-1.adjudication-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k3-2.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k3-2.recalc-row-2": '按页面当前数据现算，后端没有存这个值',
    "k3-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k3-2.aging-over3-y-count": '按页面当前数据现算，后端没有存这个值',
    "k3-2.large-amount-items": '按页面当前数据现算，后端没有存这个值',
    "k3-4.recalc-proportions": '按页面当前数据现算，后端没有存这个值',
    "k3-4.large-total": '按页面当前数据现算，后端没有存这个值',
    "k3-4.large-total-proportion": '按页面当前数据现算，后端没有存这个值',
    "k3-4.init-from-detail": '按页面当前数据现算，后端没有存这个值',
    "k3-4.large-amount-vs-detail": '按页面当前数据现算，后端没有存这个值',
    "k3-5.init-long-outstanding-from-detail": '按页面当前数据现算，后端没有存这个值',
    "k3-5.k3-disposal-conclusions": '按页面当前数据现算，后端没有存这个值',
    "k3-5.non-compliance-summary": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k3-5.long-outstanding-vs-detail": '按页面当前数据现算，后端没有存这个值',
    "k3-6.normalize-related-party": '按页面当前数据现算，后端没有存这个值',
    "k3-6.init-related-party-from-detail": '按页面当前数据现算，后端没有存这个值',
    "k3-6.related-party-rows": '按页面当前数据现算，后端没有存这个值',
    "k3-6.non-compliance-summary": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k3-7.check-items": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k3-7.reverse-cutoff-rows": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k3-7.non-compliance-summary": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
}

#: K3 登记（登记进 ``formula_subjects.SUBJECTS["K3"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
