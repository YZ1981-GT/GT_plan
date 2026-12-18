"""G5 长期应收款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库）：审定确认时前端把审定表合计行的
审定值写进 ``G5-1-adjudicated-amount`` 的 conclusion 列，本模块把它绑到描述该合计的元数据条目
（有「合计」条目用合计、否则用「审定数」）；其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G5"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）
BINDINGS: tuple[Binding, ...] = (
    Binding("g5-1.audited-amount", "G5-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec g-cycle-formula-second-tier-closure 任务 4.3：``g_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "g5-1.tb-check": "g5.tb_check",
    "g5-3.balanced": "g5.voucher_balance",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g5-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-2.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-3.totals": '明细各列合计由页面按录入行现算，后端没有存合计值',
    "g5-5.build-reconcile-row": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.carrying-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.ending-receivable": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.lease-financing-income": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.net-investment": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.sync-minimum-lease-payment": '最低租赁收款额由页面按各期租金与担保余值现算，后端没有存这个合计',
    "g5-5.validate-continuity": '期间连续性由页面按期校验，后端没有存校验结果',
    "g5-5.variance": '审计期末与账面期末的差异由页面现算，后端没有存这个差额',
    "g5-6.ending-receivable": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.installment-financing-income": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.net-investment": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.recalc-initial": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.received-principal": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.validate-continuity": '期间连续性由页面按期校验，后端没有存校验结果',
    "g5-note.listed-disclosure": '附注披露金额由页面取自审定表与租赁测算期末数，后端没有存披露结果',
    "g5-note.soe-disclosure": '附注披露金额由页面取自审定表与租赁测算期末数，后端没有存披露结果',}

#: G5 登记（登记进 ``formula_subjects.SUBJECTS["G5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
