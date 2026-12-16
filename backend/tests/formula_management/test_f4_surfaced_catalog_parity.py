# -*- coding: utf-8 -*-
"""F4 应付账款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 2，新建）。

条目来自 ``backend/data/formula_meta/f4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 F4 的数据表与科目专有判据。

科目专有判据：
- 页签解析 ``f4_formula_instance.resolve_f4_sheet_code`` 移植自宿主 ``currentSheet``：宿主判定写法变了即打红；
  页签清单的每个默认页签名都要解析回自己的键；
- F4-2 期末余额是贷方科目口径「期初 + 贷方 − 借方」；F4-1 变动率期初为 0 时与模板 K 列同式（0 / 1 / N/A）；
- 值来源库没有 F4 记录时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.f4_formula_instance import resolve_f4_sheet_code
from app.services.formula_hub.f4_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import F4_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useF4AccPayFormulaEngine.ts",
    COMPOSABLES / "f4AgingModel.ts",
}
#: 页签 → 页面组件（GtF4AccountsPayable 按 currentSheet 分发；F4A 走循环共用程序表）
SHEET_TAB = {
    "F4A": "shared/CycleTabProcedure.vue",
    "F4-1": "f4-accounts-payable/F4TabAdjudication.vue",
    "F4-2": "f4-accounts-payable/F4TabDetail.vue",
    "F4-3": "f4-accounts-payable/F4TabAdjustment.vue",
    "F4-4": "f4-accounts-payable/F4TabSubstantiveAnalysis.vue",
    "F4-5": "f4-accounts-payable/F4TabLongOutstanding.vue",
    "F4-6": "f4-accounts-payable/F4TabRelatedParty.vue",
    "F4-7": "f4-accounts-payable/F4TabUnrecordedCheck.vue",
    "F4-8": "f4-accounts-payable/F4TabVoucherCheck.vue",
    "F4-9": "f4-accounts-payable/F4TabSupplierFinancing.vue",
    "附注上市": "f4-accounts-payable/F4TabDisclosureListed.vue",
    "附注国企": "f4-accounts-payable/F4TabDisclosureSOE.vue",
}
HOST = "GtF4AccountsPayable.vue"
#: F4 没有 crossSheet 模块，跨表容器只有宿主
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: F4 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：已迁 subject_guard_registry.F4_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = F4_NO_COMPUTATION
#: 两版附注计算不同（上市按性质、国企按账龄），各有条目，不共用（只有「账龄超过 1 年的重要应付账款」一条挂两张表）
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="F4",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

_ENGINE = PREFIX + "composables/useF4AccPayFormulaEngine.ts"
_AGING = PREFIX + "composables/f4AgingModel.ts"
_ADJ = PREFIX + "composables/useF4Adjudication.ts"
_DETAIL = PREFIX + "composables/useF4Detail.ts"
_LONG = PREFIX + "composables/useF4LongOutstanding.ts"
_RP = PREFIX + "composables/useF4RelatedParty.ts"
_UNREC = PREFIX + "composables/useF4UnrecordedCheck.ts"
_VOUCHER = PREFIX + "composables/useF4VoucherCheck.ts"
_SOE = PREFIX + "composables/useF4DisclosureSOE.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
#: 每条的第一项尽量取单行代码片段（标准用例的变异检验只改第一项，跨行片段会被跳过）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── F4-1 审定表 ──
    "f4-1.audited": [("未审 + AJE + RJE", "return unadjusted + aje + rje", None),
                     ("未审 + AJE + RJE", "const openingAdjusted = calcAdjustedAmount(", ("computeF4AdjudicationRow", _ADJ))],
    "f4-1.change-amount": [("期末审定 − 期初审定", "const changeAmount = closingAdjusted - openingAdjusted", None)],
    "f4-1.change-rate": [
        ("变动额 ÷ 期初审定", "return changeAmount / openingAdjusted", None),
        ("变动额 ÷ 期初审定", "changeRate: calcF4ChangeRate(openingAdjusted, changeAmount),", ("computeF4AdjudicationRow", _ADJ)),
    ],
    "f4-1.subtotal": [
        ("Σ 各性质行", "return values.reduce((s, v) => s + v, 0)", None),
        ("Σ 各性质行 / Σ 各账龄行", "openingUnadjusted: calcSubtotal(rows.map((item) => item.openingUnadjusted)),",
         ("subtotal", _ADJ)),
    ],
    "f4-1.cross-check": [
        ("按性质合计 ↔ 按账龄合计",
         "Math.abs(natureSubtotalRow.value.openingAdjusted - agingSubtotalRow.value.openingAdjusted)", None),
        ("按性质合计 ↔ 按账龄合计",
         "Math.abs(natureSubtotalRow.value.closingAdjusted - agingSubtotalRow.value.closingAdjusted)", None),
    ],
    "f4-1.tb-check": [("审定合计 − 试算平衡表数", "natureSubtotalRow.value.openingAdjusted - trialBalance.value.opening,", None),
                      ("审定合计 − 试算平衡表数", "natureSubtotalRow.value.closingAdjusted - trialBalance.value.closing,", None)],
    # ── F4-2 明细表 ──
    "f4-2.opening-audited": [
        ("+ 期初 AJE + 期初 RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
        ("期初未审 + 期初 AJE + 期初 RJE",
         "calcAuditedAmount(stored.openingUnadjusted, stored.openingAje, stored.openingRje", None),
    ],
    "f4-2.closing-balance": [
        ("期初 + 本期贷方 − 本期借方", "return opening + credit - debit", None),
        ("期初 + 本期贷方 − 本期借方",
         "calcCreditBalance(stored.openingUnadjusted, stored.currentCredit, stored.currentDebit",
         ("computeF4DetailRow", _DETAIL)),
    ],
    "f4-2.closing-unadjusted": [("期末余额 + 被审计单位重分类",
                                 "const closingUnadjusted = closingBalance + stored.entityReclassification", None)],
    "f4-2.closing-audited": [
        ("期末未审 + AJE + RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
        ("期末未审 + AJE + RJE", "calcAuditedAmount(closingUnadjusted, stored.closingAje, stored.closingRje", None),
        ("期末未审 + AJE + RJE", "const calcAuditedAmount = calcAdjustedAmount", ("calcAuditedAmount", _ENGINE)),
    ],
    "f4-2.abnormal-rows": [
        ("期后付款 − |审定数| ≥ 0.01", "stored.subsequentPayment - Math.abs(closingAdjusted) >= 0.01,",
         ("computeF4DetailRow", _DETAIL)),
        ("≥ 0.01", "return Math.abs(agingTotal - closingBalance) < 0.01", ("calcAgingCrossCheck", _ENGINE)),
        ("|账龄合计 − 期末未审| ≥ 0.01",
         "unadjustedAgingMismatch: !calcAgingCrossCheck(unadjustedAgingTotal, closingUnadjusted),",
         ("computeF4DetailRow", _DETAIL)),
        ("|审定账龄合计 − 审定数| ≥ 0.01", "auditedAgingMismatch: !calcAgingCrossCheck(auditedAgingTotal, closingAdjusted),",
         ("computeF4DetailRow", _DETAIL)),
    ],
    "f4-2.subtotal": [("Σ 各明细行", "openingUnadjusted: calcSubtotal(rows.value.map((r) => r.openingUnadjusted)),", None)],
    # ── F4-3 调整分录 ──
    "f4-3.balanced": [("|Σ 借方金额 − Σ 贷方金额| < 0.01",
                       "const isBalanced = computed(() => Math.abs(totalDebit.value - totalCredit.value) < 0.01)", None)],
    # ── F4-4 实质性分析 ──
    "f4-4.purchases": [("主营业务成本 + 期末存货 − 期初存货",
                        "return operatingCost + closingInventory - openingInventory", None)],
    "f4-4.payable-turnover": [
        ("采购成本 ÷ 平均应付账款",
         "return calcF4Purchases(operatingCost, openingInventory, closingInventory) / averagePayable", None),
        ("平均应付账款", "const averagePayable = (openingPayable + closingPayable) / 2", None),
    ],
    "f4-4.payment-days": [("365 ÷ 应付账款周转率", "return 365 / turnover", None)],
    "f4-4.industry-difference": [("企业周转率 − 同行业平均周转率",
                                  "currentTurnover == null ? null : currentTurnover - input.currentIndustryTurnover,", None)],
    "f4-4.top-change-amount": [
        ("本期余额 − 上期余额", "return current - prior", ("calcChangeAmount", _ENGINE)),
        ("本期余额 − 上期余额", "changeAmount: calcChangeAmount(row.currentBalance, row.priorBalance),", None),
    ],
    "f4-4.top-change-rate": [
        ("(本期 − 上期) ÷ 上期", "return ((current - prior) / prior) * 100", ("calcChangeRate", _ENGINE)),
        ("(本期 − 上期) ÷ 上期",
         "isHighChange: row.changeRate !== 'N/A' && Math.abs(row.changeRate) > CHANGE_THRESHOLD,", None),
    ],
    "f4-4.top-creditors-subtotal": [
        ("变动 = 期末 − 上年末", "const changeAmount = currentBalance - priorBalance", None),
        ("Σ 前十名期末", "const currentBalance = calcSubtotal(topCreditors.value.map((row) => row.currentBalance))", None),
        ("比例 = 变动 ÷ 上年末", "changeRate: calcChangeRate(currentBalance, priorBalance),", None),
    ],
    # ── F4-5 长期挂账检查 ──
    "f4-5.summary": [
        ("Σ 期末余额", "closingTotal: calcSubtotal(rows.value.map((row) => row.closingBalance)),", None),
        ("调整 = Σ(审定金额 − 期末余额)", "const adjustmentAmount = auditedAmount - closingBalance", ("computeRow", _LONG)),
        ("无法支付 / 涉及诉讼 = Σ 对应行审定金额",
         "rows.value.filter((row) => row.unableToPay === '是').map((row) => row.auditedAmount),", None),
    ],
    "f4-5.high-risk": [
        ("⇒ 高风险", "if (stored.unableToPay === '是' || stored.litigation === '是' || hasOverThree) {", None),
        ("含 3 年以上账龄", "const hasOverThree = labels.some((label) => aging.includes(label))", None),
    ],
    # ── F4-6 关联方检查 ──
    "f4-6.closing-balance": [
        ("期初余额 + 本期贷方 − 本期借方",
         "const closingBalance = calcCreditBalance(openingBalance, currentCredit, currentDebit)", None),
        ("期初余额 + 本期贷方 − 本期借方", "return opening + credit - debit", ("calcCreditBalance", _ENGINE)),
    ],
    "f4-6.concentration": [
        ("÷ 关联方期末余额合计 × 100%", "return (amount / total) * 100", ("calcConcentration", _ENGINE)),
        ("期末余额 ÷ 关联方期末余额合计", "const concentration = calcConcentration(closingBalance, totalClosing)", None),
    ],
    "f4-6.summary": [
        ("Σ 期初余额", "openingTotal: calcSubtotal(rows.value.map((row) => row.openingBalance)),", None),
        ("期末余额", "closingTotal: totalClosing.value,", None),
    ],
    "f4-6.detail-difference": [
        ("Σ(期末余额 − F4-2 期末余额)",
         "reconciliationDifference: calcSubtotal(rows.value.map((row) => row.reconciliationDifference)),", None),
        ("期末余额 − F4-2 期末余额", "const reconciliationDifference = closingBalance - sourceClosingBalance",
         ("computeRow", _RP)),
    ],
    "f4-6.high-risk": [
        ("期后付款 > 期末余额",
         "if (postPaymentAmount > Math.max(0, closingBalance) + TOLERANCE) riskFlags.push('期后付款超过期末余额')", None),
        ("期末余额为负", "if (closingBalance < -TOLERANCE) riskFlags.push('期末余额为负')", None),
    ],
    # ── F4-7 未入账检查 ──
    "f4-7.closing-balance": [
        ("期初余额 + 本期贷方 − 本期借方", "return opening + credit - debit", None),
        ("期初余额 + 本期贷方 − 本期借方",
         "calcCreditBalance(stored.openingBalance, stored.currentCredit, stored.currentDebit",
         ("computeF4UnrecordedRow", _UNREC)),
    ],
    "f4-7.average-payment-days": [("365 × 期末余额 ÷ 本期贷方", "? 365 * closingBalance / stored.currentCredit", None)],
    "f4-7.payment-difference": [
        ("期后付款金额 − 期末余额", "const difference = stored.postPaymentAmount - closingBalance", None),
        ("> 0 ⇒ 期后付款超过期末余额", "if (difference > TOLERANCE) riskFlags.push('期后付款超过期末余额')", None),
    ],
    "f4-7.estimated-amount": [("数量 × 合同不含税单价", "? stored.quantity * stored.contractUnitPrice", None)],
    "f4-7.estimate-voucher-check": [
        ("|暂估金额 − 凭证金额| ≥ 0.005",
         "if (Math.abs(estimatedAmount - stored.voucherAmount) >= TOLERANCE) riskFlags.push('暂估与凭证金额不一致')", None),
    ],
    "f4-7.section-subtotal": [
        ("平均付款期区 Σ 期末余额", "primaryTotal: calcSubtotal(rows.map((row) => row.closingBalance)),", None),
        ("暂估区 Σ 暂估金额 / 凭证金额", "primaryTotal: calcSubtotal(rows.map((row) => row.estimatedAmount)),", None),
        ("其余区 Σ 检查金额 / 应计入报告期金额",
         "reportPeriodTotal: calcSubtotal(rows.map((row) => row.reportPeriodAmount)),", None),
    ],
    "f4-7.candidate-adjustment": [
        ("Σ 暂估区应调整行(暂估金额 − 凭证金额)", ".map((row) => row.estimatedAmount - row.voucherAmount)),",
         ("calcSubtotalForSection", _UNREC)),
        ("+ Σ 其余区", "(sum, config) => sum + subtotals[config.key].value.adjustmentTotal,", None),
    ],
    # ── F4-8 应付账款检查 ──
    "f4-8.check-ratio": [
        ("÷ 账面发生额 × 100%",
         "ratio: bookAmount > 0 ? Math.round((checkedAmount / bookAmount) * 10000) / 100 : 0,", None),
        ("Σ 本区检查金额", "const debitTotal = computed(() => calcSubtotal(debitRows.value.map((r) => r.amount)))",
         ("debitTotal", _VOUCHER)),
    ],
    "f4-8.low-ratio": [("0 < 检查比例 < 50%", "return ratio > 0 && ratio < 50 ? 'ratio-low' : ''", None)],
    "f4-8.evidence-match": [("|银行回单金额 − 凭证金额| > 0.01", "Math.abs(row.bankAmount - row.amount) > TOLERANCE", None)],
    # ── F4-9 供应商融资检查 ──
    "f4-9.financing-difference": [("融资金额 − 本期采购金额",
                                   "return Math.round((financingAmount - purchaseAmount) * 100) / 100", None)],
    "f4-9.group-subtotal": [
        ("Σ 融资金额", "const financingAmount = calcSubtotal(list.map((r) => r.financingAmount))", None),
        ("差异 = 融资合计 − 采购合计", "difference: calcF4FinancingDifference(totalFinancing, totalPurchase),", None),
    ],
    "f4-9.over-purchase": [("融资金额 − 采购金额 > 0.005",
                            "if (financingAmount > 0 && purchaseAmount > 0 && financingAmount - purchaseAmount > TOLERANCE) {",
                            None)],
    # ── 附注（上市） ──
    "note.listed-nature-total": [
        ("Σ 按性质期末余额",
         "const natureClosingTotal = computed(() => calcSubtotal(natureRows.value.map((row) => row.closingBalance)))", None),
        ("上年年末余额",
         "const naturePriorTotal = computed(() => calcSubtotal(natureRows.value.map((row) => row.priorBalance)))", None),
    ],
    "note.listed-adjudication-check": [
        ("|按性质披露合计 − F4-1 审定合计| < 0.005",
         "Math.abs(natureClosingTotal.value - adjClosingTotal.value) < TOLERANCE,", None),
        ("上年年末各核一次", "Math.abs(naturePriorTotal.value - adjPriorTotal.value) < TOLERANCE,", None),
    ],
    "note.listed-over-one-year-total": [
        ("Σ 账龄超过 1 年的重要应付账款金额",
         "const agingTotal = computed(() => calcSubtotal(agingRows.value.map((row) => row.amount)))", None),
    ],
    # ── 附注（国企） ──
    "note.soe-aging-total": [
        ("Σ 按账龄期末余额",
         "const agingClosingTotal = computed(() => calcSubtotal(agingRows.value.map((row) => row.closingBalance)))", None),
        ("期初余额",
         "const agingOpeningTotal = computed(() => calcSubtotal(agingRows.value.map((row) => row.openingBalance)))", None),
    ],
    "note.soe-nature-check": [
        ("|按账龄披露合计 − F4-1 按性质审定合计| < 0.005",
         "Math.abs(agingClosingTotal.value - natureTotals.value.closing) < TOLERANCE,", None),
        ("期初各核一次", "Math.abs(agingOpeningTotal.value - natureTotals.value.opening) < TOLERANCE,", None),
    ],
    "note.soe-over-one-year-total": [
        ("Σ 起始天数 ≥ 366 天各账龄段期末余额", ".filter((row) => keys.has(row.rowKey))", None),
        ("起始天数 ≥ 366",
         "return (segments ?? []).filter((seg) => Number(seg?.dayFrom) >= 366).map((seg) => String(seg.key))",
         ("overOneYearKeys", _AGING)),
    ],
    "note.soe-important-check": [
        ("Σ 重要应付账款金额 − 1 年以上账龄合计 > 0.005",
         "importantTotal.value - overOneYearAgingTotal.value > 0.005,", None),
        ("Σ 重要应付账款金额",
         "const importantTotal = computed(() => calcSubtotal(importantRows.value.map((row) => row.amount)))",
         ("importantTotal", _SOE)),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主模板里 ``currentSheet === 'X'`` 分支的分发键（F4 宿主没有 KNOWN_HTML_SHEETS）
_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "f4FormulaSheets.ts"), "F4_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))


# ── 科目专有判据 ─────────────────────────────────────────────────────────────


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值都是字符串字面量）。"""
    text = _read(COMPOSABLES / "f4FormulaSheets.ts")
    body = text[text.index("{", text.index("F4_FORMULA_SHEET_MAP")) + 1:]
    body = body[:body.index("\n}")]
    pairs = re.findall(r"^\s*'?([^':\s]+)'?\s*:\s*'([^']+)'", body, re.M)
    return dict(pairs)


def test_roster_default_labels_resolve_to_their_keys():
    """页签清单的每个默认页签名，经后端页签解析都回到自己的键（指南 G4）。"""
    labels = _roster_labels()
    assert set(labels) == _roster(), labels
    wrong = {key: resolve_f4_sheet_code(label) for key, label in labels.items()
             if resolve_f4_sheet_code(label) != key}
    assert not wrong, f"默认页签名解析不回自己的键：{wrong}"


def test_sheet_resolver_is_ported_from_host_current_sheet():
    """``resolve_f4_sheet_code`` 移植自宿主 ``currentSheet``：宿主判定写法变了要同步改后端移植。"""
    host = sk.code_only(_read(WP / HOST))
    for fragment in ("/附注披露/.test(name)", "name.includes('国企') ? '附注国企' : '附注上市'",
                     r"name.match(/(F4A|F4-\d+)/)"):
        assert fragment in host, f"宿主 currentSheet 判定变了（找不到 {fragment}），同步改 resolve_f4_sheet_code"
    cases = {
        "附注披露信息(上市公司)": "附注上市", "附注披露信息(国企)": "附注国企", "附注披露信息": "附注上市",
        "应付账款实质性程序表F4A": "F4A", "审定表F4-1": "F4-1", "供应商融资检查表F4-9": "F4-9",
        "明细表F4-12": "F4-12", "F4-3 调整F4-5": "F4-3", "底稿目录": "", "修订说明": "", "GT_Custom": "",
        "": "", None: "", "明细表F4-２": "",
    }
    got = {name: resolve_f4_sheet_code(name) for name in cases}
    assert got == cases


def test_f4_2_credit_balance_formula():
    """F4-2 贷方科目期末 = 期初 + 贷方 − 借方（非借方科目公式）：元数据与引擎同口径。"""
    e = {m["id"]: m for m in sk.load_meta("F4")}["f4-2.closing-balance"]
    assert "本期贷方 − 本期借方" in e["formula"], e["formula"]
    block = sk.definition_block(CFG, "calcCreditBalance", _ENGINE, read=_read)
    assert "credit - debit" in sk.code_only(block)


def test_f4_1_change_rate_zero_opening_follows_template():
    """F4-1 变动率期初为 0 时与模板 K 列 IF(AND(E=0,J=0),0,IF(AND(E=0,J>0),1,J/E)) 同式：变动为 0 记 0、为正记 1、为负记 N/A。"""
    code = sk.norm(sk.code_only(sk.definition_block(CFG, "calcF4ChangeRate", _ADJ, read=_read)))
    for fragment in ("if (Math.abs(changeAmount) < BALANCE_TOLERANCE) return 0",
                     "return changeAmount > 0 ? 1 : 'N/A'",
                     "return changeAmount / openingAdjusted"):
        assert sk.norm(fragment) in code, fragment


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 F4 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/f4.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
