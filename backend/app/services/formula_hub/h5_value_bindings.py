"""H5 油气资产：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 4）。

经 ``formula_subjects.SUBJECTS["H5"].bindings`` 懒加载（登记前守卫直接读 :data:`SUBJECT_BINDINGS`），类型与两个
视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-16 现扫共享库 H5 的 wp 域值来源：**0 条**（键清单
``tests/fixtures/value_source_keys/h5.txt`` 为空）⇒ ``BINDINGS = ()``，全部条目登记 REALTIME。

写入方现状（2026-12-17 更新）：值来源写入方已建（波次 2 `checklist_h_sources` 路径 B，
经 `linkage_hcycle` 挂统一刷新与保存钩子）；共享库现扫 H5 仍 0 键（前端未录入审定表）
⇒ 值绑定继续宁缺勿造留空，等前端录入后按写入方口径登记并从 REALTIME 删对应 id。
勾稽产出见 `h5_extra_checks`（spec h-cycle-formula-second-tier-closure 波次 3）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "H5"

#: 值绑定（共享库现扫 0 条记录、后端没有 H5 值来源写入方 ⇒ 一条不登记，宁缺勿造）
BINDINGS: tuple[Binding, ...] = ()

#: 元数据 id → 勾稽标识（``h5_extra_checks.CHECK_*``，守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    # h5-2.adjudication-vs-detail 是 h5-1 的镜像（同一 computed 挂两个元数据 id）⇒ 共用一条勾稽
    "h5-1.adjudication-vs-detail": "h5.detail_cross",
    "h5-2.adjudication-vs-detail": "h5.detail_cross",
    "h5-12.depletion-reconcile": "h5.depletion",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由（守卫判据：全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表）
REALTIME: dict[str, str] = {
    "h5-1.account-absence-hint": '提示与状态由页面按当前数据现算，后端没有存结果',
    "h5-1.asset-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.audited-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.contra-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.publish-to-tb": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-1.tb-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h5-1.triangle-check": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h5-12.depletion-after-impairment": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-12.depletion-cap": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-12.depletion-rate": '比率由页面现算，后端没有存比率值',
    "h5-12.remaining-reserves": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-12.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-12.unit-depletion": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-13.alloc-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h5-13.alloc-total": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-14.impairment-reconcile": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "h5-14.recoverable-amount": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-14.required-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-14.top-up-provision": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-2.asset-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-2.contra-end-balance": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-2.net-value": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-2.subtotal": '页面打开时按录入数据现算，后端没有存这个值',
    "h5-6.change-rate": '比率由页面现算，后端没有存比率值',
    "h5-6.material-change-flag": '提示与状态由页面按当前数据现算，后端没有存结果',
}

#: H5 登记（登记进 ``formula_subjects.SUBJECTS["H5"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
