"""K1 其他应收款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-subject-rollout 批 6）。

经 ``formula_subjects.SUBJECTS["K1"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

只登记值来源库**已有记录**的同口径绑定。2026-12-19 现扫共享库 K1 的 wp 域值来源：**11 条**
（键清单 ``tests/fixtures/value_source_keys/k1.txt``，写入方 ``checklist_jk_sources`` 透传的锚点标量）
⇒ ``k1-1.build-net-rows`` 与 ``k1-1.build-subtotal`` 两条同口径可绑（见下方 :data:`BINDINGS` 注释），
其余保持 REALTIME。2026-12-22 现扫 7 个真实项目这 11 条均有记录（此前只在【测试】项目验证过）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry``
用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "K1"

#: 值绑定（spec jk-cycle-formula-second-tier-closure 2.7）
#:
#: 共享库现扫 2026-12-19：【测试】安徽 wp 域已有 11 条 K1 值来源记录（``checklist_jk_sources._SCALARS["K1"]``
#: 透传的锚点标量）。11 键逐一对照元数据，语义同口径可绑的只有 ``k1-1.build-net-rows``：
#: 元数据 formula = 「应收原值审定 − 坏账准备审定」，写入方恰好同时记这两个标量
#: （真库 receivable=269,885,933.03 / baddebt=0.00，差 = 写入方另记的 audited-net=269,885,933.03 ✅）。
#: 其余条目不绑（宁缺勿造）：``k1-1.audited-amount`` 是逐分类行公式（未审+AJE+RJE），与
#: ``audited-net/receivable`` 的合计口径不同；``k1-1.tb-reconciliation`` / ``fs-reconciliation`` 是核对
#: **结果**条目 ⇒ 归 ``CHECK_BINDINGS``（波次 3 ``jk_extra_checks`` 承接）。
#:
#: 🟢 2026-12-22 补登（源于「值来源库 ↔ BINDINGS 双向对账」：K1 三个审定合计键在 7 个真实项目每次刷新都在写，
#: 公式中心却只读了其中两个当分量）。登记前逐项目核对：库存值 == 按当前 checklist_responses 用
#: ``formula_push.bindings.k1_calc`` 现算（7/7 一致）；7 个项目均无 r4 以上组合行
#: （前端 ``recCount`` 允许超过 4 行、后端只汇总 r0~r3，超出时两侧会分叉 —— 现扫无此情形）。
#:
#: * ``k1-1.build-net-rows`` 补结果值 ``K1-1-audited-net``：该条目本身就是「净值」，原先只显示两个输入分量；
#: * ``k1-1.build-subtotal`` 登记三个区块合计：前端 ``writeback`` 写这三个键的值恰好就是
#:   ``adjudicationSections[0/1/2].subtotalRow.audited``（（一）原值 /（二）坏账准备 /（三）净值，
#:   每个合计行都是 ``buildSubtotal('合计', rows)``）—— 与本条元数据同一个函数产出，口径完全一致。
#:   只覆盖组合表三个区块；账龄分布 / 性质分布两块的合计后端没有记录，不登记。
#:
#: 🔴 **不登记**的：各组合行未审数 ``K1-1-{receivable,baddebt}-r{0..3}-unadj``（库里有值）。同一个单元格
#: 既可能由「从明细带入」（推送 ``k1_detail_combo_*``，只覆盖 r0 / r1）写入，也可能由「试算表预填」
#: （``apply-adjudication-prefill``）或审计员手填写入，后端记录分不清来源 ⇒ 挂到任一取数条目都可能贴错标签。
_SECTION_TOTALS: tuple[tuple[str, str], ...] = (
    ("K1-1-audited-receivable", "（一）其他应收款原值 · 审定合计"),
    ("K1-1-audited-baddebt", "（二）坏账准备 · 审定合计"),
    ("K1-1-audited-net", "（三）其他应收款净值 · 审定合计"),
)

BINDINGS: tuple[Binding, ...] = (
    Binding("k1-1.build-net-rows", "K1-1-audited-receivable", AGGREGATE_ROW, "value",
            label="应收原值审定", labels_source=False),
    Binding("k1-1.build-net-rows", "K1-1-audited-baddebt", AGGREGATE_ROW, "value",
            label="坏账准备审定", labels_source=False),
    Binding("k1-1.build-net-rows", "K1-1-audited-net", AGGREGATE_ROW, "value",
            label="其他应收款净值", labels_source=False),
    *(Binding("k1-1.build-subtotal", item, AGGREGATE_ROW, "value", label=label, labels_source=False)
      for item, label in _SECTION_TOTALS),
)

#: 元数据 id → 勾稽标识（spec jk-cycle-formula-second-tier-closure 波次 3：``jk_extra_checks`` 产出）
CHECK_BINDINGS: dict[str, str] = {
    "k1-1.tb-reconciliation": "k1.tb_reconciliation",
    "k1-1.fs-reconciliation": "k1.index_cross",
    "k1-2.aging-mismatches": "k1.aging_check",
    "k1-3.cross-validation": "k1.baddebt_cross",
}

#: 只在页面实时计算的元数据 id → 给审计员看的理由
REALTIME: dict[str, str] = {
    "k1-1.audited-amount": '按页面当前数据现算，后端没有存这个值',
    "k1-1.build-row": '按页面当前数据现算，后端没有存这个值',
    "k1-1.build-row-2": '按页面当前数据现算，后端没有存这个值',
    # k1-1.build-subtotal 已转值绑定（组合表三个区块合计，见 BINDINGS，2026-12-22）
    "k1-1.change-amount": '按页面当前数据现算，后端没有存这个值',
    "k1-1.change-rate": '比率由页面现算，后端没有存比率值',
    "k1-1.triangle-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-1.variance-alerts": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-1.combo-cross-check": '按页面当前数据现算，后端没有存这个值',
    # 🔴 这两条原写「后端没有存这个值」不准确：各组合行未审数后端**有**记录，只是同一个单元格可能由
    # 明细带入、试算表预填或手填写入，后端分不清是哪一条带入的 ⇒ 不按取数口径展示（见 BINDINGS 注释）
    "k1-1.sync-unadj-from-k12": '未审数可能由明细带入、试算表预填或手工录入，后端记录分不清来源，不按本条展示',
    "k1-1.apply-adjudication-prefill": '未审数可能由明细带入、试算表预填或手工录入，后端记录分不清来源，不按本条展示',
    "k1-1.sync-end-adj-from-k14": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-1.adjudication-vs-detail": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-1.adjudication-vs-k14": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-2.aging-total": '按页面当前数据现算，后端没有存这个值',
    "k1-2.update-row": '按页面当前数据现算，后端没有存这个值',
    "k1-2.over3-year-ratio": '比率由页面现算，后端没有存比率值',
    "k1-3.recalc-k1-bad-debt-main-row": '按页面当前数据现算，后端没有存这个值',
    "k1-3.recalc-k1-bad-debt-main-row-2": '按页面当前数据现算，后端没有存这个值',
    "k1-3.recalc-k1-bad-debt-main-row-3": '按页面当前数据现算，后端没有存这个值',
    "k1-3.recompute-category-totals": '按页面当前数据现算，后端没有存这个值',
    "k1-3.recalc-stage-closing": '按页面当前数据现算，后端没有存这个值',
    "k1-3.sync-stage-from-main": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-4.balance-check": '按页面当前数据现算，后端没有存这个值',
    "k1-4.receivable-aje-net": '按页面当前数据现算，后端没有存这个值',
    "k1-4.receivable-rje-net": '按页面当前数据现算，后端没有存这个值',
    "k1-4.bad-debt-aje-net": '按页面当前数据现算，后端没有存这个值',
    "k1-4.publish-and-sync": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-4.push-to-a13": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-4.sync-from-adjustment-module": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-5.row": '按页面当前数据现算，后端没有存这个值',
    "k1-5.row-2": '按页面当前数据现算，后端没有存这个值',
    "k1-5.row-3": '按页面当前数据现算，后端没有存这个值',
    "k1-5.import-top-from-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-5.import-post-payment-from-ledger": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-5.apply-b19-match": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-6.k18-combo-consistency": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-6.sync-combos-from-k18": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-6.pull-k2-rates-from-k18-sheet": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-6.completion-score": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.k1-has-significant-increase": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.k1-has-low-credit-risk": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.k1-has-credit-impairment": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.recalc-row": '按页面当前数据现算，后端没有存这个值',
    "k1-7.inconsistent-rows": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.stage-migration-warnings": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-7.apply-from-k12-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-7.apply-from-k110": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-7.build-inconsistency-adj-drafts": '按页面当前数据现算，后端没有存这个值',
    "k1-8.expected": '按页面当前数据现算，后端没有存这个值',
    "k1-8.diff": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-8.ecl": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k1-8.aging-loss": '测算值由页面按录入数据现算，后端没有存测算结果',
    "k1-8.sum-lines": '按页面当前数据现算，后端没有存这个值',
    "k1-8.diff-alert": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-8.pull-balances-from-k1-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-9.reversal-total": '按页面当前数据现算，后端没有存这个值',
    "k1-9.writeoff-total": '按页面当前数据现算，后端没有存这个值',
    "k1-9.reversal-consistency-warning": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-9.writeoff-consistency-warning": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-9.import-from-k13": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-9.sync-related-party-from-k11": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-10.row": '按页面当前数据现算，后端没有存这个值',
    "k1-10.sync-audited-from-net": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-10.subtotal": '按页面当前数据现算，后端没有存这个值',
    "k1-10.provision-reconciliation": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-10.import-from-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-10.import-post-payment-from-ledger": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-10.sync-stages-to-k17": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-11.recalc-k1-related-party-row": '按页面当前数据现算，后端没有存这个值',
    "k1-11.book-value-of": '按页面当前数据现算，后端没有存这个值',
    "k1-11.k1-related-party-subtotal": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-11.row-balance-gap": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-11.merge-related-party-from-k1-detail": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-11.k1-missing-related-parties": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-11.match-k1-related-party-from-registry": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-12.k1-sampling-population": '按页面当前数据现算，后端没有存这个值',
    "k1-12.check-ratios": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-12.low-ratio-warnings": '核对与勾稽结果由页面按当前数据现算，后端没有存结果',
    "k1-12.sample-size-deviation": '按页面当前数据现算，后端没有存这个值',
    "k1-12.is-k1-voucher-row-checks-complete": '按页面当前数据现算，后端没有存这个值',
    "k1-12.apply-from-k1-sheets": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-12.apply-from-k1-large-amount": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "k1-12.build-abnormal-adj-drafts": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.aging-tie-out": '按页面当前数据现算，后端没有存这个值',
    "note.nature-tie-out": '按页面当前数据现算，后端没有存这个值',
    "note.provision-tie-out": '按页面当前数据现算，后端没有存这个值',
    "note.recalc-top5-proportions": '按页面当前数据现算，后端没有存这个值',
    "note.recompute-stage-ecl-rows": '按页面当前数据现算，后端没有存这个值',
    "note.refresh-from-sources": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.sync-to-notes": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.aging-tie-out-2": '按页面当前数据现算，后端没有存这个值',
    "note.method-tie-out": '按页面当前数据现算，后端没有存这个值',
    "note.balance-stage-tie-out": '按页面当前数据现算，后端没有存这个值',
    "note.provision-tie-out-2": '按页面当前数据现算，后端没有存这个值',
    "note.update-individual-row": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.refresh-from-sources-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
    "note.sync-to-notes-2": '页面按当前数据带入、汇总或联动，后端没有存这个值',
}

#: K1 登记（登记进 ``formula_subjects.SUBJECTS["K1"].bindings`` 后指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
