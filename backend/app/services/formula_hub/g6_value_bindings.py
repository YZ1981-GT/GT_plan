"""G6 其他债权投资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G6"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G6 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g6.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G6 值，公式中心只能显示页面实时算的值。库里有了 G6 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G6"

#: 值绑定（共享库现扫 0 条记录、后端没有 G6 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（spec g-cycle-formula-second-tier-closure 任务 4.3：``g_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "g6-4.balance-tolerance": "g6.voucher_balance",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g6-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-1.change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-1.g6-account-code": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g6-12.adjusted-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-12.current-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-12.impairment-adjustment": '减值调整由页面按阶段口径现算，后端没有存结果',
    "g6-12.impairment-from-pv": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-12.impairment-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-12.total-recovery-rate": '回收率参考由页面按现值与账面余额现算，后端没有存结果',
    "g6-12.subtotal": '阶段分组小计与合计由页面按录入行现算，后端没有存小计值',
    "g6-2.end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g6-3.totals": '坏账明细各列合计由页面按录入行现算，后端没有存合计值',
    "g6-11.stage-determination": '三阶段判定由页面按检查项现算，后端没有存判定结果',
    "g6-11.stage-summary": '阶段统计由页面按各行审计阶段现算，后端没有存统计值',
    "g6-13.term-adjusted-pd": '期限折算 PD 由页面按边际 PD 与剩余期限现算，后端没有存折算结果',
    "g6-13.ecl-rate-pd-lgd": 'ECL 率由页面按违约概率与违约损失率两列现算，后端没有存结果',
    "g6-13.ecl-rate-loss-rate": 'ECL 率由页面按损失率与前瞻性调整现算，后端没有存结果',
    "g6-13.loss-rate-variance": '与上期差异由页面按本期率与上期率现算，后端没有存差异值',
    "g6-14.reversal-limit-check": '转回超限校验由页面逐行现算，后端没有存校验结果',
    "g6-14.column-total": '转回 / 核销列合计由页面按录入行现算，后端没有存合计值',
    "g6-15.checked-amounts": '凭证检查合计与比例由页面按凭证行现算，后端没有存合计值',
    "g6-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g6-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G6 登记（登记进 ``formula_subjects.SUBJECTS["G6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
