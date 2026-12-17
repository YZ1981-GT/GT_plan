"""D7 合同负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 1）。

经 ``formula_subjects.SUBJECTS["D7"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-16 现扫共享库 D7 宿主底稿 bc8a0162 的 wp 域值来源，键清单钉在
``tests/formula_hub/test_d7_value_bindings.py``）。写入方：``d7_value_sources``（``D7-adj`` 审定表 /
``D7-2-rows`` 明细，经 ``class_value_sources``）与 ``checklist_aggregates``（``D7-3-rows`` 借贷平衡、
``D7-7-period-rows`` 凭证异常率，权威实现分别是 ``useD7Adjustment`` / ``useD7VoucherCheck``，两区合并同口径）。
来源标签一律由写入方自拼（``labels_source=False``）。

**不绑**：``D7-adj`` 的 ``-aje`` / ``-rje``（写入方不为 0 才写，固定段会时有时无）；
``D7-4-*-total``（只是分拆差异右侧的试算表数，后端没有差额）。
``D7-2-rows`` 的 F / G / R / S 明细列与派生列「期末未审」（``d7-2.end-unadjusted`` 已绑合计行 ``total`` 的 Q；
逐行的期末未审没有独立元数据 id ⇒ 不建键）；逐行三值键只记有元数据承接的两列（期初审定 / 期末余额）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D7"

#: 写入方条目（字面量同 ``d7_value_sources`` / ``checklist_aggregates``；本模块只依赖标准库，不 import）
ADJ_KEY = "D7-adj"
DETAIL_KEY = "D7-2-rows"
#: D7-adj 按款项性质固定行（``d7_adjudication.NATURE_ROWS``，顺序即模板 R8→R13）
_NATURE_ROWS = (("revenue", "预收货款"), ("development", "开发项目预收款"), ("engineering", "预收工程款"),
                ("other", "其他"))
_DEDUCTION = ("non-current-deduction", "减：计入其他非流动负债的合同负债")
_PERIOD_AUD = (("prior-aud", "期初审定"), ("current-aud", "期末审定"))


def _period_parts(meta_id: str, rows: tuple[tuple[str, str], ...]) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, ADJ_KEY, f"nature-{key}", f, label=f"{label} · {period}", labels_source=False)
                 for key, label in rows for f, period in _PERIOD_AUD)


BINDINGS: tuple[Binding, ...] = (
    # D7-1 审定表：按性质各行（含扣减行）期初 / 期末审定
    *_period_parts("d7-1.audited", (*_NATURE_ROWS, _DEDUCTION)),
    # D7-1 小计 / 合同负债合计（期初 / 期末审定）
    *(Binding("d7-1.subtotal", ADJ_KEY, "nature-subtotal", f, label=period, labels_source=False)
      for f, period in _PERIOD_AUD),
    *(Binding("d7-1.contract-liability-total", ADJ_KEY, "nature-total", f, label=period, labels_source=False)
      for f, period in _PERIOD_AUD),
    # D7-1 按性质从 D7-2 聚合：同一批审定表记录（写入方同源，与 D3「按性质从 D3-2 聚合」同做法）
    *_period_parts("d7-1.aggregate-by-nature", _NATURE_ROWS),
    # D7-1 按账龄从 D7-2 聚合：明细按项目账龄段汇总（逐行；行 key 随项目账龄段配置变 ⇒ 前缀通配）
    *(Binding("d7-1.aggregate-aging-by-keys", DETAIL_KEY, "aging-*", f, labels_source=False)
      for f in ("agingAudited", "agingPrior")),
    # D7-2 明细合计期末未审（写入方总会写）
    Binding("d7-2.end-unadjusted", DETAIL_KEY, "total", "Q", labels_source=False),
    # D7-2 明细逐行（任务 4：写入方 d7_value_sources.row_value_records，值即 recalc_row 同式现算的
    # 期初审定 / 期末余额两列——期末余额是贷方科目口径「期初未审 + 贷方发生 − 借方发生」）
    Binding("d7-2.audited-amount", DETAIL_KEY, EACH_ROW, "priorAudited", labels_source=False),
    Binding("d7-2.credit-end-balance", DETAIL_KEY, EACH_ROW, "endBalance", labels_source=False),
    # D7-3 调整分录借贷平衡（checklist_aggregates，与 useD7Adjustment 同口径：|差额| ≤ 0.01 为平衡）
    *(Binding("d7-3.balanced", "D7-3-rows", AGGREGATE_ROW, f, label=label, labels_source=False, unit=unit)
      for f, label, unit in (("debitTotal", "借方合计", None), ("creditTotal", "贷方合计", None),
                             ("balanceDiff", "借贷差额", None), ("isBalanced", "借贷是否平衡", "bool"))),
    # 附注取审定数：附注页逐格取 D7-1 审定表模型（按性质各行 / 小计 / 扣减 / 合同负债合计），与 D7-adj 同一份模型
    *_period_parts("note.adjudication-for-disclosure",
                   (*_NATURE_ROWS, ("subtotal", "小计"), _DEDUCTION, ("total", "合同负债合计"))),
    # D7-7 凭证检查异常率（两区合并；后端存百分比值，与 D2-7 同口径）
    *(Binding("d7-7.abnormal-rate", "D7-7-period-rows", AGGREGATE_ROW, f, label=label, labels_source=False, unit=unit)
      for f, label, unit in (("abnormalCount", "异常笔数", "count"), ("checkedCount", "已检查笔数", "count"),
                             ("abnormalRate", "异常率（%）", None))),
    # D7-5 期末余额合计（任务 3：checklist_d7_details 聚合 = Σ 各行 endBalance，页面 totalRow 同式）
    Binding("d7-5.subtotal", "D7-5-rows", AGGREGATE_ROW, "endBalance", labels_source=False),
    # D7-5 ↔ D7-2 超 1 年合计（任务 3：页面 d72LongTermTotal 同式，段按项目账龄配置 dayFrom ≥ 366 判定；
    # design §3.1 第 19 条「有现成聚合键则转正」——写入方新建了同口径键，转正是 design 允许的去向）
    Binding("d7-5.d72-long-term-total", "D7-5-rows", AGGREGATE_ROW, "overOneYear", labels_source=False),
    # D7-4 前 10 名集中度（任务 3.4：checklist_d7_details 聚合 = Σ 前 10 明细期末审定 ÷ 明细期末审定合计，
    # 页面 top10Concentration 同式；小数比率、前端 ×100 显示）
    Binding("d7-4.top10-concentration", "D7-4-concentration", AGGREGATE_ROW, "value",
            labels_source=False, unit="ratio"),
)

#: 元数据 id → 勾稽标识（spec d-cycle-formula-second-tier-closure R1：``d7_extra_checks`` 产出，守卫断言两边相等；
#: ``d7.adjustment_balance`` 无对应元数据 id——借贷平衡条目 ``d7-3.balanced`` 已登记值绑定，勾稽结果只进运行记录留痕）
CHECK_BINDINGS: dict[str, str] = {
    "d7-1.trial-balance-diff": "d7.aging_tb_diff",
    "d7-1.cross-validation": "d7.cross_validation",
    "d7-2.tb-check": "d7.detail_tb_check",
    "d7-4.debit-split-diff": "d7.debit_split_diff",
    "d7-4.credit-split-diff": "d7.credit_split_diff",
}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_ANALYSIS = "分析表由页面按明细现算，后端没有存这些值"
_CHECK = "检查表由页面逐行现算，后端没有存汇总值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（D7 守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "d7-1.change-amount": _PAGE,
    "d7-1.change-rate": _PAGE,
    "d7-1.adjustment-from-detail": "调整随明细逐行汇总；后端只记不为 0 的调整，公式中心不显示汇总值",
    # d7-2.credit-end-balance（期末余额）与 d7-2.audited-amount（期初审定）已转逐行值绑定（任务 4：
    # 写入方 d7_value_sources.row_value_records，值即 recalc_row 同式现算的期末余额 / 期初审定）。
    "d7-4.top10": "前 10 名排序由页面按明细现算，后端没有存这份排序结果",
    "d7-4.change-rate": _ANALYSIS,
    "d7-4.high-concentration": "前 10 名集中度是否超过一半由页面现判，后端不单独存这个判定",
    "d7-4.d4-revenue-reconcile": "与 D4 营业收入的勾稽由页面现算，后端没有存结果",
    # d7-5.subtotal（期末余额合计）与 d7-5.d72-long-term-total（超 1 年合计）已转值绑定
    # （任务 3，写入方 checklist_d7_details，页面 totalRow / d72LongTermTotal 同式）。
    # disposal-summary 的分组计数已入值来源（每个处置结论一条计数键），但结论是自由文本、绑定形状
    # 无法固定登记 ⇒ 页面照旧按行现算展示，理由如实说明后端已有计数（宁缺勿造，见下方条目）。
    # sum-over-one-year 是「从 D7-2 筛选带入的行清单」（非单值）⇒ 没有可登记的单值形状，保留页面现算。
    "d7-5.sum-over-one-year": "筛选带入的行清单由页面按明细现筛，后端没有存这份清单",
    "d7-5.disposal-summary": "各处置结论的行数后端已记录，公式中心暂不展示分组计数，页面按行现算",
    "d7-6.credit-end-balance": _CHECK,
    "d7-7.voucher-post-transfer-total": _CHECK,
}

#: D7 登记（``formula_subjects.SUBJECTS["D7"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
