"""D5 应收款项融资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout）。

经 ``formula_subjects.SUBJECTS["D5"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-16 现扫共享库 D5 底稿的 wp 域值来源，键清单钉在
``tests/fixtures/value_source_keys/d5.txt``）。写入方：``d5_linkage_parts.all_records``（经 ``class_value_sources``：
``D5-adj`` 审定表各行 / 小计 / 公允价值合计 + ``_change_records`` 变动额 / 变动率，``D5-2-rows`` 明细合计与
按类别 SUMIF；另 ``row_value_records`` 写 ``D5-2-rows:{rowId}`` 逐行的期初审定 / 期末余额 / 期末审定）与
``checklist_value_sources``（``D5-4-rows`` 逐行剩余天数 / 贴现利息 / 公允价值 + 伴生 ``checklist_d5_details``
公允价值合计聚合，权威实现 ``useD5FormulaEngine``，天数同取 ceil、利息同除 365）。
来源标签一律由写入方自拼（``labels_source=False``）。

**不绑**：``D5-adj`` 的 ``-aje`` / ``-rje`` 与 ``D5-2-rows`` 按类别的 F / G / R / S（写入方不为 0 才写，固定段会时有时无）；
``D5-adj`` 各行 ``-unadj``（只是未审分量，没有对应元数据条目）。

勾稽（2026-12-16 P1a + 批 3）：``d5-1.trial-balance-diff`` / ``d5-3.check-balance`` / ``d5-4.oci-diff`` /
``d5-4.rate-reasonability`` 由 ``d5_extra_checks.subject_checks``
产出（进推送运行记录 ``detail.checks``、公式中心显示 ok / diff），不再登记 REALTIME。

``note.adjudication-for-disclosure`` 与 D7 不同：D5 附注页分项目列示逐格取 D5-1 审定表模型（``adjudicationForDisclosure``），
与 ``D5-adj`` 五行审定数同一份模型 ⇒ 登记绑定（D7 同名条目在 REALTIME）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D5"

#: 写入方条目（字面量同 ``d5_adjudication`` / ``d5_linkage_parts`` / ``checklist_value_sources``；本模块只依赖标准库，不 import）
ADJ_KEY = "D5-adj"
DETAIL_KEY = "D5-2-rows"
FAIR_VALUE_KEY = "D5-4-rows"
#: D5-1 按类别固定行（``d5_adjudication.CATEGORY_ROWS``，顺序即模板）
_CATEGORY_ROWS = (("notes-receivable", "应收票据"), ("accounts-receivable", "应收账款"))
_OCI = ("oci-change", "减：其他综合收益-公允价值变动")
_SUBTOTAL = ("subtotal", "小计")
_FV_TOTAL = ("fv-total", "应收款项融资公允价值合计")
_PERIOD_AUD = (("prior-aud", "期初审定"), ("current-aud", "期末审定"))
#: 明细合计与按类别 SUMIF 里写入方总会写的两列（E 期初未审 / Q 期末未审）
_DETAIL_ALWAYS = (("E", "期初未审"), ("Q", "期末未审"))


def _period_parts(meta_id: str, rows: tuple[tuple[str, str], ...]) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, ADJ_KEY, key, f, label=f"{label} · {period}", labels_source=False)
                 for key, label in rows for f, period in _PERIOD_AUD)


def _period_only(meta_id: str, row: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, ADJ_KEY, row, f, label=period, labels_source=False) for f, period in _PERIOD_AUD)


BINDINGS: tuple[Binding, ...] = (
    # D5-1 审定表：按类别两行与「减：其他综合收益-公允价值变动」行期初 / 期末审定（审定 = 未审 + 调整 + 重分类）
    *_period_parts("d5-1.audited", (*_CATEGORY_ROWS, _OCI)),
    # D5-1 变动额 / 变动率（任务 2A）：写入方 d5_linkage_parts._change_records 逐行记（变动率期初 0 算不出不记）
    *(Binding("d5-1.change-amount", ADJ_KEY, "*", "change", labels_source=False),),
    *(Binding("d5-1.change-rate", ADJ_KEY, "*", "change-rate", labels_source=False, unit="ratio"),),
    # D5-1 按类别从 D5-2 聚合：同一批审定表记录（写入方同源，与 D7「按性质从 D7-2 聚合」同做法）
    *_period_parts("d5-1.category-aggregation", _CATEGORY_ROWS),
    # D5-1 其他综合收益-公允价值变动（页面取该行审定数；D5-4 有行时期末未审 = 小计期末审定 − 公允价值合计）
    *_period_only("d5-1.oci-change", _OCI[0]),
    # D5-1 公允价值合计 = 小计 − 其他综合收益变动（期初 / 期末审定）
    *_period_only("d5-1.fair-value-total", _FV_TOTAL[0]),
    # D5-2 明细合计期末未审（写入方总会写）
    Binding("d5-2.end-unadjusted", DETAIL_KEY, "total", "Q", labels_source=False),
    # D5-2 明细合计与按类别小计：期初未审 / 期末未审（类别 = 明细「类别」列，与页面小计同一筛选）
    *(Binding("d5-2.total", DETAIL_KEY, row, f, label=f"{label} · {name}", labels_source=False)
      for row, label in (("total", "合计"), *_CATEGORY_ROWS) for f, name in _DETAIL_ALWAYS),
    # D5-2 明细逐行（写入方 d5_linkage_parts.row_value_records，值即 recalc_row 的 H / J / T 三列）
    Binding("d5-2.audited-amount", DETAIL_KEY, EACH_ROW, "priorAudited", labels_source=False),
    Binding("d5-2.end-balance", DETAIL_KEY, EACH_ROW, "endBalance", labels_source=False),
    Binding("d5-2.end-audited", DETAIL_KEY, EACH_ROW, "endAudited", labels_source=False),
    # D5-4 公允价值测算（逐行）
    Binding("d5-4.remaining-days", FAIR_VALUE_KEY, EACH_ROW, "remainingDays", labels_source=False),
    Binding("d5-4.discount-interest", FAIR_VALUE_KEY, EACH_ROW, "discountInterest", labels_source=False),
    Binding("d5-4.fair-value", FAIR_VALUE_KEY, EACH_ROW, "fairValue", labels_source=False),
    # D5-4 公允价值合计（任务 2A）：checklist_d5_details 聚合 = Σ 各行 fairValue（页面 totalRow 同式）
    Binding("d5-4.fair-value-total", FAIR_VALUE_KEY, AGGREGATE_ROW, "fairValue", labels_source=False),
    # 附注分项目列示：应收票据 / 应收账款 / 小计 / 其他综合收益变动 / 公允价值合计，逐格取 D5-1 审定数
    *_period_parts("note.adjudication-for-disclosure", (*_CATEGORY_ROWS, _SUBTOTAL, _OCI, _FV_TOTAL)),
)

#: 元数据 id → 勾稽标识（``d5_extra_checks.CHECK_*``，守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    "d5-1.trial-balance-diff": "d5.tb_diff",
    "d5-3.check-balance": "d5.check_balance",
    "d5-4.oci-diff": "d5.oci_diff",
    "d5-4.rate-reasonability": "d5.rate_reasonability",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（D5 守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "d5-3.approved-adjustment-bringin": "统一刷新时后端把已审批调整按往来单位带入 D5-2 明细，带入结果记在明细行的期末账项调整、"
                                        "重分类调整里，公式中心不单独显示带入金额",
    "note.impairment-end": "减值准备变动表由页面逐行现算，后端没有存这个值",
}

#: D5 登记（``formula_subjects.SUBJECTS["D5"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
