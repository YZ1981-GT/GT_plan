"""K6 持有待售：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K6"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K6 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k6.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K6 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K6 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K6"

#: 值绑定（共享库现扫 0 条记录、后端没有 K6 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K6 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k6-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k6-1.asset-period-end": '按页面当前数据现算，后端没有存这个值',
    "k6-1.liability-period-end": '按页面当前数据现算，后端没有存这个值',
    "k6-1.variation-rate": '按页面当前数据现算，后端没有存这个值',
    "k6-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k6-1.asset-reconciliation": '按页面当前数据现算，后端没有存这个值',
    "k6-1.liability-reconciliation": '按页面当前数据现算，后端没有存这个值',
    "k6-1.adjudication-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k6-1.asset-audited-total": '按页面当前数据现算，后端没有存这个值',
    "k6-2.book-value": '按页面当前数据现算，后端没有存这个值',
    "k6-2.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k6-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k6-2.detail-book-value-total": '按页面当前数据现算，后端没有存这个值',
    "k6-4.fair-value-priority": '按页面当前数据现算，后端没有存这个值',
    "k6-4.fair-value-net": '按页面当前数据现算，后端没有存这个值',
    "k6-4.classify-held-for-sale": '按页面当前数据现算，后端没有存这个值',
    "k6-4.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k6-5.fair-value-net": '按页面当前数据现算，后端没有存这个值',
    "k6-5.impairment": '按页面当前数据现算，后端没有存这个值',
    "k6-5.additional-provision": '按页面当前数据现算，后端没有存这个值',
    "k6-5.impairment-total": '按页面当前数据现算，后端没有存这个值',
    "k6-5.impairment-vs-adjudication": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k6-6.impairment": '按页面当前数据现算，后端没有存这个值',
    "k6-6.allocation-ratio": '按页面当前数据现算，后端没有存这个值',
    "k6-6.group-impairment-allocation": '按页面当前数据现算，后端没有存这个值',
    "k6-6.recalc-all": '按页面当前数据现算，后端没有存这个值',
    "k6-6.reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k6-6.group-vs-impairment": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k6-7.recalc-item": '按页面当前数据现算，后端没有存这个值',
    "k6-7.adjusted": '按页面当前数据现算，后端没有存这个值',
    "k6-7.recalc-item-2": '按页面当前数据现算，后端没有存这个值',
    "k6-7.subtotal": '按页面当前数据现算，后端没有存这个值',
}

#: K6 登记（登记进 ``formula_subjects.SUBJECTS["K6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
