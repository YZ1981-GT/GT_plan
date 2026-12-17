"""G10 交易性金融负债：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G10"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G10 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g10.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G10 值，公式中心只能显示页面实时算的值。库里有了 G10 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G10"

#: 值绑定（共享库现扫 0 条记录、后端没有 G10 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（G10 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g10-1.adjusted-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.book-from-parts": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.credit-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-1.detail-cross-variance": '账面审定合计与明细期末合计的勾稽差异由页面现算，后端没有存差额',
    "g10-1.has-variance-highlight": '账面余额审定合计与试算平衡表数的差异高亮由页面现算，后端没有存结果',
    "g10-1.subtotal-for-group": '分组小计与合计由页面按各行现算，后端没有存合计',
    "g10-1.three-part-mismatches": '初始加累计公允价值变动是否等于账面由页面现判，后端没有存结果',
    "g10-2.g10-detail-closing-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-3.apply-g10-adjustment-writebacks": '调整回写由页面监听确认后按行写入，后端没有存回写结果',
    "g10-3.is-debit-credit-balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g10-6.fv-cross-variance": '三档企业期末与公允测试审定公允价值的勾稽差异由页面现算，后端没有存差额',
    "g10-6.l3-reconciliation": '页面打开时按录入数据现算，后端没有存这个值',
    "g10-6.pull-from-detail": '三档明细与公允测试数据由页面按负债名匹配带入，后端没有存带入结果',
    "g10-6.variance": '企业期末与公式期末的差异由页面现算，后端没有存差额',
    "g10-note.disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G10 登记（登记进 ``formula_subjects.SUBJECTS["G10"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
