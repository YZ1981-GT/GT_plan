"""F3 应付票据：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

经 ``formula_subjects.SUBJECTS["F3"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-17 波次 4 录入样例后现扫共享库，键清单钉在
``tests/fixtures/value_source_keys/f3.txt``）。写入方 ``checklist_f3_sources``（经 ``f_cycle_registry``）逐行重算：

* ``F3-2-rows``（票据明细）：期末未审 / 期末审定 / 期限天数（期限 ≤0 的行不记，宁缺勿造 ⇒ 期限天数按有值行匹配）；
* ``F3-4-rows``（利息测算）：期限天数 / 应计利息 / 差异。

逐行绑定用 ``EACH_ROW``（``"*"``，``labels_source=False``）；合计 / 汇总 / 检查表 / 建议等只在页面算的条目进 ``REALTIME``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F3"

#: 写入方条目（字面量同 ``checklist_f3_sources``；本模块只依赖标准库，不 import）
DETAIL_ITEM = "F3-2-rows"
INTEREST_ITEM = "F3-4-rows"

BINDINGS: tuple[Binding, ...] = (
    # F3-2 票据明细逐行三值
    Binding("f3-2.closing-unadjusted", DETAIL_ITEM, EACH_ROW, "closingUnadjusted", labels_source=False),
    Binding("f3-2.closing-audited", DETAIL_ITEM, EACH_ROW, "closingAdjusted", labels_source=False),
    Binding("f3-2.term-days", DETAIL_ITEM, EACH_ROW, "termDays", labels_source=False),
    # F3-4 利息测算逐行三值
    Binding("f3-4.term-days", INTEREST_ITEM, EACH_ROW, "termDays", labels_source=False),
    Binding("f3-4.payable-interest", INTEREST_ITEM, EACH_ROW, "payableInterest", labels_source=False),
    Binding("f3-4.variance", INTEREST_ITEM, EACH_ROW, "variance", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec f-cycle-formula-second-tier-closure R2：``f_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "f3-1.difference-row": "f3.tb_diff",
    "f3-3.balanced": "f3.balance_check",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_ROW = "明细逐行由页面现算，公式中心暂不显示逐行值"
_TODAY = "按打开页面当天现算，每天都会变，后端不记"
_DIFF = "差额由页面现算，后端没有存差额"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_HINT = "提示由页面按当前数据现算，后端没有存结果"
_SUGGEST = "建议分录由页面现算，点生成按钮后才写入 F3-3 调整分录"
_CHECK = "检查表由页面逐行现算，后端没有存这些值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # F3-1 审定表
    "f3-1.opening-audited": _PAGE,
    "f3-1.closing-unadjusted": _PAGE,
    "f3-1.closing-audited": _PAGE,
    "f3-1.subtotal": _PAGE,
    "f3-1.period-by-category": "本期发生由页面从 F3-2 明细按票据类别汇总带入，后端没有存这个值",
    "f3-1.detail-cross-validation": _DIFF,
    # F3-2 明细表（逐行三值已转正：EACH_ROW 绑定见上）
    "f3-2.category-aggregate": "按类别汇总由页面现算，供审定表与附注取数，后端没有存这个值",
    "f3-2.overdue-days": _TODAY,
    "f3-2.maturity-bucket": "到期账龄按打开页面当天的逾期天数现算，后端不记",
    "f3-2.subtotal": _TOTAL,
    "f3-2.abnormal-count": _HINT,
    "f3-2.deposit-hint": _HINT,
    "f3-2.bank-unconfirmed": _HINT,
    # F3-3 调整分录（f3-3.balanced 已转正：后端勾稽 f3.balance_check）
    # F3-4 利息测算（逐行三值已转正：EACH_ROW 绑定见上）
    "f3-4.totals": _TOTAL,
    "f3-4.accrual-suggestion": _SUGGEST,
    # F3-5 逾期检查
    "f3-5.term-days": _ROW,
    "f3-5.overdue-days": _TODAY,
    "f3-5.unpaid-amount": _ROW,
    "f3-5.risk-flags": _HINT,
    "f3-5.reclass-suggestion": _SUGGEST,
    "f3-5.summary": _TOTAL,
    "f3-5.high-risk-count": _HINT,
    # F3-6 关联方
    "f3-6.closing-balance": _CHECK,
    "f3-6.concentration": _CHECK,
    "f3-6.risk-flags": _HINT,
    "f3-6.summary": _TOTAL,
    # F3-7 检查表
    "f3-7.section-totals": _TOTAL,
    "f3-7.check-ratios": _CHECK,
    "f3-7.low-ratio-hint": _HINT,
    "f3-7.evidence-match": _HINT,
    # 附注
    "note.class-rows": "附注分类余额由页面从 F3-1 审定表与 F3-2 明细现算，同步到附注后见附注底稿",
    "note.class-subtotal": _TOTAL,
    "note.other-items-subtotal": _TOTAL,
}

#: F3 登记（登记进 ``formula_subjects.SUBJECTS["F3"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
