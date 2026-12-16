"""D7 合同负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 1）。

经 ``formula_subjects.SUBJECTS["D7"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-16 现扫共享库 D7 宿主底稿 bc8a0162 的 wp 域值来源，键清单钉在
``tests/formula_hub/test_d7_value_bindings.py``）。写入方：``d7_value_sources``（``D7-adj`` 审定表 /
``D7-2-rows`` 明细，经 ``class_value_sources``）与 ``checklist_aggregates``（``D7-3-rows`` 借贷平衡、
``D7-7-period-rows`` 凭证异常率，权威实现分别是 ``useD7Adjustment`` / ``useD7VoucherCheck``，两区合并同口径）。
来源标签一律由写入方自拼（``labels_source=False``）。

**不绑**：``D7-adj`` 的 ``-aje`` / ``-rje`` 与 ``D7-2-rows`` 的 F / G / R / S（写入方不为 0 才写，固定段会时有时无）；
``D7-4-*-total``（只是分拆差异右侧的试算表数，后端没有差额）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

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
)

#: 元数据 id → 勾稽标识（D7 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

_PAGE = "页面打开时按明细现算，后端没有存这个值"
_DIFF = "差额由页面现算，后端没有存差额"
_ANALYSIS = "分析表由页面按明细现算，后端没有存这些值"
_CHECK = "检查表由页面逐行现算，后端没有存汇总值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（D7 守卫的绑定完备性判据要求 全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "d7-1.change-amount": _PAGE,
    "d7-1.change-rate": _PAGE,
    "d7-1.adjustment-from-detail": "调整随明细逐行汇总；后端只记不为 0 的调整，公式中心不显示汇总值",
    "d7-1.trial-balance-diff": "差额由页面现算；后端只记了试算平衡表数",
    "d7-1.cross-validation": "两种分类合计的差额由页面现算，后端没有存差额",
    "d7-2.credit-end-balance": "明细逐行现算；后端只存期初、期末未审合计",
    "d7-2.audited-amount": "明细逐行现算；后端只存期初、期末未审合计",
    "d7-2.tb-check": _DIFF,
    "d7-4.top10": _ANALYSIS,
    "d7-4.change-rate": _ANALYSIS,
    "d7-4.debit-split-diff": "差额由页面减出；后端只存了试算表借方发生额，没有分拆合计",
    "d7-4.credit-split-diff": "差额由页面减出；后端只存了试算表贷方发生额，没有分拆合计",
    "d7-4.top10-concentration": _ANALYSIS,
    "d7-4.high-concentration": _ANALYSIS,
    "d7-4.d4-revenue-reconcile": "与 D4 营业收入的勾稽由页面现算，后端没有存结果",
    "d7-5.subtotal": _CHECK,
    "d7-5.sum-over-one-year": _CHECK,
    "d7-5.d72-long-term-total": _CHECK,
    "d7-5.disposal-summary": _CHECK,
    "d7-6.credit-end-balance": _CHECK,
    "d7-7.voucher-post-transfer-total": _CHECK,
}

#: D7 登记（``formula_subjects.SUBJECTS["D7"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
