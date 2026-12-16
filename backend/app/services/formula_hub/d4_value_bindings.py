"""D4 营业收入：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 1）。

经 ``formula_subjects.SUBJECTS["D4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（键清单 ``tests/fixtures/value_source_keys/d4.txt``，共享库 D4 宿主底稿的 wp 域值来源去重）。
写入方：

* ``d4_value_sources``（统一刷新时按 ``d4_adjudication`` 口径记）：``D4-adj`` 审定表派生行合计（主营 / 其他业务 × 本期 / 上期 ×
  未审 / 审计调整 / 审定）、``D4-2-rows`` / ``D4-3-rows`` 明细合计（``total``，有明细就四个字段都写）；
* ``checklist_aggregates._aggregate_d4_walkthrough``（``D4-14-transactions`` 聚合，权威实现 ``useD4WalkthroughTest``）：
  检查金额合计恒写，检查比例（分母 ≤ 0 不记）、异常率（有事项才记）、抽样进度（未设目标样本量不记）；
* ``checklist_value_sources._compute_d4_discount_rate``（``D4-19-rows`` 逐行折扣比例，与 ``calcDiscountRate`` 同口径、恒写）；
* ``checklist_aggregates._aggregate_d4_adjustment_balance``（``D4-4-rows`` 聚合，权威实现 ``useD4Adjustment``）：
  借方 / 贷方 / 差额合计与 ``isBalanced``（|差额| < 0.005，严格小于、与 D7-3 的 ≤0.01 不同），有行就四条都写。

来源标签一律由写入方自拼（``labels_source=False``）。

**不绑**：``D4-2-rows`` / ``D4-3-rows`` 的 ``group-{序号}``（写入方金额为 0 不写，按产品 / 项目的段时有时无）。

任务 2（spec d4-value-coverage-and-gate-closure）后：批 A/B/C + 附注的 34 条全部转正，写入方见
:mod:`d4_row_values`（检查表层伴生模块）；REALTIME 只剩 10 条（审定表页内派生 3 + 带入/导入 3 +
D4-31 红旗 / D4-36 另一张表 / D4-23 解析不出值）。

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
ADJUSTMENT_KEY = "D4-4-rows"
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
    # D4-4 调整分录借贷平衡（checklist_aggregates，与 useD4Adjustment 同口径：|差额| < 0.005 为平衡）
    *(Binding("d4-4.balanced", ADJUSTMENT_KEY, AGGREGATE_ROW, f, label=label, labels_source=False, unit=unit)
      for f, label, unit in (("debitTotal", "借方合计", None), ("creditTotal", "贷方合计", None),
                             ("balanceDiff", "借贷差额", None), ("isBalanced", "借贷是否平衡", "bool"))),
    # ── spec d4-value-coverage-and-gate-closure 任务 2（写入方 d4_row_values，键字面量同源） ──
    # 批 A：D4-2 / D4-3 明细逐行审定与变动率（变动率小数比率）+ D4-3 行占比（百分比数值）
    *(Binding(meta_id, item, EACH_ROW, f, labels_source=False, unit=unit)
      for meta_id, item in (("d4-2.audited-with-adj", MAIN_DETAIL_KEY), ("d4-3.audited-with-adj", OTHER_DETAIL_KEY))
      for f, unit in (("auditedWithAdj", None), ("priorAudited", None), ("auditedChangeRate", "ratio"))),
    # d4-2.change-rate：同一 auditedChangeRate 字段（D4-2 的审定变动率），与 audited-with-adj 共键
    Binding("d4-2.change-rate", MAIN_DETAIL_KEY, EACH_ROW, "auditedChangeRate", labels_source=False, unit="ratio"),
    Binding("d4-3.proportion", OTHER_DETAIL_KEY, EACH_ROW, "proportion", labels_source=False, unit="ratio"),
    # 批 B：分析表（字段按 d4_row_values 落的 field 前缀族登记；EACH_ROW 里 row_id = '_aggregate' 或产品行 id）
    # 批 B：分析表（一条元数据多字段多 Binding 的形态同 _adj_parts 先例）
    Binding("d4-7.margin-months", "D4-7-monthly", EACH_ROW, "marginMonths", labels_source=False, unit="ratio",
            label="月度毛利率"),
    *(Binding("d4-7.margin-months", "D4-7-monthly", AGGREGATE_ROW, f, labels_source=False, unit="ratio", label=label)
      for f, label in (("marginTotal", "全年毛利率"), ("marginPrior", "上期毛利率"))),
    Binding("d4-8.gross-margin", "D4-8-products", EACH_ROW, "grossMargin", labels_source=False, unit="ratio"),
    Binding("d4-9.customer-proportion", "D4-9-data", AGGREGATE_ROW, "customerProportion", labels_source=False, unit="ratio"),
    Binding("d4-10.amount-ratio", "D4-10-data", AGGREGATE_ROW, "customerProportion", labels_source=False, unit="ratio"),
    Binding("d4-33.gross-margin-rate", "D4-33-data", AGGREGATE_ROW, "grossMarginRate", labels_source=False, unit="ratio"),
    # 批 C：检查表
    Binding("d4-12.coverage-rate", "D4-12-contracts-v2", AGGREGATE_ROW, "coverageRate", labels_source=False, unit="ratio"),
    Binding("d4-15.consistency-rate", "D4-15-items", AGGREGATE_ROW, "consistencyRate", labels_source=False, unit="ratio"),
    *(Binding("d4-16.change-amount", "D4-16-rows", AGGREGATE_ROW, f, labels_source=False)
      for f in ("portsDiffTotal", "taxDiffTotal")),
    Binding("d4-17.is-cross-period-forward", "D4-17-rows", EACH_ROW, "isCutoff", labels_source=False, unit="bool"),
    Binding("d4-18.is-cross-period-backward", "D4-18-rows", EACH_ROW, "isCutoff", labels_source=False, unit="bool"),
    Binding("d4-21.price-diff-rate", "D4-21-rows", EACH_ROW, "priceDiffRate", labels_source=False, unit="ratio"),
    Binding("d4-21.related-proportion", "D4-21-rows", AGGREGATE_ROW, "relatedProportion", labels_source=False, unit="ratio"),
    Binding("d4-23.revenue-invoice-diff", "D4-23-rows", EACH_ROW, "diff", labels_source=False),
    *(Binding("d4-23.revenue-invoice-diff", "D4-23-rows", AGGREGATE_ROW, f, labels_source=False)
      for f in ("revenueTotal", "invoiceTotal", "diff", "diffCount")),
    Binding("d4-29.related-count", "D4-29-customers", AGGREGATE_ROW, "relatedCount", labels_source=False, unit="count"),
    Binding("d4-29.completion-rate", "D4-29-customers", AGGREGATE_ROW, "completionRate", labels_source=False, unit="ratio"),
    Binding("d4-30.interview-count", "D4-30-customers", AGGREGATE_ROW, "interviewCount", labels_source=False, unit="count"),
    Binding("d4-32.anomaly-count", "D4-32-groups", AGGREGATE_ROW, "anomalyCount", labels_source=False, unit="count"),
    *(Binding("d4-34.change-amount", "D4-34-data", AGGREGATE_ROW, f, labels_source=False)
      for f in ("rentalsExpected", "rentalsActual", "rentalsDiff", "consultsExpected", "consultsActual", "consultsDiff")),
    Binding("d4-35.anomaly-rate", "D4-35-data", AGGREGATE_ROW, "anomalyRate", labels_source=False, unit="ratio"),
    Binding("d4-35.coverage-rate", "D4-35-data", AGGREGATE_ROW, "coverageRate", labels_source=False, unit="ratio"),
    # 附注 2 条（缓存条目 D4-disc-*-tb-balances）
    Binding("note.revenue-disclosure", "D4-disc-listed-tb-balances", AGGREGATE_ROW, "revenueDisclosure", labels_source=False),
    Binding("note.cost-from-tb", "D4-disc-listed-tb-balances", AGGREGATE_ROW, "costFromTb", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec d4-formula-second-tier：产出方 :mod:`d4_extra_checks`，页面权威见各模块 docstring）
CHECK_BINDINGS: dict[str, str] = {
    "d4-2.tb-check": "d4.tb_6001",
    "d4-3.tb-check": "d4.tb_6051",
    "d4-1.main-cross-validation": "d4.main-cross",
    "d4-1.other-cross-validation": "d4.other-cross",
    # spec d4-value-coverage-and-gate-closure 批 D（threshold / 勾稽型转正，均 warn=False）
    # grandTotalRow.currentAudited − TB(6001+6051)：difference-row 语义（与 differenceRow 同源，一条覆盖两个 id）
    "d4-1.difference-row": "d4-1.grand-total",
    # adjustmentTotalsValidation：D4-1 手工行 AJE+RJE vs D4-4 分录贷−借（按科目分拆）
    "d4-1.adjustment-totals-check": "d4-1.adj-vs-entries",
    # concentrationWarning：前 5 客户 ÷ 本期销售总额 > 50%
    "d4-9.concentration-warning": "d4-9.concentration",
    # abnormalCustomers：|单价−均价/市价| > 20% 按客户归并
    "d4-10.price-abnormal": "d4-10.customer-price-abnormal",
    # abnormalProducts：|单价−定价/市价| > 10% 按品种归并
    "d4-11.price-abnormal": "d4-11.product-price-abnormal",
    # reportReconcile：明细审定合计 − 披露表 TB 缓存收入合计
    "note.report-reconcile": "note.report-reconcile",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_ROW = "明细逐行由页面现算；后端只存了明细合计的未审数与审计调整"
_CUTOFF = "跨期判定由页面按截止日逐行现算；截止日不随底稿保存，后端不重算"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）。
#: 任务 2 转正后只剩 4 条：D4-10 销售总额带入（值随 D4-10-data.totalAmount 落库但无派生计算条目）、
#: D4-31 红旗（人工认定才推 A13）、D4-36 截止测试（数据在 dict-store、另一张表）、D4-23 数值解析（不出值）。
REALTIME: dict[str, str] = {
    "d4-1.audited-amount": "审定表各行由页面现算；后端只存了按明细聚合的派生行合计",
    "d4-1.grand-total-row": "合计由页面按两个小计相加；合计与试算表的核对见勾稽「审定合计与试算表核对」",
    "d4-1.change-rate": _PAGE,
    "d4-4.approved-adjustment-bringin": "带入结果写在 D4-2、D4-3 明细的审计调整列，见明细合计",
    "d4-10.total-amount": "销售总额由页面从 D4-2 带入并随本表保存，后端没有单独记值来源",
    "d4-11.import-products": "点「从 D4-2 导入产品」时由页面写入本表，结果见本表各行",
    "d4-2.import-from-ledger": "点「从序时账导入」或统一刷新时写入明细各行，取数结果见明细表",
    "d4-23.parse-num": "页面录入时的数值解析，不单独出值",
    "d4-31.risk-findings": "红旗由页面按访谈记录现算，人工认定后才推送 A13，后端没有存这个值",
    "d4-36.is-cross-period-forward": _CUTOFF,
}

#: D4 登记（登记进 ``formula_subjects.SUBJECTS["D4"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
