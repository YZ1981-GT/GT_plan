"""H1 固定资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H1"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-16 现扫共享库 H1 的 wp 域值来源 15 个键，键清单
``tests/fixtures/value_source_keys/h1.txt``）。写入方：``formula_push.bindings.balance_adj_extract``
的 ``"H1"`` 段（``H1-1-cost-rows`` / ``H1-1-dep-rows`` / ``H1-1-impair-rows`` 三段行清单，行审定
= 未审 + AJE + RJE，写入方 = ``useH1Adjudication`` 的审定回写），来源标签由写入方自拼。

**不绑**：键清单里只有 ``detailAudited``（明细审定数）一个字段；H1-1 审定表的表级核对值
（试算平衡表数、三角勾稽差额）与各检查表、折旧、减值、附注取数，共享库现扫没有记录 ⇒ 宁缺勿造，
全部登记 REALTIME。共享库有了同口径记录后再按写入方口径登记绑定，并把对应 id 从 REALTIME 删掉。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H1"

#: 写入方条目（字面量同 formula_push.bindings.balance_adj_extract 的 "H1" 段）
_ROWS = (("H1-1-cost-rows", "row-c-", "原值区块"), ("H1-1-dep-rows", "row-d-", "累计折旧区块"),
         ("H1-1-impair-rows", "row-i-", "减值准备区块"))

#: H1-1 审定表三区块逐行明细审定数（行 key 随分类配置变 ⇒ 前缀通配；字段与 useH1Adjudication 同名）
BINDINGS: tuple[Binding, ...] = tuple(
    Binding("h1-1.adjudication-from-detail", item, f"{prefix}*", "detailAudited", label=label, labels_source=False)
    for item, prefix, label in _ROWS
)

#: 元数据 id → 勾稽标识（``h1_extra_checks.CHECK_*``，守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    "h1-1.triangle-reconciliation": "h1.triangle",
    "h1-1.difference-rows": "h1.tb_diff",
    "h1-1.adjustment-check": "h1.aje_rje_check",
}

_PAGE = "页面打开时按录入数据现算，后端没有存这个值"
_DIFF = "差额由页面现算，后端没有存差额"
_CHECK = "检查表由页面逐行现算，后端没有存汇总值"
_DEP = "折旧测算由页面按样本行现算，后端没有存测算值"
_NOTE = "附注取数由页面按明细与审定表现算，后端没有存披露结果"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h1-1.audited-amount": "审定行随录入逐行现算；后端只存了审定行的明细审定数",
    "h1-1.asset-end-balance": _PAGE,
    "h1-1.contra-end-balance": _PAGE,
    "h1-1.net-value": _PAGE,
    "h1-1.subtotal": _PAGE,
    "h1-1.net-rows": _PAGE,
    "h1-1.change-rate": _PAGE,
    "h1-1.sync-adjustments-from-h3": "调整分摊由页面按科目码与名称关键词分摊，后端没有存分摊结果",
    "h1-1.apply-category-prefill": "预填由页面按试算表子科目带入，后端没有存预填结果",
    "h1-1.publish-to-tb": "审定数经中文二次确认走显式发布门回写试算表；公式中心只显示试算表现值",
    "h1-2.asset-end-balance": "明细逐行现算；后端只存了审定行明细审定数",
    "h1-2.recalc-detail-row": _PAGE,
    "h1-2.contra-end-balance": _PAGE,
    "h1-2.impairment-end-balance": _PAGE,
    "h1-2.net-value": _PAGE,
    "h1-2.subtotal": _PAGE,
    "h1-2.category-subtotals": _PAGE,
    "h1-2.cross-validation": _DIFF,
    "h1-3.adjustment-sync": _PAGE,
    "h1-3.allocate-h3-adjustments-by-account": _PAGE,
    "h1-6.ratio-pct": "分析表比率由页面现算，后端没有存比率值",
    "h1-6.ratio-pct-2": "分析表比率由页面现算，后端没有存比率值",
    "h1-6.ratio-pct-3": "分析表比率由页面现算，后端没有存比率值",
    "h1-6.ratio-pct-4": "分析表比率由页面现算，后端没有存比率值",
    "h1-6.ratio-multiple": "分析表比率由页面现算，后端没有存比率值",
    "h1-6.new-rate": _PAGE,
    "h1-6.avg-useful-life": _PAGE,
    "h1-6.proportion": _PAGE,
    "h1-6.change-rate": _PAGE,
    "h1-6.depreciation-recalc": "折旧重算与差异率由页面现算，后端没有存重算结果",
    "h1-6.deferred-tax-recalc": "递延所得税测算由页面现算，后端没有存测算结果",
    "h1-6.anomalies": "异常标记由页面按阈值现算，后端没有存标记结果",
    "h1-6.fa-totals": _PAGE,
    "h1-7.net-value": _DEP,
    "h1-7.coverage-rate": _CHECK,
    "h1-7.trace-amount-diff": _DIFF,
    "h1-7.needs-amount-mismatch-warning": "核对提示由页面按当前数据现算，后端没有存结果",
    "h1-7.needs-cip-acceptance-warning": "核对提示由页面按当前数据现算，后端没有存结果",
    "h1-7.needs-provisional-dep-warning": "核对提示由页面按当前数据现算，后端没有存结果",
    "h1-7.linked-increase": "抽样总体带入由页面联动，后端没有存带入结果",
    "h1-7.push-dep-start-to-h12": "折旧起算联动由页面推送，后端没有存联动结果",
    "h1-7.cip-transfer-in-total": _PAGE,
    "h1-7.cash-paid-total": _PAGE,
    "h1-8.net-value": _DEP,
    "h1-8.disposal-gain-loss": _DEP,
    "h1-8.coverage-rate": _CHECK,
    "h1-8.linked-decrease": "抽样总体带入由页面联动，后端没有存带入结果",
    "h1-8.needs-eval-warning": "核对提示由页面按当前数据现算，后端没有存结果",
    "h1-8.needs-scrap-residual-warning": "核对提示由页面按当前数据现算，后端没有存结果",
    "h1-8.publish-disposal-completed": "处置完成联动由页面发布事件，后端没有存联动结果",
    "h1-12.straight-line": _DEP,
    "h1-12.double-declining": _DEP,
    "h1-12.sum-of-years": _DEP,
    "h1-12.units-of-production": _DEP,
    "h1-12.depreciation-with-impairment": _DEP,
    "h1-12.multi-impairment-test": _DEP,
    "h1-12.months-depreciated": _DEP,
    "h1-12.full-depreciation-date": _DEP,
    "h1-12.is-monotonically-increasing": "单调性校验由页面现算，后端没有存校验结果",
    "h1-12.monthly-dep-diff": _DIFF,
    "h1-13.row-alloc-sum": "折旧分配由页面按行现算，后端没有存分配结果",
    "h1-13.is-row-balanced": "配平校验由页面现算，后端没有存校验结果",
    "h1-13.depreciation-for-alloc": "折旧总额同步由页面联动，后端没有存同步结果",
    "h1-13.col-totals": "列合计由页面现算，后端没有存合计值",
    "h1-13.vs-h12-diff": _DIFF,
    "h1-13.reconciliation-rows": "跨科目勾稽由页面现算，后端没有存勾稽结果",
    "h1-14.indications": _CHECK,
    "h1-14.recoverable-amount": _CHECK,
    "h1-14.required-provision": "应计提减值由页面按账面与可收回金额现算，后端没有存测算值",
    "h1-14.supplement-total": _CHECK,
    "h1-14.category-totals": "分类汇总由页面现算，后端没有存合计值",
    "h1-14.parse-idle-assets-from-h4": "闲置资产带入由页面联动，后端没有存带入结果",
    "h1-14.dcf-sync-check": _DIFF,
    "h1-14.prep-validation": "编制校验由页面现算，后端没有存校验结果",
    "h1-14.k11-reconcile": "跨底稿勾稽由页面现算，后端没有存勾稽结果",
    "h1-15.resolve-fair-value": "可收回金额测算由页面现算，后端没有存测算值",
    "h1-15.cost-of-equity": _CHECK,
    "h1-15.wacc-after-tax": _CHECK,
    "h1-15.pre-tax-discount-rate": _CHECK,
    "h1-15.dcf-present-value": _CHECK,
    "h1-15.terminal-value": _CHECK,
    "h1-15.recoverable-amount": _CHECK,
    "h1-15.implied-impairment": "隐含减值由页面按账面与可收回金额现算，后端没有存差额",
    "h1-15.sensitivity-matrix": "敏感性分析由页面现算，后端没有存测算结果",
    "h1-19.lease-return-rate": "租赁收益率由页面现算，后端没有存比率值",
    "h1-19.lease-rent-auto": _PAGE,
    "h1-20.finance-lease-receivable": "融资租赁测算由页面现算，后端没有存测算值",
    "h1-20.gross-lease-investment": "融资租赁测算由页面现算，后端没有存测算值",
    "h1-20.unearned-finance-income": "融资租赁测算由页面现算，后端没有存测算值",
    "h1-20.pv-to-fv-ratio": _CHECK,
    "h1-20.solve-lease-implicit-rate-pct": "内含利率由页面解算，后端没有存解算结果",
    "h1-20.build-finance-lease-amortization": "摊销表由页面按实际利率法现算，后端没有存摊销结果",
    "h1-note.listed-movement-pull": _NOTE,
    "h1-note.soe-movement-pull": _NOTE,
    "note.derive-fully-depreciated-from-detail": _NOTE,
    "note.derive-soe-fully-depreciated": _NOTE,
}

#: H1 登记（``formula_subjects.SUBJECTS["H1"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)

