"""G8 其他权益工具投资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G8"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库）：审定确认时前端把审定表合计行的
审定值写进 ``G8-1-adjudicated-amount`` 的 conclusion 列，本模块把它绑到描述该合计的元数据条目
（有「合计」条目用合计、否则用「审定数」）；其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G8"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）
BINDINGS: tuple[Binding, ...] = (
    Binding("g8-1.subtotal", "G8-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（G8 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g8-1.adjusted-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g8-1.apply-g8-adjustment-writeback": '调整分录回写由页面监听确认后写入，后端没有存回写结果',
    "g8-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g8-1.detail-cross-variance": '审定合计与明细表期末合计的勾稽差异由页面现算，后端没有存差额',
    "g8-1.fv-cross-variance": '审定合计与公允测试审定公允价值的勾稽差异由页面现算，后端没有存差额',
    "g8-1.load-trial-balance-from-api": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g8-1.sync-unadjusted-from-detail": '期初期末未审数由页面从明细表带入，后端没有存带入结果',
    "g8-2.adj-cross-variance": '明细审定合计与审定表期末审定数的勾稽差异由页面现算，后端没有存差额',
    "g8-2.totals": '合计行由页面按各明细行逐列求和现算，后端没有存合计',
    "g8-3.balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g8-4.fair-value-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g8-4.fair-value-diff": '提示由页面按当前数据现算，后端没有存结果',
    "g8-4.fair-value-price-impact": '页面打开时按录入数据现算，后端没有存这个值',
    "g8-4.fair-value-qty-impact": '页面打开时按录入数据现算，后端没有存这个值',
    "g8-5.detail-book-diff": '本表与明细表的账面合计差异由页面现算，后端没有存差额',
    "g8-5.total-book-value": '账面价值合计由页面按各行现算，后端没有存合计',
    "g8-6.coverage": '抽样覆盖率由页面按已抽样本与总体现算，后端没有存覆盖率',
    "g8-6.is-debit-credit-balanced": '借贷平衡由页面按抽样明细现算，后端没有存结果',
    "g8-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g8-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
}

#: G8 登记（登记进 ``formula_subjects.SUBJECTS["G8"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
