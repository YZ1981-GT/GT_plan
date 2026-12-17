"""G7 长期股权投资：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 3）。

经 ``formula_subjects.SUBJECTS["G7"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 G7 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/g7.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状：G 循环后端没有登记值来源写入方（``checklist_value_sources`` 未覆盖 G 系）——底稿保存后后端不落任何
G7 值，公式中心只能显示页面实时算的值。库里有了 G7 记录后再按写入方口径登记绑定，并把对应 id 从
REALTIME 删掉（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "G7"

#: 值绑定（共享库现扫 0 条记录、后端没有 G7 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（G7 后端没有与页面同口径的核对结果，不登记）
CHECK_BINDINGS: dict[str, str] = {}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "g7-1.adjusted-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-1.change-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-1.debit-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-1.g7-account-code": '审定合计与试算平衡表数的差异由页面现算，后端没有存这个差额',
    "g7-10.cost-method-income": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-10.dividend-variance": '应享有股利与实际入账股利的差异由页面现算，后端没有存这个差额',
    "g7-10.nci-equity-adjustment": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-10.partial-disposal-individual-gain": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-10.subsequent-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-11.disposal-gain": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-2": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-3": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-4": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-5": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-6": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.calculate-package-row-7": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-12.sync-row-from-steps": '累计处置对价由页面按各次交易现算，后端没有存合计',
    "g7-13.goodwill": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-13.investment-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-13.share-of-net-assets": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-14.adjusted-net-profit": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-14.closing-recon-variance": '长投账面余额与明细表期末总额的勾稽差异由页面现算，后端没有存差额',
    "g7-14.equity-method-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-14.equity-share": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-14.ltei-book-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-14.net-asset-share-variance": '长投账面余额与应享净资产份额的差异由页面现算，后端没有存差额',
    "g7-15.elimination-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-15.unrealized-profit": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-16.allocate-excess-loss-waterfall": '超额亏损瀑布分配由页面现算，后端没有存分配结果',
    "g7-16.extract-cumulative-loss-from-g75": '累计亏损由页面从被投资单位财务信息表取数，后端没有存取数结果',
    "g7-16.recalc-unrecognized-loss-row": '长期权益合计由页面按各行现算，后端没有存合计',
    "g7-16.recalc-unrecognized-loss-row-2": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-16.recalc-unrecognized-loss-row-3": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-16.recalc-unrecognized-loss-row-4": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-16.validate-unrecognized-loss-rows": '冲减是否超过账面由页面现判，后端没有存结果',
    "g7-17.impairment-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-17.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-18.is-debit-credit-balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g7-2.book-value": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-2.ending-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-2.ending-equity-adj": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-3.is-debit-credit-balanced": '借贷平衡由页面按调整分录现算，后端没有存结果',
    "g7-4.holding-ratio-total": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-4.needs-holding-voting-reason": '持股比例与表决权差异是否须填原因由页面现判，后端没有存结果',
    "g7-4.needs-less-than-half-control-reason": '表决权不足半数仍控制是否须填原因由页面现判，后端没有存结果',
    "g7-4.needs-majority-no-control-reason": '表决权过半未形成控制是否须填原因由页面现判，后端没有存结果',
    "g7-4.sync-g7-basic-info-from-sources": '被投资单位清单由页面从明细表带入，后端没有存带入结果',
    "g7-5.count-unaudited-financial-rows": '未审与待确认行数由页面现算，后端没有存这个计数',
    "g7-5.financial-change-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-5.financial-change-rate": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-5.is-financial-rate-warning": '变动率异常预警由页面现算，后端没有存结果',
    "g7-5.roll-forward-financial-prior-amounts": '上年金额由页面从上一年度滚存带入，后端没有存带入结果',
    "g7-6.persist-rows": '不一致未填说明的拦截由页面现判，后端没有存结果',
    "g7-6.policy-adj-total": '政策差异调整合计由页面按不一致行现算，后端没有存合计',
    "g7-6.sync-group-to-g714": '政策差异调整合计由页面同步至权益法测算表，后端没有存同步结果',
    "g7-6.sync-groups-from-g74": '被投资单位清单由页面从基本信息表带入，后端没有存带入结果',
    "g7-6.try-auto-consistent": '政策一致性由页面归一化后现判，后端没有存结果',
    "g7-7.derive-control-triad-hint": '控制三要素粗判由页面按问卷答案现判，后端没有存结果',
    "g7-7.derive-g7-control-route": '后续测试路径由页面按控制结论推导，后端没有存推导结果',
    "g7-7.validate-questionnaire-overall": '综合判断完整性由页面现判，后端没有存结果',
    "g7-8.same-control-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-8.same-control-merger-difference": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-8.same-control-step-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-9.goodwill": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-9.not-same-control-cost": '页面打开时按录入数据现算，后端没有存这个值',
    "g7-note.listed-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',
    "g7-note.soe-disclosure": '附注披露金额由页面取自审定表审定数，后端没有存披露结果',}

#: G7 登记（登记进 ``formula_subjects.SUBJECTS["G7"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
