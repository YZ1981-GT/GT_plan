"""F5 营业成本：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2）。

经 ``formula_subjects.SUBJECTS["F5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 F5 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/f5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：F 循环的 ``checklist_value_sources`` 经 ``f_cycle_registry`` 已给 F1~F3 记值来源（应付预付款 / 存货 / 应付票据），
**F4、F5 没有登记值来源写入方**——底稿保存后后端不落任何 F5 值，公式中心只能显示页面实时算的值。
库里有了 F5 记录后，按 D5 ``d5-4.*`` 的做法登记逐行绑定（``EACH_ROW``，``labels_source=False``），并把对应 id 从 REALTIME 删掉。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F5"

#: 值绑定（共享库现扫 0 条记录、后端没有 F5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（F5 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

_PAGE = "页面打开时按审定行现算，后端没有存这个值"
_ROW = "逐行由页面现算，公式中心暂不显示逐行值"
_DIFF = "差额由页面现算，后端没有存差额"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_HINT = "提示由页面按当前数据现算，后端没有存结果"
_PULL = "取数由页面点同步按钮时从源底稿带入，后端没有存带入结果"
_ADJ = "审定数由页面按未审数与调整现算，后端没有存审定数"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # F5-1 审定表
    "f5-1.adjusted-amount": _ADJ,
    "f5-1.change-amount": _PAGE,
    "f5-1.change-rate": _PAGE,
    "f5-1.subtotal": _TOTAL,
    "f5-1.row-change-rate": _ROW,
    "f5-1.subtotal-row": _TOTAL,
    "f5-1.sync-from-monthly-detail": _PULL,
    "f5-1.sync-from-other-cost": _PULL,
    "f5-1.aggregate-f54-adjustment-impact": _PULL,
    "f5-1.variance": _DIFF,
    "f5-1.prior-tb-check": _DIFF,
    "f5-1.gross-profit-analysis": "毛利率由页面按 D4 营业收入审定与 F5 审定现算，D4 数据未同步时不显示",
    "f5-1.significant-changes": _HINT,
    "f5-1.pending-sync-count": _HINT,
    # F5-2 月度明细
    "f5-2.row-audited": _ROW,
    "f5-2.sum-monthly-current-unaudited": _TOTAL,
    "f5-2.total-row": _TOTAL,
    "f5-2.monthly-vs-adjudication-diff": _DIFF,
    "f5-2.ratio-row": "各月占比由页面按全年合计现算，后端没有存这个值",
    "f5-2.significant-changes": _HINT,
    # F5-3 其他业务成本
    "f5-3.row-audited": _ROW,
    "f5-3.structure-ratio": "结构占比由页面按审定合计现算，后端没有存这个值",
    "f5-3.change-rate": _ROW,
    "f5-3.total-row": _TOTAL,
    "f5-3.significant-changes": _HINT,
    # F5-4 调整分录
    "f5-4.totals": _TOTAL,
    "f5-4.balanced": "借贷平衡由页面按调整分录现算，后端没有存结果",
    # F5-5 与上年度比较分析
    "f5-5.qty-unit-change": _ROW,
    "f5-5.f5-comparison-row": _ROW,
    "f5-5.qty-unit-change-rate": _ROW,
    "f5-5.change-amount": _ROW,
    "f5-5.f5-comparison-change-rate": _ROW,
    "f5-5.total-row": _TOTAL,
    "f5-5.significant-changes": _HINT,
    # F5-6 数量核对
    "f5-6.product-diff": _ROW,
    "f5-6.plant-subtotal": _TOTAL,
    "f5-6.grand-total": _TOTAL,
    "f5-6.significant-diffs": _HINT,
    # F5-7 成本倒轧
    "f5-7.f57-direct-material": _ROW,
    "f5-7.f57-production-cost": _ROW,
    "f5-7.f57-finished-goods-cost": _ROW,
    "f5-7.f57-main-business-cogs": _ROW,
    "f5-7.input-row-audited": _ADJ,
    "f5-7.rollforward-vs-adjudication-diff": _DIFF,
    "f5-7.materiality-check": "倒轧差异是否超重要性由页面按项目重要性水平现算，后端没有存结果",
    # F5-8 重大调整核查
    "f5-8.net-amount": _ROW,
    "f5-8.totals": _TOTAL,
    "f5-8.inadequate-count": _HINT,
    "f5-8.exceeds-materiality": "是否超重要性由页面按项目重要性水平现算，后端没有存结果",
}

#: F5 登记（登记进 ``formula_subjects.SUBJECTS["F5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)