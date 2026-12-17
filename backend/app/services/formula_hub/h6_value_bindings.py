"""H6 固定资产清理：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H6"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H6 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h6.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：H6 循环后端没有登记值来源写入方——底稿保存后后端不落任何 H6 值，
公式中心只能显示页面实时算的值。库里有了记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H6"

#: 值绑定（共享库现扫 0 条记录、后端没有 H6 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（H6 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h6-1.adjudication-vs-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.apply-formulas": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.disposal-gain-loss": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.fs-compare-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.h10-cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h6-1.h6-change-rate": '比率由页面现算，后端没有存比率值',
    "h6-1.is-transit-balance-zero": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.publish-to-tb": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.seed-fa-net-from-h11": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.sync-end-adj-from-h63": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.sync-from-h62": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h6-1.tb-pull": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.create-from-h1-disposal": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.detail-row-warnings": '提示与状态由页面按当前数据现算，后端没有存结果',
    "h6-2.disposal-gain-loss": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.h62-begin-audited": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.h62-end-adjustment": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.h62-end-audited": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.h62-end-unadjusted": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.is-clearing-over-one-year": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.net-book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-2.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-3.h63-adjustment-sync": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-3.h63-adjustment-sync-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-4.coverage-rate": '比率由页面现算，后端没有存比率值',
    "h6-4.h10-gain-loss-diff": '差额由页面现算，后端没有存差额',
    "h6-4.is-transfer-mismatch": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-4.non-zero-ending-count": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-4.recalc-h6-check-row": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h6-4.recalc-h6-check-row-2": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h6-4.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-4.sync-from-detail-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h6-4.sync-population-from-h62": '页面打开时按录入数据现算，后端没有存这个值',
    "note.cross-warnings": '提示与状态由页面按当前数据现算，后端没有存结果',
    "note.cross-warnings-2": '提示与状态由页面按当前数据现算，后端没有存结果',
    "note.pull-fa-from-h1": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-local-sources": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H6 登记（登记进 ``formula_subjects.SUBJECTS["H6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
