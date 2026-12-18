"""H8 使用权资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H8"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H8 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h8.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状（2026-12-17 更新）：值来源写入方已建（波次 2 `checklist_h_sources` 路径 B，
经 `linkage_hcycle` 挂统一刷新与保存钩子）；共享库现扫 H8 仍 0 键（前端未录入审定表）
⇒ 值绑定继续宁缺勿造留空，等前端录入后按写入方口径登记并从 REALTIME 删对应 id。
勾稽产出见 `h5_extra_checks`（spec h-cycle-formula-second-tier-closure 波次 3）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H8"

#: 值绑定（共享库现扫 0 条记录、后端没有 H8 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（``h8_extra_checks.CHECK_*``，守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    "h8-1.adjudication-vs-detail": "h8.detail_cross",
    "h8-8.h81-dep-reconcile": "h8.dep_reconcile",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h8-1.asset-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.change-rate": '比率由页面现算，后端没有存比率值',
    "h8-1.contra-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.fill-from-h82-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.publish-adjudicated": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.sync-end-adj-from-h83": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h8-1.tb-diff-rows": '差额由页面现算，后端没有存差额',
    "h8-10.apply-h811-groups-to-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.impairment-book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.impairment-over-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.impairment-recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.impairment-supplement": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.map-already-provided-from-h88": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.reconcile-with-k11": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.required-impairment": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.seed-rows-from-h82": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-10.validate-h8-impairment-prep": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.apply-recoverable-writeback": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.cost-of-equity": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.pre-tax-discount-rate": '比率由页面现算，后端没有存比率值',
    "h8-11.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.resolve-h8-fair-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.sync-checks": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h8-11.total-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-11.wacc-after-tax": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-12.termination-gain-loss": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-13.push-short-term-to-h813": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-13.rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.contra-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.contra-end-balance-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.cross-validation": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.initial-measurement": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.pull-dep-from-h88": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.recalc-h8-detail-row": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.recalc-h8-detail-row-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-2.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-3.h83-adjustment-sync": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-3.h83-adjustment-sync-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-3.h83-adjustment-sync-3": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-3.h83-adjustment-sync-4": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.combine-conclusion": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.direct-use-right": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.identified-asset": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.lease-identification-conclusion": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.low-value-conclusion": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.split-conclusion": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-4.term-within12": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-5.lease-term-months": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-5.push-lease-term-to-h86": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-5.reassessment-conclusion": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-5.resolve-effective-lease-term-months": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-6.build-h86-amort-schedule": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-6.build-h86-amort-schedule-2": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-6.initial-measurement": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-6.pull-lease-term-from-h85": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-7.derive-modification-type": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-7.lease-payments-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-7.liability-adjustment": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-7.remeasurement": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-7.scope-reduction": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.dep-total": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.depreciation-period": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.impairment-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.import-from-h82": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.monthly-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.period-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-8.sync-lease-term-from-h85": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-9.allocation-total": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-9.allocation-vs-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h8-x.build-h8-h9-contract-variance": '差额由页面现算，后端没有存差额',
    "h8-x.h8-vs-h9-linkage": '页面打开时按录入数据现算，后端没有存这个值',
    "note.aggregate-h810-impairment-by-category": '页面打开时按录入数据现算，后端没有存这个值',
    "note.disclosure-auto-fill": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-sources": '页面打开时按录入数据现算，后端没有存这个值',
    "note.pull-from-sources-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.recompute-derived-layers": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H8 登记（登记进 ``formula_subjects.SUBJECTS["H8"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
