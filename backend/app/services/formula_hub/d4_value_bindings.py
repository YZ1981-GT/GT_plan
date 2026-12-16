"""D4 营业收入：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 1）。

经 ``formula_subjects.SUBJECTS["D4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（键清单 ``tests/fixtures/value_source_keys/d4.txt``，共享库 D4 宿主底稿的 wp 域值来源去重）。
写入方：

* ``d4_value_sources``（统一刷新时按 ``d4_adjudication`` 口径记）：``D4-adj`` 审定表派生行合计（主营 / 其他业务 × 本期 / 上期 ×
  未审 / 审计调整 / 审定）、``D4-2-rows`` / ``D4-3-rows`` 明细合计（``total``，有明细就四个字段都写）；
* ``checklist_aggregates._aggregate_d4_walkthrough``（``D4-14-transactions`` 聚合，权威实现 ``useD4WalkthroughTest``）：
  检查金额合计恒写，检查比例（分母 ≤ 0 不记）、异常率（有事项才记）、抽样进度（未设目标样本量不记）；
* ``checklist_value_sources._compute_d4_discount_rate``（``D4-19-rows`` 逐行折扣比例，与 ``calcDiscountRate`` 同口径、恒写）。

来源标签一律由写入方自拼（``labels_source=False``）。

**不绑**：``D4-2-rows`` / ``D4-3-rows`` 的 ``group-{序号}``（写入方金额为 0 不写，按产品 / 项目的段时有时无）；
明细「本期审定」（``d4-2.audited-with-adj`` / ``d4-3.audited-with-adj``）不借 ``D4-adj`` 的派生行审定：数相同，但来源标签写的是
D4-1 审定表派生行，在明细表上看会对不上。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D4"

#: 写入方条目（字面量同 ``d4_value_sources`` / ``d4_adjudication`` / ``checklist_aggregates``；本模块只依赖标准库，不 import）
ADJ_KEY = "D4-adj"
MAIN_DETAIL_KEY = "D4-2-rows"
OTHER_DETAIL_KEY = "D4-3-rows"
WALKTHROUGH_KEY = "D4-14-transactions"
DISCOUNT_KEY = "D4-19-rows"
#: D4-adj 派生行合计的段：(字段后缀, 显示名)，顺序同页面列（本期在前）
_ADJ_PARTS = (("current-unadj", "本期未审"), ("current-aje", "本期审计调整"), ("current-aud", "本期审定"),
              ("prior-unadj", "上期未审"), ("prior-aje", "上期审计调整"), ("prior-aud", "上期审定"))
#: 明细合计的字段（``d4_value_sources._FIELD_LABELS``）
_DETAIL_PARTS = (("currentUnadjusted", "本期未审"), ("currentAje", "本期审计调整"),
                 ("priorUnadjusted", "上期未审"), ("priorAje", "上期审计调整"))


def _adj_parts(meta_id: str, section: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, ADJ_KEY, f"{section}-total", f, label=label, labels_source=False)
                 for f, label in _ADJ_PARTS)


def _detail_total(meta_id: str, item: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, "total", f, label=label, labels_source=False) for f, label in _DETAIL_PARTS)


BINDINGS: tuple[Binding, ...] = (
    # D4-1 主营 / 其他业务按 D4-2、D4-3 聚合的派生行合计（未审 + 审计调整；重分类调整在 D4-1 行上录，不在派生合计里）
    *_adj_parts("d4-1.main-revenue-by-product", "main"),
    *_adj_parts("d4-1.other-revenue-by-item", "other"),
    # D4-2 本期未审合计（Σ 1~12 月）：明细合计行的本期未审
    Binding("d4-2.monthly-total", MAIN_DETAIL_KEY, "total", "currentUnadjusted", labels_source=False),
    # D4-2 / D4-3 明细合计（逐列合计四段）
    *_detail_total("d4-2.subtotal", MAIN_DETAIL_KEY),
    *_detail_total("d4-3.subtotal", OTHER_DETAIL_KEY),
    # D4-14 穿行测试聚合（后端存的是百分比数值，同页面显示口径）
    Binding("d4-14.anomaly-rate", WALKTHROUGH_KEY, AGGREGATE_ROW, "anomalyRate", label="异常率（%）",
            labels_source=False),
    Binding("d4-14.total-voucher-amount", WALKTHROUGH_KEY, AGGREGATE_ROW, "totalVoucherAmount", labels_source=False),
    Binding("d4-14.coverage-rate", WALKTHROUGH_KEY, AGGREGATE_ROW, "coverageRate", label="检查比例（%）",
            labels_source=False),
    Binding("d4-14.sampling-progress", WALKTHROUGH_KEY, AGGREGATE_ROW, "samplingProgress", label="抽样进度（%）",
            labels_source=False),
    # D4-19 折扣比例（逐行，小数比率）
    Binding("d4-19.discount-rate", DISCOUNT_KEY, EACH_ROW, "discountRate", labels_source=False, unit="ratio"),
)

#: 元数据 id → 勾稽标识（spec d4-formula-second-tier：产出方 :mod:`d4_extra_checks`，页面权威见各模块 docstring）
CHECK_BINDINGS: dict[str, str] = {
    "d4-2.tb-check": "d4.tb_6001",
    "d4-3.tb-check": "d4.tb_6051",
    "d4-1.main-cross-validation": "d4.main-cross",
    "d4-1.other-cross-validation": "d4.other-cross",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_ROW = "明细逐行由页面现算；后端只存了明细合计的未审数与审计调整"
_DIFF = "差额由页面现算，后端没有存差额"
_ANALYSIS = "分析表由页面现算，后端没有存这些值"
_CHECK = "检查表由页面逐行现算，后端没有存汇总值"
_PRICE = "价格差异由页面逐行现算，异常标记回写在 D4-2 明细对应产品行上"
_CUSTOMER_PRICE = "价格差异由页面逐行现算，异常标记回写在 D4-9 重要客户结构对应客户行上"
_CUTOFF = "跨期判定由页面按截止日逐行现算；截止日不随底稿保存，后端不重算"
#: D4-17/18 专属：截止日改动即落库（spec d4-formula-second-tier R2），D4-36 是另一张表数据在 dict-store、维持原文
_CUTOFF_SAVED = "跨期判定由页面按截止日与凭证/发货日期现算；截止日已随底稿保存，跨期天数见值来源"
_NOTE = "附注金额由页面从试算表带入，附注取数结果见附注底稿"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "d4-1.audited-amount": "审定表各行由页面现算；后端只存了按明细聚合的派生行合计",
    "d4-1.grand-total-row": "合计由页面按两个小计相加；后端只存了按明细聚合的派生行合计",
    "d4-1.difference-row": _DIFF,
    "d4-1.change-rate": _PAGE,
    "d4-1.adjustment-totals-check": "与 D4-4 调整分录的核对由页面现算，后端没有存核对结果",
    "d4-2.audited-with-adj": _ROW,
    "d4-2.change-rate": "明细逐行由页面现算，后端没有存变动率",
    "d4-2.import-from-ledger": "点「从序时账导入」或统一刷新时写入明细各行，取数结果见明细表",
    "d4-3.audited-with-adj": _ROW,
    "d4-3.proportion": "明细逐行由页面现算，后端没有存占比",
    "d4-4.balanced": "借贷平衡由页面按调整分录现算，后端没有存结果",
    "d4-4.approved-adjustment-bringin": "带入结果写在 D4-2、D4-3 明细的审计调整列，见明细合计",
    "d4-7.margin-months": _ANALYSIS,
    "d4-8.gross-margin": _ANALYSIS,
    "d4-9.customer-proportion": _ANALYSIS,
    "d4-9.concentration-warning": _ANALYSIS,
    "d4-10.total-amount": "销售总额由页面从 D4-2 带入并随本表保存，后端没有单独记值来源",
    "d4-10.amount-ratio": _ANALYSIS,
    "d4-10.price-abnormal": _CUSTOMER_PRICE,
    "d4-11.import-products": "点「从 D4-2 导入产品」时由页面写入本表，结果见本表各行",
    "d4-11.price-abnormal": _PRICE,
    "d4-12.coverage-rate": _CHECK,
    "d4-15.consistency-rate": _CHECK,
    "d4-16.change-amount": _CHECK,
    "d4-17.is-cross-period-forward": _CUTOFF_SAVED,
    "d4-18.is-cross-period-backward": _CUTOFF_SAVED,
    "d4-21.price-diff-rate": _CHECK,
    "d4-21.related-proportion": _PAGE,
    "d4-23.parse-num": "页面录入时的数值解析，不单独出值",
    "d4-23.revenue-invoice-diff": _DIFF,
    "d4-29.related-count": _CHECK,
    "d4-29.completion-rate": _CHECK,
    "d4-30.interview-count": _CHECK,
    "d4-31.risk-findings": "红旗由页面按访谈记录现算，人工认定后才推送 A13，后端没有存这个值",
    "d4-32.anomaly-count": _CHECK,
    "d4-33.gross-margin-rate": _ANALYSIS,
    "d4-34.change-amount": _CHECK,
    "d4-35.anomaly-rate": _CHECK,
    "d4-35.coverage-rate": _CHECK,
    "d4-36.is-cross-period-forward": _CUTOFF,
    "note.revenue-disclosure": _NOTE,
    "note.cost-from-tb": _NOTE,
    "note.report-reconcile": "报表校对由页面按明细与试算表现算，后端没有存校对结果",
}

#: D4 登记（登记进 ``formula_subjects.SUBJECTS["D4"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
