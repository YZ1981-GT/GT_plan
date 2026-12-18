"""G4 债权投资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec g-cycle-formula-second-tier-closure 波次 3）
写入方 = ``checklist_g_details``（``linkage_gcyc`` 统一刷新步 + 保存钩子落库）：审定确认时前端把审定表合计行的
审定值写进 ``G4-1-adjudicated-amount`` 的 conclusion 列，本模块把它绑到描述该合计的元数据条目
（有「合计」条目用合计、否则用「审定数」）；其余条目保留 REALTIME（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G4"

#: 值绑定（写入方 checklist_g_details 落库审定结论键；labels_source=False——写入方自拼中文标签）
BINDINGS: tuple[Binding, ...] = (
    Binding("g4-1.audited", "G4-1-adjudicated-amount", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec g-cycle-formula-second-tier-closure 任务 4.3：``g_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "g4-1.fetch-trial-balance": "g4.tb_diff",
    "g4-3.balance-tolerance": "g4.balance_tolerance",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g4-1.amortized-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.apply-split-writeback": '调整确认后由页面按原值与减值净额分别回写审定表，后端没有存回写结果',
    "g4-1.change-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.section-net": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.sum-leaves": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.adjusted-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.current-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.impairment-adjustment-identity": '减值调整恒等式由页面按调整后各列现算，后端没有存结果',
    "g4-10.impairment-from-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.impairment-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-11.collect-ecl-rate-updates": '损失率由页面从预期信用损失测算收集后回写，后端没有存回写结果',
    "g4-2.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.amortized-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.cash-inflow": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.effective-interest": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.ending-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.initial-carrying-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-4.rate-warnings": '实际利率与票面利率差异是否异常由页面现算，后端没有存结果',
    "g4-4.variance-threshold": '利息合计与审定利息收入的差异由页面现算，后端没有存这个差额',
    "g4-9.apply-stage-updates": '阶段判定结果由页面同步至减值测算表，后端没有存同步结果',
    "g4-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g4-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G4 登记（登记进 ``formula_subjects.SUBJECTS["G4"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
