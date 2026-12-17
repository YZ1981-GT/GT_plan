"""G5 长期应收款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G5 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G5 值，公式中心只能显示页面实时算的值。库里有了 G5 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G5"

#: 值绑定（共享库现扫 0 条记录、后端没有 G5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（G5 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g5-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-1.tb-check": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g5-2.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-3.balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g5-5.build-reconcile-row": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.carrying-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.ending-receivable": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.lease-financing-income": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.net-investment": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-5.sync-minimum-lease-payment": '最低租赁收款额由页面按各期租金与担保余值现算，后端没有存这个合计',
    "g5-5.validate-continuity": '期间连续性由页面按期校验，后端没有存校验结果',
    "g5-5.variance": '审计期末与账面期末的差异由页面现算，后端没有存这个差额',
    "g5-6.ending-receivable": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.installment-financing-income": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.net-investment": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.recalc-initial": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.received-principal": '页面打开时按录入数据现算，后端没有存这个值',
    "g5-6.validate-continuity": '期间连续性由页面按期校验，后端没有存校验结果',
    "g5-note.listed-disclosure": '附注披露金额由页面取自审定表与租赁测算期末数，后端没有存披露结果',
    "g5-note.soe-disclosure": '附注披露金额由页面取自审定表与租赁测算期末数，后端没有存披露结果',}

#: G5 登记（登记进 ``formula_subjects.SUBJECTS["G5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
