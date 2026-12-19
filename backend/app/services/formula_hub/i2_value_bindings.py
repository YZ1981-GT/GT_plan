"""I2 开发支出：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 5）。

经 ``formula_subjects.SUBJECTS["I2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 波次 2.1 起（spec i-cycle-formula-second-tier-closure）
写入方 = ``checklist_i_sources``（``linkage_i`` 统一刷新步 + 保存钩子落库），锚点标量键登记绑定；
派生审定合计键真库 remark 空串不登记（KEYS_FINAL.md），其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "I2"

#: 值绑定（共享库现扫 0 条记录、后端没有 I2 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = (
    Binding("i2-1.tb-check", "I2-1-tb-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（波次 3：后端勾稽 ``i_extra_checks`` 承接的核对条目）
CHECK_BINDINGS: dict[str, str] = {
    "i2-1.tb-diff": "i2.tb_diff",
    "i2-3.debit-credit-balance": "i2.check_balance",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "i2-1.apply-aje-from-i23": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-1.asset-end-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-1.detail-totals": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-1.recalc-i2-adjudication-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-1.seed-adjudication-from-i22": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-1.summarize-i2-adjudication": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-11.extract-i27-outsource-total": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-11.sample-meta": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-12.linked-cap-total": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-12.sync-population-from-i22": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-13.cross-period-amount": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-13.date-diff-days": '差额由页面现算，后端没有存差额',
    "i2-13.is-cutoff-period-crossing": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-15.impairment-valid": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-15.publish-impairment-to-parent": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-15.recompute-i2-impairment-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-15.seed-from-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-16.link-recoverable-to-impairment": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-2.asset-end-balance": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-2.detail-totals": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-2.detail-totals-2": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-2.recalc-i2-detail-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-4.cas-items": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-4.draft-aje-from-cas-no": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-4.sync-projects-from-i27": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-5.change-rate": '比率由页面现算，后端没有存比率值',
    "i2-5.refresh-derived": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-6.evaluate-capitalization": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-6.link-cap-date-to-detail": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-6.validate-i26-cap-timing": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-7.cross-validate-i22-diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "i2-7.serialize-i2-project-detail-row": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-8.sample-meta": '页面打开时按录入数据现算，后端没有存这个值',
    "i2-8.sync-population-from-i27": '页面打开时按录入数据现算，后端没有存这个值',
    "note.nature-vs-movement-diff": '差额由页面现算，后端没有存差额',
    "note.seed-movement-from-i22": '页面打开时按录入数据现算，后端没有存这个值',
    "note.seed-movement-from-i22-2": '页面打开时按录入数据现算，后端没有存这个值',
    "note.seed-nature-capitalized-from-i27": '页面打开时按录入数据现算，后端没有存这个值'}

#: I2 登记（登记进 ``formula_subjects.SUBJECTS["I2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
