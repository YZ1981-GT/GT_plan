"""H10 资产处置收益：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H10"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H10 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h10.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：H10 循环后端没有登记值来源写入方——底稿保存后后端不落任何 H10 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H10"

#: 值绑定（共享库现扫 0 条记录、后端没有 H10 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（H10 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h10-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.change-rate": '比率由页面现算，后端没有存比率值',
    "h10-1.detail-cross-validation": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.fill-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.h10-vs-h6": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.income-statement-net": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.load-trial-balance-from-api": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.publish-to-tb": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.source-wp-mismatches": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h10-1.variance": '差额由页面现算，后端没有存差额',
    "h10-2.disposal-gain-loss": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-2.gain-loss-rate": '比率由页面现算，后端没有存比率值',
    "h10-2.net-book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-2.stats-summary": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-3.apply-adjustment-writeback": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-3.is-debit-credit-balanced": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-4.compliance-rate": '比率由页面现算，后端没有存比率值',
    "h10-4.is-non-compliant": '页面打开时按录入数据现算，后端没有存这个值',
    "h10-4.sample-ratio": '比率由页面现算，后端没有存比率值',
    "note.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-adjudication": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-adjudication-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.reconcile-diff": '差额由页面现算，后端没有存差额',
    "note.reconcile-diff-2": '差额由页面现算，后端没有存差额',
    "note.soe-non-recurring-diff": '差额由页面现算，后端没有存差额',
    "note.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "note.subtotal-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.trial-net": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H10 登记（登记进 ``formula_subjects.SUBJECTS["H10"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
