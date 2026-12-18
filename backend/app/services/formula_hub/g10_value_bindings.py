"""G10 交易性金融负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G10"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库）：审定确认时前端把审定表合计行的
审定值写进 ``G10-1-adjudicated-amount`` 的 conclusion 列，本模块把它绑到描述该合计的元数据条目
（有「合计」条目用合计、否则用「审定数」）；其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G10"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）
BINDINGS: tuple[Binding, ...] = (
    Binding("g10-1.subtotal-for-group", "G10-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（G10 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g10-1.adjusted-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.book-from-parts": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.credit-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.detail-cross-variance": '账面审定合计与明细期末合计的勾稽差异由页面现算，后端没有存差额',
    "g10-1.has-variance-highlight": '账面余额审定合计与试算平衡表数的差异高亮由页面现算，后端没有存结果',
    "g10-1.three-part-mismatches": '初始加累计公允价值变动是否等于账面由页面现判，后端没有存结果',
    "g10-2.adj-cross-variance": '明细审定合计与审定表期末审定数的勾稽差异由页面现算，后端没有存差额',
    "g10-2.g10-detail-closing-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-2.totals": '合计行由页面按各明细行逐列求和现算，后端没有存合计',
    "g10-3.apply-g10-adjustment-writebacks": '调整回写由页面监听确认后按行写入，后端没有存回写结果',
    "g10-3.balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g10-4.total-book-value": '账面价值合计由页面按各行现算，后端没有存合计',
    "g10-5.totals": '合计行由页面按各测试行逐列求和现算，后端没有存合计',
    "g10-6.fv-cross-variance": '三档企业期末与公允测试审定公允价值的勾稽差异由页面现算，后端没有存差额',
    "g10-6.l3-reconciliation": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-6.pull-from-detail": '三档明细与公允测试数据由页面按负债名匹配带入，后端没有存带入结果',
    "g10-6.variance": '企业期末与公式期末的差异由页面现算，后端没有存差额',
    "g10-7.balanced": '借贷平衡由页面按抽样明细现算，后端没有存结果',
    "g10-8.procedure-summary": '程序摘要计数由页面按问卷填写情况现算，后端没有存结果',
    "g10-8.issues-to-adjustment": '不合规项转备忘调整由页面按核查结论生成，后端没有存推送结果',
    "g10-note.disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
}

#: G10 登记（登记进 ``formula_subjects.SUBJECTS["G10"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
