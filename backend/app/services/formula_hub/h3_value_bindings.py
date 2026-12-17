"""H3 投资性房地产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H3"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H3 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h3.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：H3 循环后端没有登记值来源写入方——底稿保存后后端不落任何 H3 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H3"

#: 值绑定（共享库现扫 0 条记录、后端没有 H3 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（H3 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h3-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.change-analysis": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.cost-triangle-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-1.cross-validation-diff": '差额由页面现算，后端没有存差额',
    "h3-1.fair-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.fill-from-h32-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.h31-dep-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-1.h38-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-1.is-balanced": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.load-tb-data": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-10.dcf-sync-checks": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-10.k11-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-10.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-10.required-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-11.dcf-present-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-14.d43-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-14.pl-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-14.use-h3-rental-income": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-2.fair-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-2.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-2.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-2.use-h3-detail-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-3.adjustment-sync": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-3.is-balanced": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-6.conversion-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-6.transfer-summary": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-7.straight-line-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h3-8.h38-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h3-note.fv-hierarchy-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "note.disclosure-auto-fill": '页面打开时按录入数据现算，后端没有存这个值',
    "note.disclosure-auto-fill-2": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H3 登记（登记进 ``formula_subjects.SUBJECTS["H3"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
