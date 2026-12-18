"""H4 工程物资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H4 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h4.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：H4 循环后端没有登记值来源写入方——底稿保存后后端不落任何 H4 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H4"

#: 值绑定（共享库现扫 0 条记录、后端没有 H4 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（H4 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h4-1.adjudication-vs-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-1.asset-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-1.disclosure-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-1.h4-change-rate": '比率由页面现算，后端没有存比率值',
    "h4-1.net-identity-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-1.report-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-2.asset-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-2.audited-end": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-2.category-subtotals": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-2.increase-decrease-subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-2.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-2.net-value-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-2.unit-price": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-3.adjustment-net": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-4.coverage-rate": '比率由页面现算，后端没有存比率值',
    "h4-4.increase-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-4.invoice-diff": '差额由页面现算，后端没有存差额',
    "h4-4.population-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-5.coverage-rate": '比率由页面现算，后端没有存比率值',
    "h4-5.decrease-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-5.disposal-net-pl": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-5.population-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-7.bring-in-from-h41": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-7.impairment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-7.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-7.required-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-7.top-up-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-8.cost-of-equity": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-8.fair-value-net": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-8.implicit-impairment": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-8.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-8.recoverable-sync-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-note.category-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-note.disclosure-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h4-note.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h4-note.soe-pull": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H4 登记（登记进 ``formula_subjects.SUBJECTS["H4"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
