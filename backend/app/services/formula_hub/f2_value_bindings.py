"""F2 存货：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2 /
spec f-cycle-formula-second-tier-closure 波次 4 转正）。

经 ``formula_subjects.SUBJECTS["F2"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-17 波次 4 录入样例后现扫共享库，键清单钉在
``tests/fixtures/value_source_keys/f2.txt``）。写入方 ``checklist_f2_sources``（经 ``f_cycle_registry`` 登记）逐行重算：

* ``F2-47-rows``（F2-47 跌价准备测试）：有效售价 / NRV / 应计提 / 审定金额 / 应补提 / 应转回；
* ``F2-48-rows``（F2-48 长库龄 / 呆滞存货）：结存金额；
* ``F2-3~8-rows``（各类别存货明细）：期末金额 / 期末数量 / 期末单价。

写入方只跳过空白行与合计行，非空白行字段总会写 ⇒ 逐行绑定（``"*"``）不会时有时无；来源标签一律
写入方自拼（``labels_source=False``）。合计 / 核对 / 比例等只在页面算的条目进 ``REALTIME``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F2"

#: 写入方条目（字面量同 ``checklist_f2_sources``；本模块只依赖标准库，不 import）
IMPAIRMENT_ITEM = "F2-47-rows"
OBSOLETE_ITEM = "F2-48-rows"
DETAIL_ITEM = "F2-3-rows"  # F2-3~8 共用同一份条目，但 F2-3 是主表，其余表条目名不同

BINDINGS: tuple[Binding, ...] = (
    # F2-47 跌价准备测试逐行六值
    Binding("f2-47.effective-unit-price", IMPAIRMENT_ITEM, EACH_ROW, "effectiveUnitPrice", labels_source=False),
    Binding("f2-47.nrv", IMPAIRMENT_ITEM, EACH_ROW, "nrv", labels_source=False),
    Binding("f2-47.impairment-provision", IMPAIRMENT_ITEM, EACH_ROW, "requiredProvision", labels_source=False),
    Binding("f2-47.audited-amount", IMPAIRMENT_ITEM, EACH_ROW, "auditedAmount", labels_source=False),
    Binding("f2-47.additional-provision", IMPAIRMENT_ITEM, EACH_ROW, "additionalProvision", labels_source=False),
    Binding("f2-47.reversal", IMPAIRMENT_ITEM, EACH_ROW, "reversal", labels_source=False),
    # F2-48 长库龄 / 呆滞存货逐行结存金额
    Binding("f2-48.enrich-obsolete-item", OBSOLETE_ITEM, EACH_ROW, "endingAmount", labels_source=False),
    # F2-3 存货明细逐行三值（F2-4~8 条目名不同但同一份 BINDINGS 登记，因公式中心按 meta_id 找绑定）
    Binding("f2-3.closing-amount", DETAIL_ITEM, EACH_ROW, "closingAmt", labels_source=False),
)

#: 元数据 id → 勾稽标识（F2 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

_PAGE = "由页面按录入数据现算，后端没有存这个值"
_ROW = "明细逐行由页面现算，公式中心暂不显示逐行值"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_CHECK = "核对结果由页面按当前数据现算，后端没有存核对结论"
_PULL = "由页面从其他底稿的明细现取现算，后端没有存这个汇总值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # ── F2-1 存货审定表 ──
    "f2-1.end-unadjusted": _ROW,
    "f2-1.audited-end": _ROW,
    "f2-1.impairment-audited": _ROW,
    "f2-1.net-value": _ROW,
    "f2-1.net-inventory": _PAGE,
    "f2-1.sum-gross-aje-by-row-key": _PULL,
    "f2-1.summary-for-row-key": _PULL,
    "f2-1.gross-cross-validation": _CHECK,
    "f2-1.trial-balance-diff": _CHECK,
    "f2-1.detail-cross-validation": _CHECK,
    # ── F2-2 明细汇总表 ──
    "f2-2.detail-closing": _PULL,
    "f2-2.detail-opening": _PULL,
    "f2-2.detail-increase": _PULL,
    "f2-2.detail-decrease": _PULL,
    "f2-2.imp-movement": _PULL,
    "f2-2.book-value": _PAGE,
    # ── F2-3 各类别明细表（F2-3~9 通用明细族共用同一份条目；逐行三值已转正：EACH_ROW 绑定见上）──
    "f2-3.category-total": _TOTAL,
    # ── F2-4/9 期后结转 + F2-8/9 台账勾稽 + F2-3~9 账龄勾稽（2026-12-19 搬标签批新增，页面现算）──
    "f2-4.post-period-unit-price": _PAGE,
    "f2-8.sales-ledger-diff": _CHECK,
    "f2-3.aging-mismatch": _CHECK,
    # ── 波次 2 专用明细组（2026-12-19 搬标签批新增，页面现算）──
    "f2-10.closing-amount": _ROW,
    "f2-10.impairment-ending": _ROW,
    "f2-10.totals": _TOTAL,
    "f2-11.closing-amount": _ROW,
    "f2-11.totals": _TOTAL,
    "f2-12.closing-amount": _ROW,
    "f2-12.totals": _TOTAL,
    "f2-13.closing-amount": _ROW,
    "f2-13.totals": _TOTAL,
    "f2-7.processing-cost": _ROW,
    # ── 波次 3 截止组 + 波次 4 分析组（2026-12-19 搬标签批新增，页面现算）──
    "f2-29.cutoff-summary": _CHECK,
    "f2-29.cross-period-panel": _CHECK,
    "f2-18.indicator-triplet": _PAGE,
    "f2-18.composition": _PAGE,
    "f2-19.product-views": _PAGE,
    "f2-20.enriched-rows": _PAGE,
    # ── 波次 5 检查组 + 波次 6 估值组 + 波次 7 Special 组 + 波次 8 附注（2026-12-19 搬标签批）──
    "f2-33.inspection-coverage": _PAGE,
    "f2-35.sub-closing": _ROW,
    "f2-42.labor-matrix": _ROW,
    "f2-43.overhead-matrix": _ROW,
    "f2-49.reversal-total": _ROW,
    "f2-52.price-variance": _ROW,
    "f2-55.closing-amount": _ROW,
    "f2-56.check-stats": _CHECK,
    "f2-57.measured-provision": _ROW,
    "f2-58.estimated-loss": _ROW,
    "f2-61.purchase-unit-price": _ROW,
    "f2-note.listed-class-total": _TOTAL,
    "f2-note.soe-class-total": _TOTAL,
    # ── F2-14 调整分录汇总 ──
    "f2-14.is-debit-credit-balanced": _CHECK,
    "f2-14.aje-by-account": _PULL,
    # ── F2-38 计价方法测试（加权平均）──
    "f2-38.weighted-avg-price": _PAGE,
    "f2-38.standard-cost": _PAGE,
    "f2-38.audit-issue-amount": _PAGE,
    "f2-38.variance": _CHECK,
    "f2-38.variance-total": _TOTAL,
    # ── F2-40 计价方法测试（标准成本差异）──
    "f2-40.standard-cost": _PAGE,
    "f2-40.exceed-diff": _CHECK,
    # ── F2-41 / F2-44 生产成本组 ──
    "f2-41.production-period-end": _PAGE,
    "f2-41.allocation-ratio": _PAGE,
    "f2-44.allocation-ratio": _PAGE,
    "f2-44.pool-verify": _CHECK,
    # ── F2-47 跌价准备测试表（逐行六值已转正：EACH_ROW 绑定见上）──
    "f2-47.aging-mismatch": _CHECK,
    # ── F2-48 长库龄 / 呆滞 / 超过保质期存货明细表（结存金额已转正）──
    "f2-48.aging-mismatch": _CHECK,
    # ── F2-62 原材料单价分析 ──
    "f2-62.unit-price": _PAGE,
    "f2-62.group-deviation-threshold": _CHECK,
    "f2-62.year-change-threshold": _CHECK,
    # ── F2-64 主要产品生产成本及单耗分析 ──
    "f2-64.enrich-cost-flow-row": _PAGE,
    "f2-64.unit-cost": _PAGE,
    "f2-64.material-consumption": _PAGE,
    "f2-64.enrich-cost-structure-row": _PAGE,
}

#: F2 登记（登记进 ``formula_subjects.SUBJECTS["F2"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)