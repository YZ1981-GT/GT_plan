"""G4 债权投资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G4"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G4 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g4.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G4 值，公式中心只能显示页面实时算的值。库里有了 G4 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G4"

#: 值绑定（共享库现扫 0 条记录、后端没有 G4 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（G4 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g4-1.amortized-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.apply-split-writeback": '调整确认后由页面按原值与减值净额分别回写审定表，后端没有存回写结果',
    "g4-1.audited": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.change-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.fetch-trial-balance": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g4-1.section-net": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-1.sum-leaves": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.adjusted-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.current-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.impairment-adjustment-identity": '减值调整恒等式由页面按调整后各列现算，后端没有存结果',
    "g4-10.impairment-from-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-10.impairment-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-11.collect-ecl-rate-updates": '损失率由页面从预期信用损失测算收集后回写，后端没有存回写结果',
    "g4-2.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-2.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g4-3.balance-tolerance": '借贷平衡由页面按调整分录现算，后端没有存结果',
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
