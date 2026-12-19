"""I1 无形资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 5）。

经 ``formula_subjects.SUBJECTS["I1"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 波次 2.1 起（spec i-cycle-formula-second-tier-closure），
写入方 = ``checklist_i_sources``（``linkage_i`` 统一刷新步 + 保存钩子落库，I1 明细关联另有 ``wp_table_linkage``
路径 A）⇒ 锚点标量键（``I1-1-tb-cost/amort/impair``，remark 数值原文透传）登记绑定；
派生审定合计键（``I1-1-audited-*``）真库 remark 空串不登记（KEYS_FINAL.md），其余条目保留 REALTIME。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "I1"

#: 值绑定（写入方 checklist_i_sources 的锚点标量透传；field="value" 同 H 系标量先例）
BINDINGS: tuple[Binding, ...] = (
    Binding("i1-1.tb-check-1701", "I1-1-tb-cost", AGGREGATE_ROW, "value", labels_source=False),
    Binding("i1-1.tb-check-1702", "I1-1-tb-amort", AGGREGATE_ROW, "value", labels_source=False),
    Binding("i1-1.tb-check-1703", "I1-1-tb-impair", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（波次 3：后端勾稽 ``i_extra_checks`` 承接的核对条目）
CHECK_BINDINGS: dict[str, str] = {
    "i1-1.difference-rows": "i1.tb_diff",
    "i1-1.triangle-reconciliation": "i1.triangle",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "i1-1.asset-end-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-1.change-rate": '比率由页面现算，后端没有存比率值',
    "i1-1.contra-end-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-1.cross-validation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-1.fill-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-1.net-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-10.full-amort-date": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-10.remaining-life-amort": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-10.straight-line-amort": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-11.amort-with-impairment": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-12.impairment-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-12.impairment-amount-2": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-12.recompute-i1-impairment-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-12.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-12.seed-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-13.dcf-present-value": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-13.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-13.terminal-value": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-2.detail-totals": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-2.detail-totals-2": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-2.detail-totals-3": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-2.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-3.adjustment-nets": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-3.is-balanced": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-4.aggregate-categories-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-4.cas-check-defs": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-4.use-i1-policy-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-5.coverage-low": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-5.i1-trace-amount-diff": '差额由页面现算，后端没有存差额',
    "i1-5.linked-period-total": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-5.seed-i1-addition-from-i2-transfer": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-5.summary": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-6.i1-disposal-gain-loss": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-6.i1-disposal-net": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-6.seed-i1-disposal-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-7.is-indefinite-row": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i1-7.publish-indefinite-list": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-7.remaining-years": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-7.seed-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-8.classify-i1-title-expiry": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-8.i1-title-net-book": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-8.seed-i1-title-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-9.amortization-for-alloc": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-9.i1-row-alloc-sum": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-9.i1-row-remainder": '页面打开时按录入数据现算，后端没有存这个值',
    "i1-9.is-i1-row-balanced": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "note-listed.amort-alloc": '页面打开时按录入数据现算，后端没有存这个值',
    "note-listed.cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "note-listed.pull-from-sources": '页面打开时按录入数据现算，后端没有存这个值',
    "note-soe.cross-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "note-soe.pull-from-sources": '页面打开时按录入数据现算，后端没有存这个值'}

#: I1 登记（登记进 ``formula_subjects.SUBJECTS["I1"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
