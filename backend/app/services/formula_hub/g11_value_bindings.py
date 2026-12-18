"""G11 投资收益：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G11"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库）：审定确认时前端把审定表合计行的
审定值写进 ``G11-1-adjudicated-amount`` 的 conclusion 列，本模块把它绑到描述该合计的元数据条目
（有「合计」条目用合计、否则用「审定数」）；其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G11"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）
BINDINGS: tuple[Binding, ...] = (
    Binding("g11-1.adjusted-amount", "G11-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（G11 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g11-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g11-1.g11-account-code": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g11-2.adjusted-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g11-3.is-debit-credit-balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g11-4.adj-cross-check": '发生额合计与审定合计的勾稽差异由页面现算，后端没有存差额',
    "g11-4.average-balance": '平均投资余额由页面按期初期末现算，后端没有存这个值',
    "g11-4.pull-balances-from-tb": '投资科目期初期末余额由页面从试算表带入，后端没有存带入结果',
    "g11-4.pull-from-adjudication": '审定数由页面从审定表带入，后端没有存带入结果',
    "g11-4.return-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g11-4.return-rate-change": '收益率变动由页面现算，后端没有存这个值',
    "g11-4.vs-market-diff": '与市场收益率的差异由页面现算，后端没有存这个差额',
    "g11-5.credit-total": '凭证贷方合计由页面按抽凭明细现算，后端没有存这个值',
    "g11-note.disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G11 登记（登记进 ``formula_subjects.SUBJECTS["G11"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
