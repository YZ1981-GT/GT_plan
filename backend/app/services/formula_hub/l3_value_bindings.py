"""L3 长期借款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 7）。

经 ``formula_subjects.SUBJECTS["L3"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 L3 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/l3.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：L3 循环后端没有登记值来源写入方——底稿保存后后端不落任何 L3 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "L3"

#: 值绑定（共享库现扫 0 条记录、后端没有 L3 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（spec l-cycle-formula-second-tier-closure 波次 3；L3 分录勾稽 A2 裁决不建）
CHECK_BINDINGS: dict[str, str] = {
    "l3-1.adjudication-vs-detail": "l3.adjudication_vs_detail",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "l3-1.begin-audited": '按页面当前数据现算，后端没有存这个值',
    "l3-1.loan-type-to-row-key": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "l3-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "l3-1.unadj-change": '比率由页面现算，后端没有存比率值',
    "l3-1.use-l3-adjudication": '按页面当前数据现算，后端没有存这个值',
    "l3-1.use-l3-adjudication-2": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "l3-2.liability-end-balance": '按页面当前数据现算，后端没有存这个值',
    "l3-3.build-reclass-entry": '按页面当前数据现算，后端没有存这个值',
    "l3-3.current-portion": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-3.current-portion-total": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "l3-3.use-l3-adjustment": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-4.credit-diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-4.credit-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-5.interest": '按页面当前数据现算，后端没有存这个值',
    "l3-5.interest-days": '按页面当前数据现算，后端没有存这个值',
    "l3-5.interest-diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-5.publish-interest-calculated": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "l3-8.pledge-ratio": '比率由页面现算，后端没有存比率值',
    "l3-9.checked-debit-total": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-9.debit-check-ratio": '比率由页面现算，后端没有存比率值',
    "l3-9.incomplete-rows": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "l3-9.period-debit-occurrence": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.classification-rows": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.classification-rows-2": '按页面当前数据现算，后端没有存这个值',
    "note.classification-rows-3": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "note.current-portion-rows": '页面打开时按录入数据带入或汇总，后端没有存这个值',
}

#: L3 登记（登记进 ``formula_subjects.SUBJECTS["L3"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
