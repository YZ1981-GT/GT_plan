# -*- coding: utf-8 -*-
"""D7 合同负债公式元数据 parity 守卫（spec formula-center-subject-rollout 批 1，改写自 2026-12-13 的静态目录版）。

条目来自 ``backend/data/formula_meta/d7.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 D7 的数据表与科目专有判据。

科目专有判据（保留自静态目录版）：D7-2 期末余额是贷方科目口径「期初 + 贷方 − 借方」。
"""
from __future__ import annotations

from pathlib import Path

from app.routers.wp_surfaced_d import D7_SHARED_SHEETS
from app.services.formula_hub.d7_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import D7_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD7FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "shared/classAdjudicationModel.ts",
}
#: 页签 → 页面组件（GtD7ContractLiabilities 按 currentSheet 分发）
SHEET_TAB = {
    "D7A": "d7/D7TabProcedure.vue",
    "D7-1": "d7/D7TabAdjudication.vue",
    "D7-2": "d7/D7TabDetail.vue",
    "D7-3": "d7/D7TabAdjustment.vue",
    "D7-4": "d7/D7TabAnalysis.vue",
    "D7-5": "d7/D7TabLongTerm.vue",
    "D7-6": "d7/D7TabRelatedParty.vue",
    "D7-7": "d7/D7TabVoucherCheck.vue",
    "附注上市": "d7/D7TabDisclosure.vue",
    "附注国企": "d7/D7TabDisclosure.vue",
}
HOST = "GtD7ContractLiabilities.vue"
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD7CrossSheet.ts"})

CFG = sk.SubjectGuardConfig(
    subject="D7",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=D7_NO_COMPUTATION,
    shared_sheets=D7_SHARED_SHEETS,
    declaration_file=None,
)

_ENGINE = PREFIX + "composables/useD7FormulaEngine.ts"
_CLASS = PREFIX + "composables/shared/classAdjudicationModel.ts"
_TCR = PREFIX + "composables/templateChangeRate.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D7-1 审定表 ──
    "d7-1.audited": [("未审 + 账项调整(AJE) + 重分类调整(RJE)", "audited: unadjusted + aje + rje", ("amounts", _CLASS))],
    "d7-1.subtotal": [("Σ 明细行", "values.reduce((sum, v) => sum + v, 0)", None)],
    "d7-1.contract-liability-total": [("小计 − 计入其他非流动负债的合同负债",
                                       "total: minusTotals(subtotal, totalOf([deduction]))", None)],
    "d7-1.change-amount": [("期末审定 − 期初审定", "return current - prior", None)],
    "d7-1.change-rate": [
        ("变动额 ÷ 期初审定", "changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited)", None),
        ("变动额 ÷ 期初审定", "return (current - prior) / prior", ("calcTemplateChangeRate", _TCR)),
    ],
    "d7-1.trial-balance-diff": [("按账龄合计 − 试算平衡表数(2205)",
                                 "model.value.aging.total.current.audited - trialBalanceAmount.value", None)],
    "d7-1.cross-validation": [("按性质合计 − 按账龄合计", "const diff = natureTotal - agingTotal", None)],
    # ── D7-2 明细表 ──
    "d7-2.credit-end-balance": [("期初 + 贷方发生 − 借方发生", "return opening + credit - debit", None)],
    "d7-2.end-unadjusted": [("期末余额 + 被审计单位重分类", "const endUnadjusted = endBalance + row.entityReclass", None)],
    "d7-2.audited-amount": [("未审 + AJE + RJE", "return unadjusted + aje + rje", None)],
    "d7-2.tb-check": [("− 试算平衡表数(2205)", "priorAudited: total.priorAudited - tbPrior", None),
                      ("− 试算平衡表数(2205)", "endAudited: total.endAudited - tbCurrent", None)],
    # ── D7-3 调整分录 ──
    "d7-3.balanced": [("Σ 借方金额 = Σ 贷方金额", "Math.abs(debitTotal.value - creditTotal.value) <= 0.01", None)],
    # ── D7-4 分析表 ──
    "d7-4.change-rate": [("(期末 − 期初) ÷ 期初", "return (current - prior) / prior", None),
                         ("期初=0 → 'N/A'", "if (prior === 0) return 'N/A'", None)],
    "d7-4.debit-split-diff": [("试算表借方发生额 − Σ 借方分拆行金额", "return debitTotal.value - rowsSum", None)],
    "d7-4.credit-split-diff": [("试算表贷方发生额 − Σ 贷方分拆行金额", "return creditTotal.value - rowsSum", None)],
    "d7-4.top10-concentration": [("÷ 明细期末审定合计", "return top10Sum / totalEndAudited", None)],
    "d7-4.high-concentration": [("> 50%", "return top10Concentration.value > 0.5", None)],
    "d7-4.d4-revenue-reconcile": [("D7 本期借方发生额合计 − D4 收入审定数", "const diff = d7 - d4", None)],
    # ── D7-5 / D7-6 / D7-7 ──
    "d7-5.subtotal": [("Σ D7-5 各行期末余额", "values.reduce((sum, v) => sum + v, 0)", None)],
    "d7-5.d72-long-term-total": [("D7-2 账龄>1年合计",
                                  "detailRows.reduce((sum, r) => sum + sumOverOneYear(r, overKeys), 0)", None)],
    "d7-5.disposal-summary": [("按处置结论分组计数",
                               "counts[row.disposalConclusion] = (counts[row.disposalConclusion] || 0) + 1", None)],
    "d7-6.credit-end-balance": [("期初 + 贷方发生 − 借方发生", "return opening + credit - debit", None)],
    "d7-7.abnormal-rate": [("异常笔数 ÷ 已检查笔数", "return abnormalCount.value / checkedCount.value", None)],
}
PIN_EXEMPT: dict[str, str] = {}


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "d7FormulaSheets.ts"), "D7_FORMULA_SHEET_MAP")


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    read=_read,
)))


def test_host_known_sheets_derive_from_roster():
    """宿主 KNOWN_HTML_SHEETS 由页签清单派生（主入口 D7 另加），不再手写一份。"""
    host = _read(WP / HOST)
    assert "new Set(['D7', ...Object.keys(D7_FORMULA_SHEET_MAP)])" in host
    assert set(SHEET_TAB) == _roster()


def test_d7_2_credit_end_balance_formula():
    """D7-2 贷方科目期末 = 期初 + 贷方 − 借方（非借方科目公式）：元数据与引擎同口径。"""
    e = {m["id"]: m for m in sk.load_meta("D7")}["d7-2.credit-end-balance"]
    assert "贷方发生 − 借方发生" in e["formula"], e["formula"]
    block = sk.definition_block(CFG, "calcCreditEndBalance", _ENGINE, read=_read)
    assert "credit - debit" in sk.code_only(block)
