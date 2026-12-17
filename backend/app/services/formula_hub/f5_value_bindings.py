"""F5 营业成本：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 2 /
spec f-cycle-formula-second-tier-closure R1 转正）。

经 ``formula_subjects.SUBJECTS["F5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个视图在
:mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定（2026-12-17 现扫共享库，键清单钉在
``tests/fixtures/value_source_keys/f5.txt``）。写入方 ``checklist_f5_sources``（经 ``f_cycle_registry`` 登记）逐行重算：

* ``F5-2-monthly-rows``（F5-2 月度明细）：本期未审 / 本期审定 / 上期审定；
* ``F5-3-other-cost-rows``（F5-3 其他业务成本）：本期 / 上期审定；
* ``F5-1-adj-main-rows`` / ``F5-1-adj-other-rows``（F5-1 审定表两区）：本期 / 上期审定；
* ``F5-7-cost-rollforward``（F5-7 成本倒轧，🔴 整表一条记录）：录入行与四个公式行的审定值。

写入方只跳过空白行与合计行，非空白行字段总会写 ⇒ 逐行绑定（``"*"``）不会时有时无；来源标签一律
写入方自拼（``labels_source=False``）。变动率 / 占比 / 核对等只在页面算的条目进 ``REALTIME``。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "F5"

#: 写入方条目（字面量同 ``checklist_f5_sources``；本模块只依赖标准库，不 import）
MONTHLY_ITEM = "F5-2-monthly-rows"
OTHER_COST_ITEM = "F5-3-other-cost-rows"
ROLLFORWARD_ITEM = "F5-7-cost-rollforward"
ADJ_MAIN_ITEM = "F5-1-adj-main-rows"
ADJ_OTHER_ITEM = "F5-1-adj-other-rows"

BINDINGS: tuple[Binding, ...] = (
    # F5-2 月度明细逐行三值
    Binding("f5-2.row-audited", MONTHLY_ITEM, EACH_ROW, "currentAudited", labels_source=False),
    # F5-3 其他业务成本逐行审定
    Binding("f5-3.row-audited", OTHER_COST_ITEM, EACH_ROW, "currentAudited", labels_source=False),
    # F5-1 审定表两区逐行审定
    Binding("f5-1.adjusted-amount", ADJ_MAIN_ITEM, EACH_ROW, "currentAdjusted", labels_source=False),
    Binding("f5-1.adjusted-amount", ADJ_OTHER_ITEM, EACH_ROW, "currentAdjusted", labels_source=False),
    # F5-7 成本倒轧（🔴 整表一条记录：row_id 固定用公式行 mainBusinessCOGS，field 自带 ``.audited`` 后缀
    # ⇒ 落库键 {item}:mainBusinessCOGS:{字段}.audited:audited，绑定 row=mainBusinessCOGS、field=完整字段名）
    Binding("f5-7.f57-direct-material", ROLLFORWARD_ITEM, "mainBusinessCOGS", "directMaterialCost.audited", labels_source=False),
    Binding("f5-7.f57-production-cost", ROLLFORWARD_ITEM, "mainBusinessCOGS", "productProductionCost.audited", labels_source=False),
    Binding("f5-7.f57-finished-goods-cost", ROLLFORWARD_ITEM, "mainBusinessCOGS", "finishedGoodsCost.audited", labels_source=False),
    Binding("f5-7.f57-main-business-cogs", ROLLFORWARD_ITEM, "mainBusinessCOGS", "mainBusinessCOGS.audited", labels_source=False),
    # F5-7 录入行审定（f5-7.input-row-audited）：录入行 rowKey 清单固定（17 个），整表一条记录逐字段落键
    # ⇒ 逐 rowKey 登记（row 精确匹配），不占 EACH_ROW。
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "openingMaterial.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "materialPurchaseNet.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "materialOtherIncrease.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "closingMaterial.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "materialOtherIssue.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "directLabor.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "manufacturingOverhead.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "overheadMaterialTransfer.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "specialTooling.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "openingWIP.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "closingWIP.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "openingFG.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "fgOtherIncrease.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "closingFG.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "selfUseProductCost.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "internalUseProductCost.audited", labels_source=False),
    Binding("f5-7.input-row-audited", ROLLFORWARD_ITEM, "mainBusinessCOGS", "fgOtherIssue.audited", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec f-cycle-formula-second-tier-closure R2：``f_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "f5-1.variance": "f5.tb_diff",
    "f5-1.prior-tb-check": "f5.prior_tb_check",
    "f5-4.balanced": "f5.balance_check",
}

_PAGE = "页面打开时按审定行现算，后端没有存这个值"
_ROW = "逐行由页面现算，公式中心暂不显示逐行值"
_DIFF = "差额由页面现算，后端没有存差额"
_TOTAL = "合计由页面按各行现算，后端没有存合计"
_HINT = "提示由页面按当前数据现算，后端没有存结果"
_PULL = "取数由页面点同步按钮时从源底稿带入，后端没有存带入结果"
_ADJ = "审定数由页面按未审数与调整现算，后端没有存审定数"
_RATE = "变动率由页面按两期审定现算，后端只存审定值"

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    # F5-1 审定表（f5-1.adjusted-amount 已转正：两区逐行审定；变动额/率由页面从两期审定现算）
    "f5-1.change-amount": _PAGE,
    "f5-1.change-rate": _RATE,
    "f5-1.row-change-rate": _ROW,
    "f5-1.subtotal": _TOTAL,
    "f5-1.subtotal-row": _TOTAL,
    "f5-1.sync-from-monthly-detail": _PULL,
    "f5-1.sync-from-other-cost": _PULL,
    "f5-1.aggregate-f54-adjustment-impact": _PULL,
    "f5-1.gross-profit-analysis": "毛利率由页面按 D4 营业收入审定与 F5 审定现算，D4 数据未同步时不显示",
    "f5-1.significant-changes": _HINT,
    "f5-1.pending-sync-count": _HINT,
    # F5-2 月度明细（f5-2.row-audited 已转正）
    "f5-2.sum-monthly-current-unaudited": _TOTAL,
    "f5-2.total-row": _TOTAL,
    "f5-2.monthly-vs-adjudication-diff": _DIFF,
    "f5-2.ratio-row": "各月占比由页面按全年合计现算，后端没有存这个值",
    "f5-2.significant-changes": _HINT,
    # F5-3 其他业务成本（f5-3.row-audited 已转正）
    "f5-3.structure-ratio": "结构占比由页面按审定合计现算，后端没有存这个值",
    "f5-3.change-rate": _RATE,
    "f5-3.total-row": _TOTAL,
    "f5-3.significant-changes": _HINT,
    # F5-4 调整分录（f5-4.balanced 已转正：后端勾稽 f5.balance_check）
    "f5-4.totals": _TOTAL,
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
    # F5-7 成本倒轧（四个公式行 + 录入行审定已转正）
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