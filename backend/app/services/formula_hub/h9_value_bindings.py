"""H9 租赁负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H9"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H9 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h9.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：H9 循环后端没有登记值来源写入方——底稿保存后后端不落任何 H9 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H9"

#: 值绑定（共享库现扫 0 条记录、后端没有 H9 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（H9 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h9-1.adjudication-vs-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.amortization-vs-adjudication": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.change-rate": '比率由页面现算，后端没有存比率值',
    "h9-1.contra-liability-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.fill-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.fs-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.h9-vs-h8-linkage": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.liability-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.net-liability": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.publish-adjudicated": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.sync-aje-rje-from-adjustment": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h9-2.apply-h8-termination-to-h92-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.liability-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.liability-end-balance-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.maturity-buckets-sum": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.persist": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.total-row": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.use-h9-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.use-h9-detail-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.use-h9-detail-3": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-2.use-h9-detail-4": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.contra-liability-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.contra-liability-end-balance-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.sync-lessors-from-h92": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.total-row": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.use-h9-finance-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.use-h9-finance-cost-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.use-h9-finance-cost-3": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-3.use-h9-finance-cost-4": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-6.price-diff-rate": '差额由页面现算，后端没有存差额',
    "h9-x.annuity-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.ibr": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.interest": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.present-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.principal": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.use-h9-amortization": '页面打开时按录入数据现算，后端没有存这个值',
    "h9-x.validate-schedule": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-sources": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-sources-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.sum-interest": '页面打开时按录入数据现算，后端没有存这个值',
    "note.sum-reclass": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H9 登记（登记进 ``formula_subjects.SUBJECTS["H9"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
