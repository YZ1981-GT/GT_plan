"""I5 其他非流动资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 5）。

经 ``formula_subjects.SUBJECTS["I5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 I5 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/i5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：I5 循环后端没有登记值来源写入方——底稿保存后后端不落任何 I5 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "I5"

#: 值绑定（共享库现扫 0 条记录、后端没有 I5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（I5 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "i5-1.apply-aje-from-i53": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-1.asset-end-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i5-1.build-i5-adjudication-cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i5-1.build-i5-three-layer-lead-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-1.change-rate": '比率由页面现算，后端没有存比率值',
    "i5-1.recalc-i5-adjudication-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-1.seed-i5-adjudication-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-1.tb-difference": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i5-1.triangle-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i5-2.detail-totals": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-2.detail-totals-2": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-3.apply-aje-from-i53": '页面打开时按录入数据现算，后端没有存这个值',
    "i5-3.is-balanced": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i5-4.summarize-i5-targeted": '页面打开时按录入数据现算，后端没有存这个值',
    "note.aggregate-i5-detail-for-disclosure": '页面打开时按录入数据现算，后端没有存这个值',
    "note.aggregate-i5-detail-for-disclosure-2": '页面打开时按录入数据现算，后端没有存这个值'}

#: I5 登记（登记进 ``formula_subjects.SUBJECTS["I5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
