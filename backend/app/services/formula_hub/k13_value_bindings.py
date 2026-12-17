"""K13 营业外支出：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K13"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K13 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k13.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K13 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K13 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K13"

#: 值绑定（共享库现扫 0 条记录、后端没有 K13 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K13 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k13-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k13-1.prior-audited": '按页面当前数据现算，后端没有存这个值',
    "k13-1.yo-y-change": '按页面当前数据现算，后端没有存这个值',
    "k13-1.total-row": '按页面当前数据现算，后端没有存这个值',
    "k13-1.writeback-tb": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k13-1.adjudication-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k13-1.adjustment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k13-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k13-2.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k13-2.proportion": '比率由页面现算，后端没有存比率值',
    "k13-2.prior-audited": '按页面当前数据现算，后端没有存这个值',
    "k13-2.prior-proportion": '按页面当前数据现算，后端没有存这个值',
    "k13-2.yo-y-change": '按页面当前数据现算，后端没有存这个值',
    "k13-2.subtotal-2": '按页面当前数据现算，后端没有存这个值',
    "k13-2.apply-monthly-rows": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k13-3.aje-net6711": '按页面当前数据现算，后端没有存这个值',
    "k13-3.rje-net6711": '按页面当前数据现算，后端没有存这个值',
    "k13-3.balance": '按页面当前数据现算，后端没有存这个值',
    "k13-3.adjustment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k13-3.a13push-misstatement": '按页面当前数据现算，后端没有存这个值',
    "note.apply-auto-fill": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.apply-auto-fill-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
}

#: K13 登记（登记进 ``formula_subjects.SUBJECTS["K13"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
