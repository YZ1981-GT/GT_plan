"""D6 合同资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 1）。

类型与两个视图在 :mod:`formula_value_bindings`；登记进 ``formula_subjects.SUBJECTS["D6"].bindings`` 后懒加载
（D6 尚未登记时守卫直接传 :data:`SUBJECT_BINDINGS`）。

只登记值来源库**已有记录**的同口径绑定（键清单 ``tests/fixtures/value_source_keys/d6.txt``，共享库 D6 宿主底稿
wp 域值来源去重）。写入方：

* ``d6_linkage_parts.all_records``（经 ``class_value_sources``）：``D6-adj`` 审定表三区块各格、``D6-2-rows`` /
  ``D6-3-rows`` 明细合计与按合同类型 / 计提方式的 SUMIF；
* ``checklist_aggregates._aggregate_d6_ratio``：``D6-6-block1-rows`` / ``D6-6-block2-rows`` 三个方向的检查比例
  （权威实现 ``useD6Inspection.checkRatioSummary``，分母 = D6-2 借方发生 / 贷方发生 / 期末审定合计；分母 ≤ 0
  时写入方不记，页面显示 0）。

来源标签一律由写入方自拼（``labels_source=False``）。

**行键**：一、原值按 D6-2 合同类型分行（类型随明细增减，含调整带入时取的分录维度）⇒ 不能按固定行多段登记；
``D6-2-rows`` 下只有 ``block1-{类型}`` 分类行与 ``total``，前缀 ``block1-*`` 只数分类行。``D6-adj`` 的分类行与扣减 /
小计 / 合计行同在 ``block{n}-`` 前缀下，前缀通配会把后三类混进来 ⇒ 「原值从 D6-2 聚合」不绑（进 REALTIME）；
「审定数」覆盖审定表全部审定格（分类、扣减、小计、合计的审定都由同一个 未审 + 调整 + 重分类 得出），用 ``"*"``。
二、坏账准备只有单项 / 组合两种计提方式 ⇒ 固定行多段登记（某种方式没有行时该段无记录，页面也没有该行）。

**不绑**：``D6-adj`` 的 ``-aje`` / ``-rje`` 与 ``D6-2-rows`` / ``D6-3-rows`` 的 F / G / R / S（写入方不为 0 才写）；
``D6-2-rows`` / ``D6-3-rows`` 的 ``total:E`` 与 ``D6-3-rows`` 分类行（没有对应元数据条目）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_rollout_value_bindings`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D6"

#: 写入方条目（字面量同 ``d6_linkage_parts`` / ``d6_adjudication`` / ``checklist_aggregates``；本模块只依赖标准库，不 import）
ADJ_KEY = "D6-adj"
GROSS_DETAIL_KEY = "D6-2-rows"
PROVISION_DETAIL_KEY = "D6-3-rows"
_PERIOD_AUD = (("prior-aud", "期初审定"), ("current-aud", "期末审定"))
#: 二、坏账准备的计提方式（``d6_adjudication.PROVISION_LABELS``；明细里其余值一律记单项）
_PROVISION_ROWS = (("single", "按单项评估计提"), ("group", "按组合评估计提"))
#: 一、二区块合计行（合计 = 小计 − 列示于其他非流动资产的部分）
_BLOCK_TOTALS = (("block1", "原值合计"), ("block2", "坏账准备合计"))


def _periods(meta_id: str, row: str, label: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, ADJ_KEY, row, f, label=f"{label} · {period}", labels_source=False)
                 for f, period in _PERIOD_AUD)


BINDINGS: tuple[Binding, ...] = (
    # D6-1 一、原值期末未审：D6-2 按合同类型汇总的期末未审（审定表该格的派生值；逐行，只数分类行）
    Binding("d6-1.end-unadjusted", GROSS_DETAIL_KEY, "block1-*", "Q", labels_source=False),
    # D6-1 审定数：审定表全部审定格（分类 / 扣减 / 小计 / 合计，三区块；逐行）
    *(Binding("d6-1.audited", ADJ_KEY, "*", f, labels_source=False) for f, _period in _PERIOD_AUD),
    # D6-1 三、净值：后端只记净值合计（= 原值合计 − 坏账准备合计）；分类行净值不落库
    *_periods("d6-1.net-value-rows", "block3-total", "净值合计"),
    # D6-1 一、二区块合计（小计 − 列示于其他非流动资产的部分）
    *(b for block, label in _BLOCK_TOTALS for b in _periods("d6-1.block-total", f"{block}-total", label)),
    # D6-1 二、坏账准备按计提方式从 D6-3 聚合（固定两行）
    *(b for key, label in _PROVISION_ROWS for b in _periods("d6-1.impairment-aggregation", f"block2-{key}", label)),
    # D6-2 / D6-3 明细合计期末未审（明细有行时写入方总会写）
    Binding("d6-2.end-unadjusted-debit", GROSS_DETAIL_KEY, "total", "Q", labels_source=False),
    Binding("d6-3.impairment-end-unadjusted", PROVISION_DETAIL_KEY, "total", "Q", labels_source=False),
    # D6-6 检查比例（比率；分母 ≤ 0 的方向写入方不记）
    Binding("d6-6.check-ratio-debit", "D6-6-block1-rows", AGGREGATE_ROW, "ratio_本期借方", labels_source=False,
            unit="ratio"),
    Binding("d6-6.check-ratio-credit", "D6-6-block1-rows", AGGREGATE_ROW, "ratio_本期贷方", labels_source=False,
            unit="ratio"),
    Binding("d6-6.check-ratio-post", "D6-6-block2-rows", AGGREGATE_ROW, "ratio_期后结转", labels_source=False,
            unit="ratio"),
)

#: 元数据 id → 勾稽标识（D6 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

_PAGE = "页面打开时按审定数现算，后端没有存这个值"
_DIFF = "差额由页面现算，后端没有存差额"
_DETAIL = "明细逐行现算；后端只存期初、期末未审合计"
_CHECK = "检查表由页面逐行现算，后端没有存这些值"
_ECL = "减值测算表由页面逐行现算，后端没有存这些值"
_NOTE = "，附注取数结果见附注底稿"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "d6-1.change-rate": _PAGE,
    "d6-1.change-amount": _PAGE,
    "d6-1.original-value-aggregation": "合同类型随明细增减，没有固定行可以单列；各类型原值审定数在 D6-1 审定表的数据链路里逐格可查",
    "d6-1.approved-adjustment-bringin": "统一刷新时由后端把已审批调整带入 D6-2、D6-3 明细行，没有单独的值；带入结果见明细行的调整列",
    "d6-1.net-value-validation": _DIFF,
    "d6-1.trial-balance-diff": "差额由页面现算；后端没有存试算平衡表数与差额",
    "d6-2.end-audited": _DETAIL,
    "d6-3.end-audited": _DETAIL,
    "d6-3.reconciliation": _DIFF,
    "d6-4.balanced": "借贷平衡由页面按调整分录现算，后端没有存结果",
    "d6-5.related-party-end-balance": _CHECK,
    "d6-5.book-value": _CHECK,
    "d6-6.sample-progress": "抽样进度由页面按已抽样本现算，后端没有存这个值",
    "d6-8.expected-provision": _ECL,
    "d6-8.ecl-difference": _ECL,
    "d6-8.ecl-reference-values": _ECL,
    "d6-8.ecl-vs-impairment-diff": _DIFF,
    "d6-9.reversal-total": _CHECK,
    "d6-9.writeoff-total": _CHECK,
    "d6-9.reversal-cross-check": "与 D6-3 的勾稽由页面现算，后端没有存结果",
    "d6-9.writeoff-cross-check": "与 D6-3 的勾稽由页面现算，后端没有存结果",
    "note.adjudication-for-disclosure": f"附注金额由页面从审定表带入{_NOTE}",
    "note.percentage": "比例由页面按附注金额现算，后端没有存这个值",
    "note.ecl-for-disclosure": f"附注减值金额由页面从减值测算表带入{_NOTE}",
    "note.impairment-changes-for-disclosure": f"附注减值变动由页面从 D6-3 带入{_NOTE}",
    "note.listed-groups-push": "统一刷新时由后端推送写入附注按组合明细的期末段，结果见附注底稿",
}

#: D6 登记（登记进 ``formula_subjects.SUBJECTS["D6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
