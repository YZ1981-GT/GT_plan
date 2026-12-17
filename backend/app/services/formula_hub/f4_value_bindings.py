"""F4 应付账款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2 /
spec f-cycle-formula-second-tier-closure R1 转正）。

经 ``formula_subjects.SUBJECTS["F4"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-17 现扫共享库，键清单钉在
``tests/fixtures/value_source_keys/f4.txt``）。写入方 ``checklist_f4_sources``（经 ``f_cycle_registry`` 登记）逐行重算：

* ``F4-2-rows``（F4-2 明细，``useF4Detail`` enrich 行同式）：期初审定 / 期末余额 / 期末未审 / 期末审定四列；
* ``F4-1-adj-nature-rows`` / ``F4-1-adj-aging-rows``（F4-1 审定表两分类）：只记期初审定（期末段被明细聚合
  覆盖，后端不复现 ⇒ 期末值来源与勾稽都从 responses 现算，见波次 2）；
* ``F4-6-rows``（F4-6 关联方）：期末余额 = 期初 + 贷方 − 借方；
* ``F4-9-rows``（F4-9 供应商融资）：差异 = 融资 − 采购。

写入方只跳过空白行与合计行，非空白行字段总会写 ⇒ 逐行绑定（``"*"``）不会时有时无；来源标签一律
写入方自拼（``labels_source=False``）。审定表 / 取数 / 分析 / 附注等只在页面算的条目进 ``REALTIME``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F4"

#: 写入方条目（字面量同 ``checklist_f4_sources``；本模块只依赖标准库，不 import）
DETAIL_ITEM = "F4-2-rows"
NATURE_ITEM = "F4-1-adj-nature-rows"
AGING_ITEM = "F4-1-adj-aging-rows"
RELATED_ITEM = "F4-6-rows"
FINANCING_ITEM = "F4-9-rows"

BINDINGS: tuple[Binding, ...] = (
    # F4-2 明细逐行四列
    Binding("f4-2.opening-audited", DETAIL_ITEM, EACH_ROW, "openingAudited", labels_source=False),
    Binding("f4-2.closing-balance", DETAIL_ITEM, EACH_ROW, "closingBalance", labels_source=False),
    Binding("f4-2.closing-unadjusted", DETAIL_ITEM, EACH_ROW, "closingUnadjusted", labels_source=False),
    Binding("f4-2.closing-audited", DETAIL_ITEM, EACH_ROW, "closingAudited", labels_source=False),
    # F4-1 审定表两分类：期初审定逐行
    Binding("f4-1.audited", NATURE_ITEM, EACH_ROW, "openingAdjusted", labels_source=False),
    Binding("f4-1.audited", AGING_ITEM, EACH_ROW, "openingAdjusted", labels_source=False),
    # F4-6 关联方逐行期末余额
    Binding("f4-6.closing-balance", RELATED_ITEM, EACH_ROW, "closingBalance", labels_source=False),
    # F4-9 供应商融资逐行差异
    Binding("f4-9.financing-difference", FINANCING_ITEM, EACH_ROW, "difference", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec f-cycle-formula-second-tier-closure R2：``f_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "f4-1.cross-check": "f4.cross_check",
    "f4-3.balanced": "f4.balance_check",
}

_ADJ = "审定表由页面按明细现算，后端没有存这个值"
_DETAIL = "明细逐行由页面现算，后端没有存这个值"
_DIFF = "差额由页面现算，后端没有存差额"
_FETCH = "页面打开时从其他表取数，后端没有存取数结果"
_ANALYSIS = "分析表由页面按明细现算，后端没有存这些值"
_CHECK = "检查表由页面逐行现算，后端没有存这些值"
_TOTAL = "合计由页面逐行汇总，后端没有存合计值"
_NOTE = "附注页由页面按审定表现算，后端没有存这些值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # F4-1 审定表（f4-1.audited 已转正：F4-1-adj-nature/aging-rows 逐行期初审定）
    "f4-1.change-amount": _ADJ,
    "f4-1.change-rate": _ADJ,
    "f4-1.subtotal": _ADJ,
    "f4-1.closing-from-detail": "期末数由页面按明细汇总带入，后端没有存汇总结果",
    "f4-1.tb-check": "差额由页面现算；试算平衡表数只在页面录入或带入",
    # F4-2 明细表（四列已转正）
    "f4-2.abnormal-rows": "异常行由页面逐行判断，后端没有存判断结果",
    "f4-2.subtotal": _TOTAL,
    # F4-3 调整分录（f4-3.balanced 已转正：后端勾稽 f4.balance_check）
    # F4-4 实质性分析
    "f4-4.purchases": _ANALYSIS,
    "f4-4.payable-turnover": _ANALYSIS,
    "f4-4.payment-days": _ANALYSIS,
    "f4-4.industry-difference": _DIFF,
    "f4-4.top-creditors": _FETCH,
    "f4-4.top-change-amount": _ANALYSIS,
    "f4-4.top-change-rate": _ANALYSIS,
    "f4-4.top-creditors-subtotal": _TOTAL,
    # F4-5 长期挂账检查
    "f4-5.over-one-year-candidates": _FETCH,
    "f4-5.summary": _TOTAL,
    "f4-5.high-risk": _CHECK,
    # F4-6 关联方检查（f4-6.closing-balance 已转正：F4-6-rows 逐行期末余额）
    "f4-6.related-party-candidates": _FETCH,
    "f4-6.concentration": _CHECK,
    "f4-6.summary": _TOTAL,
    "f4-6.detail-difference": _DIFF,
    "f4-6.high-risk": _CHECK,
    # F4-7 未入账检查
    "f4-7.closing-balance": _CHECK,
    "f4-7.average-payment-days": _CHECK,
    "f4-7.payment-difference": _DIFF,
    "f4-7.estimated-amount": _CHECK,
    "f4-7.estimate-voucher-check": _CHECK,
    "f4-7.section-subtotal": _TOTAL,
    "f4-7.candidate-adjustment": _TOTAL,
    # F4-8 应付账款检查
    "f4-8.book-amounts": _FETCH,
    "f4-8.check-ratio": _CHECK,
    "f4-8.low-ratio": _CHECK,
    "f4-8.evidence-match": "逐笔证据核对由页面现算，后端没有存核对结果",
    # F4-9 供应商融资检查（f4-9.financing-difference 已转正：F4-9-rows 逐行差异）
    "f4-9.supplier-candidates": _FETCH,
    "f4-9.group-subtotal": _TOTAL,
    "f4-9.over-purchase": _CHECK,
    # 附注（上市 / 国企）
    "note.listed-nature": _NOTE,
    "note.listed-nature-total": _NOTE,
    "note.listed-adjudication-check": _NOTE,
    "note.over-one-year-rows": "页面打开时从 F4-5 取数，后端没有存取数结果",
    "note.listed-over-one-year-total": _NOTE,
    "note.soe-aging": _NOTE,
    "note.soe-aging-total": _NOTE,
    "note.soe-nature-check": _NOTE,
    "note.soe-over-one-year-total": _NOTE,
    "note.soe-important-check": _NOTE,
}

#: F4 登记（将来 ``formula_subjects.SUBJECTS["F4"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
