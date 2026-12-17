"""K5 预计负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K5"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K5 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K5 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K5 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K5"

#: 值绑定（共享库现扫 0 条记录、后端没有 K5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K5 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k5-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k5-1.liability-end-balance": '按页面当前数据现算，后端没有存这个值',
    "k5-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k5-1.diff-row": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k5-1.reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k5-1.tb-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k5-1.audited-total": '按页面当前数据现算，后端没有存这个值',
    "k5-2.liability-end-balance": '按页面当前数据现算，后端没有存这个值',
    "k5-2.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k5-2.range-midpoint": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k5-2.expected-value": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k5-2.determine-recognition": '按页面当前数据现算，后端没有存这个值',
    "k5-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k5-2.detail-total": '按页面当前数据现算，后端没有存这个值',
    "k5-4.warranty-provision": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k5-4.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k5-4.liability-end-balance": '按页面当前数据现算，后端没有存这个值',
    "k5-4.recalc-history-row": '按页面当前数据现算，后端没有存这个值',
    "k5-4.cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k5-5.present-value": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k5-5.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k5-5.recalc-row-2": '按页面当前数据现算，后端没有存这个值',
    "k5-5.cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k5-6.determine-recognition": '按页面当前数据现算，后端没有存这个值',
    "k5-6.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k5-6.subtotals": '按页面当前数据现算，后端没有存这个值',
    "k5-6.cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
}

#: K5 登记（登记进 ``formula_subjects.SUBJECTS["K5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
