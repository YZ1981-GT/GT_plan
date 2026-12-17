"""G1 交易性金融资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G1"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G1 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g1.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G1 值，公式中心只能显示页面实时算的值。库里有了 G1 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G1"

#: 值绑定（共享库现扫 0 条记录、后端没有 G1 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（G1 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g1-1.apply-adjustment-writeback": '调整确认后由页面按科目净额回写审定表，后端没有存回写结果',
    "g1-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.carrying-merge": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.change-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.leaf-keys-for-class": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.over": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-1.sync-from-detail": '由页面点从明细带入按钮时按分类与品种汇总带入，后端没有存带入结果',
    "g1-1.trial-balance-diff": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g1-12.closing-quantity": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-12.count-diff": '提示由页面按当前数据现算，后端没有存结果',
    "g1-12.reconciliation": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-13.is-debit-credit-balanced": '提示由页面按当前数据现算，后端没有存结果',
    "g1-2.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-2.debit-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-3.apply-adjustment-writeback": '调整确认后由页面按科目净额回写审定表，后端没有存回写结果',
    "g1-3.is-debit-credit-balanced": '提示由页面按当前数据现算，后端没有存结果',
    "g1-5.accrued-days": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-5.interest-by-basis": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-5.realized-gain": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-6.face-total": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-6.fair-value": '页面打开时按录入数据现算，后端没有存这个值',
    "g1-6.level1-diff": '提示由页面按当前数据现算，后端没有存结果',
    "g1-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g1-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "note.source": '公允价值变动合计由页面按审定表各叶子现算，后端没有存这个合计',}

#: G1 登记（登记进 ``formula_subjects.SUBJECTS["G1"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
