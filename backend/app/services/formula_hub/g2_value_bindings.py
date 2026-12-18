"""G2 应收利息：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库），审定结论键
``G2-1-adjudicated-amount``（conclusion 列）登记绑定；其余条目保留 REALTIME（宁缺勿造）——
试算表核对条目（``g2-1.has-variance-highlight``）比较的是页面审定合计与 TB 数、后端没有存差额，
审定键是它的一侧输入不是它的结果，不登记。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G2"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）。
#: 🔴 绑「审定数」而非 has-variance-highlight：结论列 = 审定表合计的审定值（可比对 G5/G9 同型先例），
#: 试算表核对条目的结果（差额高亮）后端没存、审定键只是它的一侧输入。
BINDINGS: tuple[Binding, ...] = (
    Binding("g2-1.audited-amount", "G2-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（G2 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g2-1.apply-adjustment-writeback": '调整确认后由页面按净额回写审定表，后端没有存回写结果',
    "g2-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-1.footer-total": '合计由页面按净值口径现算，后端没有存合计',
    "g2-1.has-variance-highlight": '审定合计与试算平衡表数的差异高亮由页面现算，后端没有存结果',
    "g2-1.leaf-keys-for-section": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-1.sync-from-supporting": '由页面点汇总带入按钮时从明细表与坏账准备表带入，后端没有存带入结果',
    "g2-2.accrued-days": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-2.debit-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-2.interest365": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-2.net-receivable": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-3.totals": '页面打开时按录入数据现算各列合计与期末审定，后端没有存这个值',
    "g2-4.is-debit-credit-balanced": '提示由页面按当前数据现算，后端没有存结果',
    "g2-5.interest365": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-6.summary": '页面打开时按录入数据现算各列合计，后端没有存合计',
    "g2-8.interest-check": '凭证利息核验由页面按面值利率与天数现算，后端没有存核验结果',
    "g2-8.overdue-days": '凭证逾期天数由页面按凭证日期现算，后端没有存这个天数',
    "g2-8.recovery-days": '凭证收回逾期天数由页面按是否按期收回现算，后端没有存这个天数',
    "g2-7.ecl-difference": '提示由页面按当前数据现算，后端没有存结果',
    "g2-7.expected-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g2-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g2-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G2 登记（登记进 ``formula_subjects.SUBJECTS["G2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
