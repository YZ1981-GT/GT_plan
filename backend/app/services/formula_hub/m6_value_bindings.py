"""M6 利润分配—未分配利润：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 7）。

经 ``formula_subjects.SUBJECTS["M6"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），
类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-18 起（spec m-n-cycle-formula-second-tier-closure 波次 2）
写入方 = ``checklist_mn_sources``（``linkage_mn`` 统一刷新步 + 保存钩子落库）。逐键裁决（KEYS_FINAL +
波次 2 收尾现扫）：

* ``M6-M6-2-retained-end``（M6TabDetail.vue ``debouncedSave`` 保存的结转后期末，页面展示值同口径）
  ⇒ 登记值绑定 ``m6-2.retained-end`` 并从 REALTIME 删除；
* 推送锚点 ``M6-1-tb-amount`` / 取数行 ``M6-1-m6-adj-tb-*`` / 审定合计 ``M6-1-total-*`` 是 TB 快照与
  审定链标量，公式中心没有消费它们的同口径元数据条目（页面的核对走 ``adjudication-vs-detail`` /
  ``writeback-tb``，波次 3 勾稽 ``m6.adjudication_vs_detail`` 直读 responses，不经值绑定）
  ⇒ 不登记（宁缺勿造）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "M6"

#: 值绑定（写入方 checklist_mn_sources 的标量透传；labels_source=False = 写入方自拼中文标签，同 I 系先例）
BINDINGS: tuple[Binding, ...] = (
    Binding("m6-2.retained-end", "M6-M6-2-retained-end", AGGREGATE_ROW, "value", labels_source=False),
)

#: 元数据 id → 勾稽标识（spec m-n-cycle-formula-second-tier-closure 波次 3：``m_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "m6-1.adjudication-vs-detail": "m6.adjudication_vs_detail",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "m6-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "m6-1.equity-end-balance": '按页面当前数据现算，后端没有存这个值',
    "m6-1.subtotal": '按页面当前数据现算，后端没有存这个值',
    "m6-1.writeback-tb": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "m6-2.distributable": '按页面当前数据现算，后端没有存这个值',
    "m6-3.use-m6-adjustment": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "m6-3.use-m6-adjustment-2": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "m6-4.dividend-vs-m1": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "m6-4.publish-dividend-to-m1": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "m6-4.publish-net-profit-to-m5": '页面按当前数据算好后回写保存，后端不单独存这个值',
    "m6-4.surplus-vs-m5": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "note.on-adjudicated-refresh": '页面打开时按录入数据带入或汇总，后端没有存这个值',
}

#: M6 登记（登记进 ``formula_subjects.SUBJECTS["M6"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
