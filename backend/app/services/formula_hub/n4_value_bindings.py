"""N4 税金及附加：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 7）。

经 ``formula_subjects.SUBJECTS["N4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 N4 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/n4.txt`` 为空）⇒ ``BINDINGS = ()``，数值条目仍登记 REALTIME。
写入方现状：N4 循环后端没有登记值来源写入方——底稿保存后后端不落任何 N4 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

2026-12-18 波次 3（spec m-n-cycle-formula-second-tier-closure）：``n4-1.detail-cross-validation`` 转
后端勾稽（:mod:`n_extra_checks` 直读 responses 两键，不建行清单值绑定）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "N4"

#: 值绑定（共享库现扫 0 条记录、后端没有 N4 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（spec m-n-cycle-formula-second-tier-closure 波次 3：``n_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "n4-1.detail-cross-validation": "n4.detail_cross_validation",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "n4-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "n4-1.n4-vs-n2-accrual": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n4-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "n4-1.to-income-statement": '页面打开时按录入数据带入或汇总，后端没有存这个值',
    "n4-1.writeback-tb": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "n4-1.yoy-change": '比率由页面现算，后端没有存比率值',
    "n4-2.diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "n4-2.period-amount": '按页面当前数据现算，后端没有存这个值',
    "n4-2.yoy-change": '比率由页面现算，后端没有存比率值',
}

#: N4 登记（登记进 ``formula_subjects.SUBJECTS["N4"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)