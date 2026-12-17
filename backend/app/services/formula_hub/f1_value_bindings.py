"""F1 预付账款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

经 ``formula_subjects.SUBJECTS["F1"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-16 现扫共享库 F1 宿主底稿的 wp 域值来源，键清单钉在
``tests/fixtures/value_source_keys/f1.txt``）。写入方 ``checklist_f1_sources``（经 ``f_cycle_registry`` 登记）逐行重算：

* ``F1-det-rows``（F1-2 明细，``useF1Detail.recalcRowFormulas`` 同式）：H 期初审定 = E + F + G、O 期末余额 = E + M − N、
  Q 期末未审 = O + P、X 期末审定 = Q + V + W；
* ``F1-rp-rows``（F1-6 关联方，``recalcRelatedPartyRow`` 同式）：期末 = 期初 + 借方 − 贷方、账面价值 = 期末 − 坏账准备；
* ``F1-lt-rows``（F1-5 长期挂账，``calcAuditedBalance`` 同式）：审定余额 = 期末余额 − 坏账准备。

写入方只跳过空白行与 ``__`` 开头的页面元数据行，非空白行四个字段总会写（0 也写）⇒ 逐行绑定（``"*"``）不会时有时无。
来源标签一律由写入方自拼（``labels_source=False``）。合计 / 核对 / 比例等只在页面算的条目进 ``REALTIME``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F1"

#: 写入方条目（字面量同 ``checklist_f1_sources``；本模块只依赖标准库，不 import）
DETAIL_ITEM = "F1-det-rows"
RELATED_ITEM = "F1-rp-rows"
LONGTERM_ITEM = "F1-lt-rows"

BINDINGS: tuple[Binding, ...] = (
    # F1-2 明细逐行（H / O / Q / X）
    Binding("f1-2.prior-audited", DETAIL_ITEM, EACH_ROW, "priorAudited", labels_source=False),
    Binding("f1-2.end-balance", DETAIL_ITEM, EACH_ROW, "endBalance", labels_source=False),
    Binding("f1-2.end-unadjusted", DETAIL_ITEM, EACH_ROW, "endUnadjusted", labels_source=False),
    Binding("f1-2.end-audited", DETAIL_ITEM, EACH_ROW, "endAudited", labels_source=False),
    # F1-5 长期挂账逐行审定余额
    Binding("f1-5.audited-balance", LONGTERM_ITEM, EACH_ROW, "auditedBalance", labels_source=False),
    # F1-6 关联方逐行期末余额 / 账面价值
    Binding("f1-6.related-party-end-balance", RELATED_ITEM, EACH_ROW, "endBalance", labels_source=False),
    Binding("f1-6.book-value", RELATED_ITEM, EACH_ROW, "bookValue", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec f-cycle-formula-second-tier-closure R2：``f_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "f1-1.trial-balance-diff": "f1.tb_diff",
    "f1-3.balanced": "f1.balance_check",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_SUM = "合计由页面现算，后端只存逐行值"
_DIFF = "差额由页面现算，后端没有存差额"
_TAKE = "页面从别的表现取，后端没有单独存这一步"
_ANALYSIS = "分析表由页面按录入值现算，后端没有存这些值"
_HINT = "提示由页面现算，后端没有存判定结果"
_CHECK = "检查表由页面逐行现算，后端没有存汇总值"
_NOTE = "附注披露表由页面现算，后端没有存这个值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # F1-1 审定表
    "f1-1.audited-amount": "审定表由页面按明细聚合与手填调整现算，后端没有存审定表的值",
    "f1-1.change-amount": _PAGE,
    "f1-1.change-rate": _PAGE,
    "f1-1.subtotal": _SUM,
    "f1-1.nature-aggregation": _TAKE,
    "f1-1.aging-aggregation": _TAKE,
    "f1-1.cross-validation": "两种分类合计的差额由页面现算，后端没有存差额",
    "f1-1.adjustment-reconcile": "与 F1-3 调整分录的核对由页面现算，后端没有存结果",
    # F1-2 明细表
    "f1-2.aging-check": _HINT,
    "f1-2.tb-check": _DIFF,
    "f1-2.aging-pct": "占比由页面按合计现算，后端只存逐行余额",
    "f1-2.post-period-linkage": _HINT,
    # F1-3 调整分录（f1-3.balanced 已转正：后端勾稽 f1.balance_check）
    "f1-3.adjustment-totals": "按类别归集由页面现算，后端没有存归集结果",
    # F1-4 实质性分析
    "f1-4.balance-total": _ANALYSIS,
    "f1-4.period-change": _ANALYSIS,
    "f1-4.inventory-ratio": _ANALYSIS,
    "f1-4.purchase-ratio": _ANALYSIS,
    "f1-4.supplier-end-balance": _ANALYSIS,
    "f1-4.supplier-book-value": _ANALYSIS,
    "f1-4.top5": _ANALYSIS,
    "f1-4.prepaid-vs-payable": _HINT,
    "f1-4.debit-total": _ANALYSIS,
    "f1-4.credit-total": _ANALYSIS,
    "f1-4.prepaid-turnover-days": _HINT,
    "f1-4.purchase-ratio-high": _HINT,
    "f1-4.prepaid-over-inventory": _HINT,
    # F1-5 / F1-6 取数与拟调整
    "f1-5.long-term-rows": _TAKE,
    "f1-5.suggested-adjustments": "拟调整由页面按长期挂账行现算，推送前后端没有存",
    "f1-6.related-party-rows": _TAKE,
    # F1-7 预付账款检查表
    "f1-7.anomaly-rate": _CHECK,
    "f1-7.post-period-settlement": _TAKE,
    "f1-7.coverage-ratio": _CHECK,
    "f1-7.low-coverage": _HINT,
    "f1-7.post-period-cross-check": _DIFF,
    "f1-7.evidence-amount-match": "逐笔单据勾稽由页面现算，后端没有存结果",
    # F1-CONF 函证程序
    "f1-conf.coverage": "函证覆盖率由页面按 F1-2 明细现算，后端没有存这个值",
    # 附注
    "note.aging-rows": _NOTE,
    "note.aging-subtotal-pct": _NOTE,
    "note.listed-aging-net": _NOTE,
    "note.soe-aging-net": _NOTE,
    "note.listed-over1": _NOTE,
    "note.soe-over1": _NOTE,
    "note.top5": _NOTE,
    "note.internal-checks": "披露表内部勾稽由页面现算，后端没有存结果",
}

#: F1 登记（``formula_subjects.SUBJECTS["F1"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
