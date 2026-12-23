"""K2 其他流动资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K2"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-17 现扫共享库 K2 的 wp 域值来源：**0 条** ⇒ 当时一条不登记。

🟢 2026-12-22 补登 1 条（源于「值来源库 ↔ BINDINGS 双向对账」）：``checklist_jk_sources._SCALARS["K2"]`` 透传
四个锚点标量，现扫真实项目已有记录（键清单 ``tests/fixtures/value_source_keys/k2.txt`` 按真库重扫 2→4 键）。
四键逐一对照元数据，只有 ``K2-1-audited-receivable`` 与 ``k2-1.subtotal-row`` 同口径：
写入方 ``balance_adj._dynamic_audited_total`` = Σ 各动态行 round2(未审 + AJE + RJE)，前端
``useK2Adjudication.subtotalRow.audited`` = Σ 各行 ``calcAuditedAmount(未审, AJE, RJE)``，同式；
登记前核对和平药房（唯一有 K2 动态行的真实项目，2 行）库存 −1,718,193.78 == 现算。
其余三键不绑：``K2-1-audited-net``（K2 无备抵科目，恒等于原值合计，元数据也没有净值条目）、
``K2-1-tb-amount`` / ``K2-1-hall-adj-ending``（推送写给页面读的锚点，元数据没有对应条目）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K2"

#: 值绑定（2026-12-22：合计行审定数；口径核对见模块 docstring）
BINDINGS: tuple[Binding, ...] = (
    Binding("k2-1.subtotal-row", "K2-1-audited-receivable", AGGREGATE_ROW, "value",
            label="审定合计", labels_source=False),
)

#: 元数据 id → 勾稽标识（K2 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k2-1.build-row": '按页面当前数据现算，后端没有存这个值',
    "k2-1.asset-end-balance": '按页面当前数据现算，后端没有存这个值',
    # k2-1.subtotal-row 已转值绑定（合计行审定数，见 BINDINGS，2026-12-22）
    "k2-1.pull-from-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k2-1.build-row-2": '按页面当前数据现算，后端没有存这个值',
    "k2-1.triangle-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k2-1.adjudication-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k2-2.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k2-2.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k2-4.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k2-4.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k2-4.capitalization-suggestions": '按页面当前数据现算，后端没有存这个值',
    "k2-4.contract-cost-vs-amort": '按页面当前数据现算，后端没有存这个值',
    "k2-5.straight-line-amort": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k2-5.progress-amort": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k2-5.amortized-balance": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k2-5.amort-variance": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k2-5.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k2-5.variance-exceed-rows": '按页面当前数据现算，后端没有存这个值',
    "k2-6.check-items": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k2-6.has-non-compliant": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
}

#: K2 登记（登记进 ``formula_subjects.SUBJECTS["K2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
