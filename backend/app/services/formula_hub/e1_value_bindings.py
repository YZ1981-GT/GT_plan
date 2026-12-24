"""E1 货币资金：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

经 ``formula_subjects.SUBJECTS["E1"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 E1 的 wp 域值来源：**3 条**（键清单钉在
``tests/fixtures/value_source_keys/e1.txt``），全部来自 ``checklist_value_sources._compute_e1_cash_detail``
（统一刷新 / 保存挂钩 ``linkage_e1`` 写入 ``E1-cash-detail-rows`` 固定行 ``fixed-rmb`` 的
``endingFc`` / ``endingRmb`` / ``auditedRmb``，权威实现 = ``useE1CashDetail.recalcRow``，与元数据同口径；
compute 输出只跳过非有限值 ⇒ 三个字段没有「为 0 不写」的条件，均可绑）。

写入方还有 ``_compute_e1_reconciliation``（``E1-reconciliation-rows`` 的 ``reconciledBook`` / ``reconciledStatement`` /
``diff``），但共享库尚无该键记录 ⇒ E1-6 三条先登记 REALTIME，库里出现记录后照 D5 ``d5-4.*`` 的做法改绑逐行键。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import (
    AGGREGATE_ROW,
    EACH_ROW,
    Binding,
    SubjectBindings,
)

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "E1"

#: 写入方条目（字面量同 ``checklist_value_sources.SPECS["E1"]``；本模块只依赖标准库，不 import）
CASH_KEY = "E1-cash-detail-rows"
#: E1-1 审定表行值条目（写入方 ``e1_adjudication_values.adjudication_records``，2026-12-22）
ADJ_KEY = "E1-adj-rows"
#: E1-3 银行存款明细行值条目（写入方 ``e1_bank_values.bank_detail_records``，2026-12-24；字面量同页面持久化键）
BANK_KEY = "E1-bank-detail-rows"

#: E1-1 审定表「有真实数据」的行（真库 8 个项目现扫：这 5 行 + 合计行每个项目都有，
#: ``digital`` / ``accrued_*`` / ``overseas`` 真库 0 项目有值 ⇒ 不登记，相关 id 留 REALTIME）。
#: 字面量同 ``e1_adjudication_values.ROW_MATRIX``；本模块只依赖标准库，不 import。
_ADJ_ROWS: tuple[tuple[str, str], ...] = (
    ("cash", "库存现金"),
    ("bank_principal", "银行存款（本金）"),
    ("finance_co", "其中：存放财务公司款项"),
    ("bank_institution", "银行机构存款"),
    ("other_mf", "其他货币资金（本金）"),
)


def _adj_column(meta_id: str, field: str, *, unit: str | None = None,
                rows: tuple[tuple[str, str], ...] = _ADJ_ROWS) -> tuple[Binding, ...]:
    """审定表的「列公式」逐行登记（同 D7 ``_period_parts`` 做法）。

    ``Binding.row`` 是单值，而 ``e1-1.*`` 多数是整列公式 ⇒ 按行矩阵逐行登记并带中文标签；
    不用 ``EACH_ROW`` 通配，因为 E1-1 的行集合是代码写死的固定矩阵（不随项目变）。
    """
    return tuple(Binding(meta_id, ADJ_KEY, key, field, label=name, labels_source=False, unit=unit)
                 for key, name in rows)


BINDINGS: tuple[Binding, ...] = (
    # E1-2 期末余额（原币）：固定行「人民币」逐行重算值（写入方 = calcCashBalance 同口径）
    Binding("e1-2.cash-balance", CASH_KEY, "fixed-rmb", "endingFc", labels_source=False),
    # E1-2 期末折算人民币：固定行重算值（写入方 = endingFc × 汇率，与 calcFxConvert 同口径）
    Binding("e1-2.fx-convert", CASH_KEY, "fixed-rmb", "endingRmb", labels_source=False),
    # E1-2 期末审定数（人民币）：固定行重算值（写入方 = 折算 + 调整×汇率，与 recalcRow 同口径）
    Binding("e1-2.audited-rmb", CASH_KEY, "fixed-rmb", "auditedRmb", labels_source=False),
    # ── E1-1 审定表（spec e1-value-coverage-and-crosscheck R3；写入方 e1_adjudication_values）──
    # 跨表取数：各行期末未审数来自对应明细表合计（口径 = buildRow 的 switch 分支）
    *_adj_column("e1-1.cash-from-detail", "endingUnadjusted", rows=(("cash", "库存现金"),)),
    *_adj_column("e1-1.bank-from-detail", "endingUnadjusted",
                 rows=(("bank_principal", "银行存款（本金）"),)),
    *_adj_column("e1-1.other-mf-from-detail", "endingUnadjusted",
                 rows=(("other_mf", "其他货币资金（本金）"),)),
    # 账项调整 = E1-5 按项目归集 + 调整分录大厅已确认（e1AdjustmentFor，相加不替换）
    *_adj_column("e1-1.adjustment-from-detail", "endingAdjustment"),
    # 审定数 = 未审数 + 账项调整（calcAudited）
    *_adj_column("e1-1.opening-audited", "openingAudited"),
    *_adj_column("e1-1.closing-audited", "endingAudited"),
    # 变动额 / 变动率（calcChange / calcChangeRate；E1 的变动率是比率不乘 100）
    *_adj_column("e1-1.change-amount", "changeAmount"),
    *_adj_column("e1-1.change-rate", "changeRate", unit="ratio"),
    # 合计行（totalRow：只汇总五个可加项，「其中」子项不计入）
    Binding("e1-1.total", ADJ_KEY, "total", "endingAudited", label="期末审定数", labels_source=False),
    # ── E1-3 银行存款明细（spec e1-value-coverage-and-crosscheck R2；写入方 e1_bank_values，recalcRow 同口径）──
    # 逐行：行 id 随项目变（账户级种子 / 手工增行）⇒ 逐行通配 EACH_ROW（同 D5-4 / D7-2 明细）
    Binding("e1-3.ending-balance", BANK_KEY, EACH_ROW, "ending", labels_source=False),
    # 期末原币 × 期末汇率：只有多币种版的原币权威行有（只有本位币列的行页面不折算）
    Binding("e1-3.fx-convert", BANK_KEY, EACH_ROW, "endingRmb", labels_source=False),
    Binding("e1-3.audited", BANK_KEY, EACH_ROW, "audited", labels_source=False),
    # 两个跨表合计（crossSheetValues；与推送写进 E1-1 取数键的值出自同一个函数 e1_calc.bank_group_totals）
    Binding("e1-3.principal-total", BANK_KEY, AGGREGATE_ROW, "principalTotal", labels_source=False),
    Binding("e1-3.other-total", BANK_KEY, AGGREGATE_ROW, "otherTotal", labels_source=False),
)

#: 元数据 id → 勾稽标识（e1_extra_checks 产出，与页面同口径；2026-12-17 补第二档）
CHECK_BINDINGS: dict[str, str] = {
    "e1-1.tb-check": "e1.tb_diff",
    "e1-5.is-balanced": "e1.check_balance",
    "e1-6.diff": "e1.reconciliation_diff",
    "e1-6.statement-cross-check": "e1.statement_cross_check",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_DIFF = "差额由页面现算，后端没有存差额"
_ANALYSIS = "分析表由页面按录入数据现算，后端没有存这些值"
_CHECK = "核对结果由页面双向比对现算，后端没有存结果"
_HINT = "提示由页面按当前数据现算，后端没有存结果"
_RECON = "余额调节表逐账户由页面现算，后端暂不显示调节后余额"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # ── E1-1 审定表：9 条已转值绑定（见 BINDINGS，spec e1-value-coverage-and-crosscheck）──
    # 只剩两条真库无数据的跨表取数（宁缺勿造：写入方按行级跳过，没有该明细表就不记这一行）
    "e1-1.digital-from-detail": "本项目没有数字货币明细表数据，取不到期末未审数",
    "e1-1.accrued-interest-from-detail": "本项目没有应计利息测算表数据，取不到分项汇总",
    # e1-1.tb-check 已转后端勾稽 e1.tb_diff（e1_extra_checks，2026-12-17）
    # E1-3 银行存款明细：期末余额 / 折算 / 审定数 / 两个合计五条已转值绑定（见 BINDINGS，2026-12-24），
    # 剩下两条差额仍由页面现算
    "e1-3.statement-diff": _DIFF,
    "e1-3.confirmation-diff": _DIFF,
    # E1-4 数字货币明细
    "e1-4.cash-balance": "数量链式计算由页面逐行现算，后端没有存数字货币明细",
    "e1-4.fx-convert": "本位币折算由页面逐行现算，后端没有存数字货币明细",
    "e1-4.digital-total": _TOTAL,
    # E1-5 调整分录
    # e1-5.is-balanced 已转后端勾稽 e1.check_balance（e1_extra_checks，2026-12-17）
    "e1-5.by-item": "调整归集由页面按项目现算后回写审定表，后端没有存归集结果",
    # E1-2 现金合计（页面按各币种现算；后端另存审定表取数用的合计，值来源库没有该记录）
    "e1-2.cash-total": "现金合计由页面按各币种现算，后端没有存这个合计",
    # E1-6 银行存款余额调节
    "e1-6.use-e1-reconciliation": _RECON,
    "e1-6.use-e1-reconciliation-2": _RECON,
    # e1-6.diff / e1-6.statement-cross-check 已转后端勾稽（e1_extra_checks，2026-12-17）
    # E1-7 / E1-8 库存现金盘点
    "e1-7.count-diff": "盘点差异由页面现算，后端没有存盘点表数据",
    "e1-8.count-diff": "盘点差异由页面现算，后端没有存盘点表数据",
    "e1-8.fx-convert": "折算由页面现算，后端没有存盘点表数据",
    # E1-10 账户清单核对
    "e1-10.completeness-check": _CHECK,
    "e1-10.suspected-off-book": _HINT,
    # E1-14 货币资金分析表
    "e1-14.ending-from-adjudication": "期末数由页面跨表取自审定表科目合计，后端没有存分析表这个值",
    "e1-14.change": _ANALYSIS,
    "e1-14.change-rate": _ANALYSIS,
    "e1-14.ratio-bank-asset": _ANALYSIS,
    "e1-14.ratio-term-bank": _ANALYSIS,
    "e1-14.ratio-term-cd-bank": _ANALYSIS,
    "e1-14.ratio-restricted-cash": _ANALYSIS,
    "e1-14.ratio-finance-cash": _ANALYSIS,
    "e1-14.ratio-cash-loan": _ANALYSIS,
    "e1-14.ratio-bank-cash": _ANALYSIS,
    # E1-15 利息收入月度分析
    "e1-15.monthly-interest": "逐月测算利息由页面现算，后端没有存测算结果",
    "e1-15.interest-diff": _DIFF,
    "e1-15.structure-change": _ANALYSIS,
    # E1-20 应计利息测算
    "e1-20.days": "计息天数由页面按起息日与截止日现算，后端没有存测算结果",
    "e1-20.accrued-interest": "应计利息由页面逐行现算，后端没有存测算结果",
    "e1-20.fx-convert": "折算由页面逐行现算，后端没有存测算结果",
    "e1-20.category-totals": "分项汇总由页面现算后供审定表取数，后端没有存汇总结果",
    # E1-21 / E1-22 截止测试
    "e1-21.determine-cutoff": "跨期判定由页面按凭证日期与资产负债表日现算，后端没有存判定结果",
    "e1-22.determine-cutoff": "跨期判定由页面按凭证日期与资产负债表日现算，后端没有存判定结果",
}

#: E1 登记（登记进 ``formula_subjects.SUBJECTS["E1"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)