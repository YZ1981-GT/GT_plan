"""H2 在建工程：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H2 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h2.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状（2026-12-17 更新）：值来源写入方已建（波次 2 `checklist_h_sources` 路径 B，
经 `linkage_hcycle` 挂统一刷新与保存钩子）；共享库现扫 H2 仍 0 键（前端未录入审定表）
⇒ 值绑定继续宁缺勿造留空，等前端录入后按写入方口径登记并从 REALTIME 删对应 id。
勾稽产出见 `h2_extra_checks`（spec h-cycle-formula-second-tier-closure 波次 3）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H2"

#: 值绑定（共享库现扫 0 条记录、后端没有 H2 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（``h2_extra_checks.CHECK_*``，守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    "h2-2.cross-validation-h1": "h2.detail_cross",
    "h2-1.tb-compare-rows": "h2.tb_diff",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h2-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-1.change-rate-threshold": '比率由页面现算，后端没有存比率值',
    "h2-1.detail-diff": '差额由页面现算，后端没有存差额',
    "h2-1.net-identity-diff": '差额由页面现算，后端没有存差额',
    "h2-1.net-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-1.sync-end-adjustment-from-h23": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-1.sync-from-h22": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-1.transfer-diff": '差额由页面现算，后端没有存差额',
    "h2-1.triangle-errors": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h2-10.cap-diff-rate": '差额由页面现算，后端没有存差额',
    "h2-10.cap-rate-from-actual-interest": '比率由页面现算，后端没有存比率值',
    "h2-10.exceeds-interest-ceiling": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-10.general-loan-supp": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-10.monthly-weighted-exp-chain": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-10.pull-general-loans-from-l1": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-10.total-cap-with-borrow": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-11.excess-weighted-exp": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-11.special-loan-cap": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-15.classify-sync-status": '提示与状态由页面按当前数据现算，后端没有存结果',
    "h2-15.cost-of-equity": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-15.recalc-calc-row": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-15.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-15.supplement-rows": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-2.capitalized-interest-end": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-2.cip-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-2.completion-rate": '比率由页面现算，后端没有存比率值',
    "h2-2.end-audited": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-2.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-5.h1-transfer-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h2-5.missed-depreciation": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-5.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-5.overdue-days": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-5.transfer-condition": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-8.coverage-rate": '比率由页面现算，后端没有存比率值',
    "h2-8.needs": '页面打开时按录入数据现算，后端没有存这个值',
    "h2-9.coverage-rate": '比率由页面现算，后端没有存比率值',
    "h2-9.settlement-aje": '页面打开时按录入数据现算，后端没有存这个值',
    "note.disclosure-auto-fill": '页面打开时按录入数据现算，后端没有存这个值',
    "note.disclosure-auto-fill-2": '页面打开时按录入数据现算，后端没有存这个值',
}

#: H2 登记（登记进 ``formula_subjects.SUBJECTS["H2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
