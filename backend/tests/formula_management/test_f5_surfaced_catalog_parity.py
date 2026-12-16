# -*- coding: utf-8 -*-
"""F5 营业成本公式元数据 parity 守卫（spec formula-center-subject-rollout 批 2，新建；F5 此前没有守卫）。

条目来自 ``backend/data/formula_meta/f5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 F5 的数据表与科目专有判据。

科目专有判据：
- F5 是损益类（6401）：没有期初 / 期末余额，全部条目按「本期审定 ↔ 上期审定」口径钉，
  引擎里没有贷方科目余额公式（与 D7 / F4 守卫的「期初 + 贷 − 借」判据相反）；
- 宿主 ``GtF5CostOfSales`` 的 ``currentSheet`` 只做 ``name.match(/(F5A|F5-\\d+)/)``，
  后端 ``resolve_f5_sheet_code`` 逐行移植；
- F5 没有附注页签、没有值来源写入方（``BINDINGS = ()``、49 条全部 REALTIME）。

「无计算」登记在 :mod:`subject_guard_registry`（``F5_NO_COMPUTATION``，spec formula-center-subject-rollout
批 2 主会话迁入）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.f5_formula_instance import resolve_f5_sheet_code
from app.services.formula_hub.f5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import F5_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useF5CosOfFormulaEngine.ts",
}
#: 页签 → 页面组件（GtF5CostOfSales 按 currentSheet 分发；F5A 走循环共用程序表；F5 没有附注页签）
SHEET_TAB = {
    "F5A": "shared/CycleTabProcedure.vue",
    "F5-1": "f5-cost-of-sales/F5TabAdjudication.vue",
    "F5-2": "f5-cost-of-sales/F5TabMonthlyDetail.vue",
    "F5-3": "f5-cost-of-sales/F5TabOtherCost.vue",
    "F5-4": "f5-cost-of-sales/F5TabAdjustment.vue",
    "F5-5": "f5-cost-of-sales/F5TabComparison.vue",
    "F5-6": "f5-cost-of-sales/F5TabQuantityRecon.vue",
    "F5-7": "f5-cost-of-sales/F5TabCostRollforward.vue",
    "F5-8": "f5-cost-of-sales/F5TabMajorAdjustment.vue",
}
HOST = "GtF5CostOfSales.vue"
#: 跨表计算容器：毛利率分析、月度合计勾稽、倒轧勾稽都在跨表 composable 里，每张表都共用
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useF5CrossSheet.ts"})
#: F5 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：已迁 subject_guard_registry.F5_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = F5_NO_COMPUTATION
#: F5 没有附注页签 ⇒ 无共用映射
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="F5",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

_ENGINE = PREFIX + "composables/useF5CosOfFormulaEngine.ts"
_ADJ = PREFIX + "composables/useF5Adjudication.ts"
_CROSS = PREFIX + "composables/useF5CrossSheet.ts"
_MONTHLY = PREFIX + "composables/useF5MonthlyDetail.ts"
_OTHER = PREFIX + "composables/useF5OtherCost.ts"
_COMPARE = PREFIX + "composables/useF5Comparison.ts"
_QTY = PREFIX + "composables/useF5QuantityRecon.ts"
_ROLLFWD = PREFIX + "composables/useF5CostRollforward.ts"
_ADJ_TAB = PREFIX + "f5-cost-of-sales/F5TabAdjustment.vue"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
#: 每条的第一项是单行原文（变异检验改它），多行实现放后面（规范化空白后比对）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── F5-1 审定表（损益类：本期 ↔ 上期，无期初期末余额）──
    "f5-1.row-change-rate": [
        ("÷ 上期审定", "changeRate: calcChangeRate(currentAdjusted, priorAdjusted),", ("computeRow", _ADJ)),
        ("÷ 上期审定", "return ((current - prior) / prior) * 100", ("calcChangeRate", _ENGINE)),
    ],
    "f5-1.adjusted-amount": [
        ("+ 账项调整 + 重分类调整", "return unadjusted + aje + rje", None),
        ("+ 账项调整 + 重分类调整", "const currentAdjusted = calcAdjustedAmount(stored.currentUnadjusted, stored.currentAje,",
         ("computeRow", _ADJ)),
    ],
    "f5-1.change-amount": [
        ("本期审定 − 上期审定", "return current - prior", None),
        ("本期审定 − 上期审定", "const changeAmount = calcChangeAmount(currentAdjusted, priorAdjusted)",
         ("computeRow", _ADJ)),
    ],
    "f5-1.change-rate": [
        ("÷ 上期审定", "return ((current - prior) / prior) * 100", None),
    ],
    "f5-1.subtotal": [
        ("主营业务成本小计 + 其他业务成本小计", "return values.reduce((s, v) => s + v, 0)", None),
    ],
    "f5-1.subtotal-row": [
        ("逐列求和后再按同一公式", "currentUnadjusted: calcSubtotal(rows.map((r) => r.currentUnadjusted)),", None),
        ("按同一公式算审定", "const row = computeRow(stored)", ("computeSubtotalRow", _ADJ)),
    ],
    "f5-1.variance": [
        ("− 试算平衡表数（6401）",
         "Math.round((grandTotal.value.currentAdjusted - trialBalanceAmount.value) * 100) / 100,", None),
    ],
    "f5-1.prior-tb-check": [
        ("− 上期试算平衡表数（6401）",
         "Math.round((grandTotal.value.priorAdjusted - priorTrialBalanceAmount.value) * 100) / 100,", None),
    ],
    "f5-1.gross-profit-analysis": [
        ("÷ 营业收入审定", "const grossMargin = calcGrossMargin(revenue, cost)", ("grossProfitAnalysis", _CROSS)),
        ("÷ 营业收入审定", "export function calcGrossMargin(revenue: number, cost: number): number | 'N/A' {",
         ("calcGrossMargin", _ENGINE)),
    ],
    "f5-1.significant-changes": [
        ("≥ 30%", "if (Math.abs(row.changeRate) < F5_ADJ_CHANGE_RATE_THRESHOLD) return", None),
        ("≥ 30%", "const F5_ADJ_CHANGE_RATE_THRESHOLD = 30", ("F5_ADJ_CHANGE_RATE_THRESHOLD", _ADJ)),
    ],
    "f5-1.pending-sync-count": [
        ("还没有的品种数", ").filter((c) => !existing.has(c.product)).length", None),
        ("还没有的品种数", "const existing = new Set(mainBusinessRows.value.map((r) => r.label.trim()).filter(Boolean))", None),
    ],
    # ── F5-2 月度明细 ──
    "f5-2.row-audited": [
        ("+ 本期 AJE + 本期 RJE", "const currentAudited = calcAdjustedAmount(currentUnaudited, stored.currentAje, stored.currentRje)",
         None),
        ("+ 本期 AJE + 本期 RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
    ],
    "f5-2.sum-monthly-current-unaudited": [
        ("Σ 各月发生额（1~12月）",
         "return acc + r.months.reduce((s: number, m: any) => s + parseNum(m), 0)", None),
    ],
    "f5-2.total-row": [
        ("Σ 各品种行逐月、逐列求和", "currentAje += row.currentAje", None),
        ("按同一公式重算审定", "const currentAudited = calcAdjustedAmount(currentUnaudited, currentAje, currentRje)", None),
    ],
    "f5-2.monthly-vs-adjudication-diff": [
        ("↔ F5-1 主营业务成本未审合计",
         "Math.round((monthlyTotal.value - f5MainUnadjusted.value) * 100) / 100,", None),
    ],
    "f5-2.ratio-row": [
        ("÷ 全年合计 × 100%", "months: total.months.map((m) => (base === 0 ? 'N/A' as const : (m / base) * 100)),", None),
    ],
    "f5-2.significant-changes": [
        ("≥ 30%", "return rates.some((r) => typeof r === 'number' && Math.abs(r) >= F5_MONTHLY_CHANGE_RATE_THRESHOLD)", None),
        ("≥ 30%", "const F5_MONTHLY_CHANGE_RATE_THRESHOLD = 30", ("F5_MONTHLY_CHANGE_RATE_THRESHOLD", _MONTHLY)),
    ],
    # ── F5-3 其他业务成本 ──
    "f5-3.row-audited": [
        ("+ 本期 AJE + 本期 RJE", "const currentAudited = calcAdjustedAmount(", ("computeF5OtherCostRow", _OTHER)),
        ("+ 本期 AJE + 本期 RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
    ],
    "f5-3.structure-ratio": [
        ("÷ 其他业务成本审定合计 × 100%",
         "currentAuditedTotal === 0 ? 'N/A' : (currentAudited / currentAuditedTotal) * 100,", None),
    ],
    "f5-3.change-rate": [
        ("变动为 0 记 0、为正记 100%、为负记 −100%", "if (changeAmount === 0) return 0", None),
        ("变动为 0 记 0、为正记 100%、为负记 −100%", "return (changeAmount / priorAudited) * 100", None),
    ],
    "f5-3.total-row": [
        ("Σ 各项目行逐列求和", "currentUnaudited += row.currentUnaudited", None),
        ("按同一公式重算审定", "const currentAudited = calcAdjustedAmount(currentUnaudited, currentAje, currentRje)", None),
    ],
    "f5-3.significant-changes": [
        ("≥ 30%", "return typeof row.changeRate === 'number'", None),
        ("≥ 30%", "const F5_OTHER_COST_CHANGE_RATE_THRESHOLD = 30", ("F5_OTHER_COST_CHANGE_RATE_THRESHOLD", _OTHER)),
    ],
    # ── F5-8 重大调整核查（净额函数 computeF5MajorAdjRow 在 useF5MajorAdjustment，供本表判断超重要性）──
    "f5-8.net-amount": [
        ("借方金额 − 贷方金额", "netAmount: stored.debitAmount - stored.creditAmount,", None),
    ],
    "f5-4.totals": [
        ("Σ 借方金额、Σ 贷方金额", "const totalDebit = computed(() => calcSubtotal(rows.value.map((r) => parseNum(r.debitAmount))))",
         None),
        ("Σ 贷方金额", "const totalCredit = computed(() => calcSubtotal(rows.value.map((r) => parseNum(r.creditAmount))))", None),
    ],
    "f5-4.balanced": [
        ("|Σ 借方金额 − Σ 贷方金额| < 0.01",
         "const isBalanced = computed(() => isDebitCreditBalanced(rows.value.map((r) => parseNum(r.debitAmount)), "
         "rows.value.map((r) => parseNum(r.creditAmount))))", None),
        ("< 0.01", "return Math.abs(d - c) < 0.01", ("isDebitCreditBalanced", _ENGINE)),
    ],
    # ── F5-5 与上年度比较分析 ──
    "f5-5.qty-unit-change": [
        ("数量变动 = 本期数量 − 上期数量", "const qtyChange = calcChangeAmount(stored.currentQty, stored.priorQty)", None),
        ("单价变动 = 本期单价 − 上期单价",
         "const unitCostChange = calcChangeAmount(stored.currentUnitCost, stored.priorUnitCost)", None),
        ("本期数量 − 上期数量", "return current - prior", ("calcChangeAmount", _ENGINE)),
    ],
    "f5-5.f5-comparison-row": [
        ("数量 × 平均单位成本", "const currentTotalCost = stored.currentQty * stored.currentUnitCost", None),
    ],
    "f5-5.qty-unit-change-rate": [
        ("÷ 上期 × 100%", "return (change / prior) * 100", ("calcF5ComparisonChangeRate", _COMPARE)),
        ("÷ 上期", "qtyChangeRate: calcF5ComparisonChangeRate(qtyChange, stored.priorQty),", None),
    ],
    "f5-5.change-amount": [
        ("本期 − 上期", "return current - prior", None),
    ],
    "f5-5.f5-comparison-change-rate": [
        ("变动额 ÷ 上期", "return (change / prior) * 100", None),
        ("变动额 ÷ 上期", "totalCostChangeRate: calcF5ComparisonChangeRate(totalCostChange, priorTotalCost),",
         ("buildF5ComparisonTotal", _COMPARE)),
    ],
    "f5-5.total-row": [
        ("变动额 = 本期合计 − 上期合计", "const totalCostChange = calcChangeAmount(currentTotalCost, priorTotalCost)", None),
        ("÷ 上期合计 × 100%", "totalCostChangeRate: calcF5ComparisonChangeRate(totalCostChange, priorTotalCost),", None),
    ],
    "f5-5.significant-changes": [
        ("≥ 30%", "&& Math.abs(row.totalCostChangeRate) >= F5_COMPARISON_CHANGE_RATE_THRESHOLD", None),
        ("≥ 30%", "const F5_COMPARISON_CHANGE_RATE_THRESHOLD = 30",
         ("F5_COMPARISON_CHANGE_RATE_THRESHOLD", _COMPARE)),
    ],
    # ── F5-6 数量核对 ──
    "f5-6.product-diff": [
        ("销售数量 − 结转成本数量", "diff: diffSeries(sales, cost),", ("computeF5QtyProduct", _QTY)),
        ("销售数量 − 结转成本数量", "return salesQty - costQty", ("calcQuantityVariance", _ENGINE)),
    ],
    "f5-6.plant-subtotal": [
        ("Σ 分厂内各产品销售 / 结转数量", "const sales = sumSeries(products.map((p) => p.sales))", None),
    ],
    "f5-6.grand-total": [
        ("Σ 各分厂销售 / 结转数量", "const sales = sumSeries(plants.map((p) => p.sales))", None),
    ],
    "f5-6.significant-diffs": [
        ("|全年差异| > 0", "if (Math.abs(prod.diff.total) > F5_QTY_DIFF_THRESHOLD) {", None),
    ],
    # ── F5-7 成本倒轧 ──
    "f5-7.f57-direct-material": [
        ("+ 本期购入 + 其他增加", "return opening + purchaseNet + otherIncrease - closing - otherIssue", None),
    ],
    "f5-7.f57-production-cost": [
        ("直接材料 + 直接人工 + 制造费用 + 专用工模具",
         "return directMaterial + directLabor + overhead + specialTooling", None),
    ],
    "f5-7.f57-finished-goods-cost": [
        ("+ 期初在产品 − 期末在产品", "return productionCost + openingWIP - closingWIP", None),
    ],
    "f5-7.f57-main-business-cogs": [
        ("+ 期初产成品 + 其他增加", "return finishedCost + openingFG + fgOtherIncrease - closingFG - selfUse - internalUse",
         None),
    ],
    "f5-7.input-row-audited": [
        ("未审数 + 调整（重分类）", "const audited = unadjusted + aje", None),
        ("重分类按 0 处理", "audited: calcAdjustedAmount(unadjusted, ajeVal, 0),", None),
    ],
    "f5-7.rollforward-vs-adjudication-diff": [
        ("↔ F5-1 审定合计", "Math.round((rollforwardCOGS.value - f5TotalAdjusted.value) * 100) / 100,", None),
    ],
    "f5-7.materiality-check": [
        ("重要性未配置时 > 0.01", "if (m <= 0) return v > 0.01", None),
        ("> 重要性水平", "return v > m", None),
    ],
    # ── F5-8 重大调整核查 ──
    "f5-8.totals": [
        ("Σ 借方金额、Σ 贷方金额",
         "const totalDebit = computed(() => calcSubtotal(storedRows.value.map((r) => r.debitAmount)))", None),
        ("Σ 贷方金额", "const totalCredit = computed(() => calcSubtotal(storedRows.value.map((r) => r.creditAmount)))", None),
        ("任一有值的行数", "r.itemContent.trim() || r.voucherNo.trim() || r.debitAmount || r.creditAmount,", None),
    ],
    "f5-8.exceeds-materiality": [
        ("MAX(借方, 贷方) > 重要性水平",
         "return Math.abs(row.netAmount) > m || Math.max(row.debitAmount, row.creditAmount) > m", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}


#: 宿主模板里 ``currentSheet === 'X'`` 分支的分发键
_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "f5FormulaSheets.ts"), "F5_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主模板里 ``currentSheet === 'X'`` 的分发键（script 里用的是 ``currentSheet.value``，不会混进来）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))


# ── 科目专有判据 ─────────────────────────────────────────────────────────────


_LABEL_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:'\"]+))\s*:\s*'([^']*)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值都是字符串字面量）。"""
    text = _read(COMPOSABLES / "f5FormulaSheets.ts")
    body = text[text.index("{", text.index("F5_FORMULA_SHEET_MAP")) + 1:]
    body = body[:body.index("\n}")]
    return {(m.group(1) or m.group(2)): m.group(3) for m in _LABEL_PAIR_RE.finditer(body)}


def test_roster_default_labels_resolve_to_their_keys():
    """页签清单的每个默认页签名，经后端页签解析都回到自己的键（指南 G4）。"""
    labels = _roster_labels()
    assert set(labels) == _roster(), labels
    wrong = {key: resolve_f5_sheet_code(label) for key, label in labels.items()
             if resolve_f5_sheet_code(label) != key}
    assert not wrong, f"默认页签名解析不回自己的键：{wrong}"


def test_sheet_resolver_is_ported_from_host_current_sheet():
    """``resolve_f5_sheet_code`` 移植自宿主 ``currentSheet``：宿主判定写法变了要同步改后端移植。

    宿主只有 ``name.match(/(F5A|F5-\\d+)/)`` 一条判定，没有附注 / 目录分支；
    无匹配（底稿目录、GT_Custom、空名）一律返回空串。"""
    host = sk.code_only(_read(WP / HOST))
    assert "name.match(/(F5A|F5-\\d+)/)" in host, "宿主 currentSheet 判定变了，同步改 resolve_f5_sheet_code"
    cases = {
        "营业成本实质性程序表F5A": "F5A",
        "营业务成本审定表F5-1": "F5-1",
        "成本倒轧表F5-7": "F5-7",
        "重大调整核查表F5-8": "F5-8",
        "主营业务成本月度明细表F5-12": "F5-12",
        "F5A": "F5A",
        "底稿目录": "",
        "GT_Custom": "",
        "修订说明": "",
        "": "",
        None: "",
        "审定表F5-１": "",
    }
    got = {name: resolve_f5_sheet_code(name) for name in cases}
    assert got == cases


def test_f5_has_no_credit_balance_formula():
    """F5 是损益类（6401）：引擎里没有贷方科目「期初 + 贷 − 借」余额公式（那是负债类口径）；
    审定口径只有「未审 + AJE + RJE」与倒轧链。"""
    engine = sk.code_only(_read(WP / "composables/useF5CosOfFormulaEngine.ts"))
    assert "return opening + credit - debit" not in engine
    assert "return unadjusted + aje + rje" in engine


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 F5 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/f5.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()