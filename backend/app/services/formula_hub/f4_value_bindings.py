"""F4 应付账款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 F4 的 wp 域值来源：0 条（键清单
``tests/fixtures/value_source_keys/f4.txt`` 为空；F4 没有 ``f4_value_sources`` 写入方，``checklist_responses``
里 F4 只有 ``F4-1-tb-amount`` 一项）⇒ ``BINDINGS = ()``，``CHECK_BINDINGS = {}``，全部条目进 ``REALTIME``。
将来新增写入方并入库记录后，按写入方跳过条件逐条把 id 从 ``REALTIME`` 挪进 ``BINDINGS``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F4"

#: 值来源库没有 F4 记录 ⇒ 不登记任何绑定（宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（F4 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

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
    # F4-1 审定表
    "f4-1.audited": _ADJ,
    "f4-1.change-amount": _ADJ,
    "f4-1.change-rate": _ADJ,
    "f4-1.subtotal": _ADJ,
    "f4-1.closing-from-detail": "期末数由页面按明细汇总带入，后端没有存汇总结果",
    "f4-1.cross-check": "两种分类合计的差额由页面现算，后端没有存差额",
    "f4-1.tb-check": "差额由页面现算；试算平衡表数只在页面录入或带入",
    # F4-2 明细表
    "f4-2.opening-audited": _DETAIL,
    "f4-2.closing-balance": _DETAIL,
    "f4-2.closing-unadjusted": _DETAIL,
    "f4-2.closing-audited": _DETAIL,
    "f4-2.abnormal-rows": "异常行由页面逐行判断，后端没有存判断结果",
    "f4-2.subtotal": _TOTAL,
    # F4-3 调整分录
    "f4-3.balanced": "借贷合计由页面现算，后端没有存平衡结果",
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
    # F4-6 关联方检查
    "f4-6.related-party-candidates": _FETCH,
    "f4-6.closing-balance": _CHECK,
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
    # F4-9 供应商融资检查
    "f4-9.supplier-candidates": _FETCH,
    "f4-9.financing-difference": _DIFF,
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
