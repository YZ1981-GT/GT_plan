"""K11 资产减值损失：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K11"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K11 的 wp 域值来源：**0 条**
（键清单 ``tests/fixtures/value_source_keys/k11.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：K11 循环后端没有登记值来源写入方——底稿保存后后端不落任何 K11 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K11"

#: 值绑定（共享库现扫 0 条记录、后端没有 K11 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（K11 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k11-1.income-statement-occurrence": '按页面当前数据现算，后端没有存这个值',
    "k11-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k11-1.prior-audited": '按页面当前数据现算，后端没有存这个值',
    "k11-1.yoy-change": '按页面当前数据现算，后端没有存这个值',
    "k11-1.change-rate": '比率由页面现算，后端没有存比率值',
    "k11-1.total-row": '按页面当前数据现算，后端没有存这个值',
    "k11-1.apply-auto-fill": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k11-1.writeback": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k11-1.detail-cross-validation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k11-1.adjustment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k11-2.current-provision": '按页面当前数据现算，后端没有存这个值',
    "k11-2.allowance-ending": '按页面当前数据现算，后端没有存这个值',
    "k11-2.source-variance": '按页面当前数据现算，后端没有存这个值',
    "k11-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k11-2.is-goodwill-category": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k11-2.pull-h1-supplement-as-source": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k11-3.category-to-bucket": '按页面当前数据现算，后端没有存这个值',
    "k11-3.is-balanced": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k11-3.adjustment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k11-3.adjustment": '按页面当前数据现算，后端没有存这个值',
    "note.apply-auto-fill": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.k11-listed-impairment-movement": '按页面当前数据现算，后端没有存这个值',
    "note.apply-auto-fill-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.k11-soe-impairment-movement": '按页面当前数据现算，后端没有存这个值',
}

#: K11 登记（登记进 ``formula_subjects.SUBJECTS["K11"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
