# -*- coding: utf-8 -*-
"""F3 应付票据公式元数据 parity 守卫（spec formula-center-subject-rollout 批 2，新建；F3 此前没有守卫）。

条目来自 ``backend/data/formula_meta/f3.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 F3 的数据表与科目专有判据。

科目专有判据：
- F3-4 应计利息按 ÷ 360（票据惯例，不是 365）：元数据、页面引擎、后端值来源写入方三处同口径；
- 页签清单 = 宿主模板 ``currentSheet === 'X'`` 的分发键（宿主没有 KNOWN_HTML_SHEETS，从模板分支取）；
- 后端 ``resolve_f3_sheet_code`` 把每个默认页签名归一回自己的键（F3 还没有前端真函数生成的跨语言夹具）。

「无计算」登记在 :mod:`subject_guard_registry`（``F3_NO_COMPUTATION``），附注共用映射在
``wp_surfaced_f.F3_SHARED_SHEETS``（spec formula-center-subject-rollout 批 2 主会话迁入）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.routers.wp_surfaced_f import F3_SHARED_SHEETS
from app.services.formula_hub.f3_formula_instance import resolve_f3_sheet_code
from app.services.formula_hub.f3_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import F3_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用（useF3FormulaEngine 整体转导出 useF3NotPayFormulaEngine）
SHARED = {
    COMPOSABLES / "useF3NotPayFormulaEngine.ts",
    COMPOSABLES / "useF3FormulaEngine.ts",
}
#: 页签 → 页面组件（GtF3NotesPayable 按 currentSheet 分发；F3A 用循环共用程序表组件）
SHEET_TAB = {
    "F3A": "shared/CycleTabProcedure.vue",
    "F3-1": "f3-notes-payable/F3TabAdjudication.vue",
    "F3-2": "f3-notes-payable/F3TabDetail.vue",
    "F3-3": "f3-notes-payable/F3TabAdjustment.vue",
    "F3-4": "f3-notes-payable/F3TabInterestCalc.vue",
    "F3-5": "f3-notes-payable/F3TabOverdueCheck.vue",
    "F3-6": "f3-notes-payable/F3TabRelatedParty.vue",
    "F3-7": "f3-notes-payable/F3TabVoucherCheck.vue",
    "附注上市": "f3-notes-payable/F3TabDisclosureListed.vue",
    "附注国企": "f3-notes-payable/F3TabDisclosureSOE.vue",
}
HOST = "GtF3NotesPayable.vue"
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useF3CrossSheet.ts"})
#: F3 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：已迁 subject_guard_registry.F3_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = F3_NO_COMPUTATION
#: 附注两版共用一份条目（已迁 wp_surfaced_f.F3_SHARED_SHEETS，与 D5~D7 同形）
SHARED_SHEETS: dict[str, str] = F3_SHARED_SHEETS

CFG = sk.SubjectGuardConfig(
    subject="F3",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

_ENGINE = PREFIX + "composables/useF3NotPayFormulaEngine.ts"
_ADJ = PREFIX + "composables/useF3Adjudication.ts"
_CROSS = PREFIX + "composables/useF3CrossSheet.ts"
_DETAIL = PREFIX + "composables/useF3Detail.ts"
_ADJUST = PREFIX + "composables/useF3Adjustment.ts"
_INTEREST = PREFIX + "composables/useF3InterestCalc.ts"
_OVERDUE = PREFIX + "composables/useF3OverdueCheck.ts"
_RELATED = PREFIX + "composables/useF3RelatedParty.ts"
_VOUCHER = PREFIX + "composables/useF3VoucherCheck.ts"
_SOE = PREFIX + "composables/useF3DisclosureSoe.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
#: 每条的第一项是单行原文（变异检验改它），多行实现放后面（规范化空白后比对）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── F3-1 审定表（计算挂引擎，页面在 useF3Adjudication.computeRow 调用）──
    "f3-1.opening-audited": [
        ("期初未审 + 期初 AJE + 期初 RJE",
         "const openingAdjusted = calcAuditedAmount(stored.openingUnadjusted, stored.openingAje, stored.openingRje)",
         ("computeRow", _ADJ)),
        ("+ 期初 AJE + 期初 RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
    ],
    "f3-1.closing-unadjusted": [
        ("期初未审 + 本期贷方（开票） − 本期借方（承兑/兑付）",
         "const closingUnadjusted = calcCreditBalance(stored.openingUnadjusted, stored.periodCredit, stored.periodDebit)",
         ("computeRow", _ADJ)),
        ("+ 本期贷方（开票） − 本期借方", "return opening + credit - debit", None),
    ],
    "f3-1.closing-audited": [
        ("期末未审 + 期末 AJE + 期末 RJE",
         "const closingAdjusted = calcAuditedAmount(closingUnadjusted, stored.closingAje, stored.closingRje)",
         ("computeRow", _ADJ)),
        ("+ 期末 AJE + 期末 RJE", "return unadjusted + aje + rje", ("calcAdjustedAmount", _ENGINE)),
    ],
    "f3-1.subtotal": [
        ("Σ 各票据类别", "openingUnadjusted: calcSubtotal(rows.map((r) => r.openingUnadjusted)),", ("subtotalRow", _ADJ)),
        ("Σ", "return values.reduce((s, v) => s + v, 0)", None),
    ],
    "f3-1.difference-row": [("期末审定合计 − 试算平衡表数", "subtotalRow.value.closingAdjusted - trialBalanceRow.value,", None)],
    "f3-1.detail-cross-validation": [
        ("F3-1 期末审定合计 ↔ F3-2 明细期末审定合计", "const diff = subtotalRow.value.closingAdjusted - total", None),
        ("F3-2 明细期末审定合计", "calcSubtotal(detailRows.value.map(rowClosingAdjusted))", ("detailGrandTotal", _CROSS)),
    ],
    # ── F3-2 明细表 ──
    "f3-2.closing-unadjusted": [
        ("期初余额 + 本期开票（贷方） − 本期兑付（借方）", "return opening + credit - debit", None),
        ("期初余额 + 本期开票（贷方） − 本期兑付（借方）",
         "calcCreditBalance(stored.openingBalance, stored.currentIssued, stored.currentAccepted", ("computeRow", _DETAIL)),
    ],
    "f3-2.closing-audited": [
        ("期末未审数 + AJE + RJE", "return calcAuditedAmount(closingUnaud, parseNum(r.aje), parseNum(r.rje))", None),
        ("期末未审数 + AJE + RJE", "const closingAdjusted = calcAuditedAmount(closingUnadjusted, stored.aje, stored.rje)",
         ("computeRow", _DETAIL)),
    ],
    "f3-2.term-days": [
        ("到期日 − 出票日",
         "const termDays = stored.termDays > 0 ? stored.termDays : calcTermDays(stored.issueDate, stored.dueDate)", None),
        ("到期日 − 出票日", "const diff = end.getTime() - start.getTime()", ("calcAccruedDays", _ENGINE)),
    ],
    "f3-2.overdue-days": [
        ("今天 − 到期日", "const overdueDays = calcOverdueDays(stored.dueDate)", None),
        ("MAX(0", "return days !== null && days > 0 ? days : 0", ("calcOverdueDays", _ENGINE)),
    ],
    "f3-2.maturity-bucket": [
        ("逾期天数 ≤ 0 → 未到期", "const maturityBucket = overdueDays <= 0", None),
        ("≤ 30 → 逾期1-30天", "overdueDays <= 30 ? '逾期1-30天'", None),
        ("≤ 90 → 逾期31-90天", "overdueDays <= 90 ? '逾期31-90天'", None),
        ("≤ 180 → 逾期91-180天", "overdueDays <= 180 ? '逾期91-180天'", None),
        ("其余 → 逾期181天以上", "'逾期181天以上'", None),
    ],
    "f3-2.subtotal": [
        ("Σ 各票据行", "openingBalance: calcSubtotal(rows.value.map((r) => r.openingBalance)),", None),
        ("Σ 各票据行", "depositAmount: calcSubtotal(rows.value.map((r) => r.depositAmount)),", None),
    ],
    "f3-2.abnormal-count": [(
        "逾期天数 > 0 或 |账项调整| > 0.005 或 |重分类调整| > 0.005",
        "rows.value.filter((row) => row.overdueDays > 0 || Math.abs(row.aje) > 0.005 || Math.abs(row.rje) > 0.005).length,",
        None,
    )],
    "f3-2.deposit-hint": [
        ("保证金金额合计 > 0", "const depositTotal = computed(() => subtotalRow.value.depositAmount)", None),
        ("> 0", "depositTotal > 0", None),
    ],
    "f3-2.bank-unconfirmed": [
        ("银行承兑汇票中是否函证 ≠ 是", "(r) => (r.noteType || '').includes('银行') && r.isConfirmed !== '是',", None),
        ("> 0", "confirmSummary.bankUnconfirmed > 0", None),
    ],
    # ── F3-3 调整分录 ──
    "f3-3.balanced": [
        ("Σ 借方金额 = Σ 贷方金额", "return Math.abs(d - c) < 0.01", ("isDebitCreditBalanced", _ENGINE)),
        ("Σ 借方金额", "const balanceDiff = computed(() => debitTotal.value - creditTotal.value)", ("balanceDiff", _ADJUST)),
        ("Σ 贷方金额", "const creditTotal = computed(() => calcSubtotal(rows.value.map((r) => r.creditAmount)))",
         ("creditTotal", _ADJUST)),
    ],
    # ── F3-4 利息测算（÷ 360 是票据惯例，见下方科目专有判据）──
    "f3-4.term-days": [
        ("到期日 − 出票日", "return calcAccruedDays(issueStr, dueStr)", None),
        ("到期日 − 出票日", "const diff = end.getTime() - start.getTime()", ("calcAccruedDays", _ENGINE)),
        ("到期日 − 出票日", "const termDays = calcTermDays(stored.issueDate, stored.dueDate)",
         ("computeInterestRow", _INTEREST)),
    ],
    "f3-4.payable-interest": [
        ("× 期限 ÷ 360", "return (principal * ratePct / 100 * days) / 360", None),
        ("× 期限 ÷ 360", "? round2(calcInterest(stored.faceValue, stored.interestRate, termDays))",
         ("computeInterestRow", _INTEREST)),
        ("票面金额 × 票面利率%", ": round2(stored.faceValue * stored.interestRate / 100)", ("computeInterestRow", _INTEREST)),
    ],
    "f3-4.variance": [("应计利息 − 账面已计利息", "const variance = round2(payableInterest - stored.bookInterest)", None)],
    "f3-4.totals": [
        ("Σ 票面金额", "faceValue: calcSubtotal(rows.value.map((r) => r.faceValue)),", None),
        ("差异", "variance: calcSubtotal(rows.value.map((r) => r.variance)),", None),
    ],
    "f3-4.accrual-suggestion": [
        ("差异 > 100", "storedData.value.filter((r) => Math.abs(r.variance) > VARIANCE_WARN),",
         ("pendingAccrualRows", _INTEREST)),
        ("> 100", "const VARIANCE_WARN = 100", ("VARIANCE_WARN", _INTEREST)),
        ("差异 > 100 →", "if (diff > 0) {", None),
        ("借 财务费用(6603) / 贷 应付利息(2231)", "accountCode: '6603', accountName: '财务费用',", None),
        ("借 应付利息(2231) / 贷 财务费用(6603)", "accountCode: '2231', accountName: '应付利息',", None),
    ],
    # ── F3-5 逾期检查 ──
    "f3-5.term-days": [
        ("到期日 − 出票日", "return calcAccruedDays(issueStr, dueStr)", None),
        ("到期日 − 出票日", "const termDays = calcTermDays(stored.issueDate, stored.dueDate)",
         ("computeOverdueRow", _OVERDUE)),
    ],
    "f3-5.overdue-days": [
        ("MAX(0", "return days !== null && days > 0 ? days : 0", None),
        ("− 到期日", "const overdueDays = calcOverdueDays(stored.dueDate, asOf)", ("computeOverdueRow", _OVERDUE)),
    ],
    "f3-5.unpaid-amount": [("MAX(0, 票面金额 − 期后支付金额)",
                            "const unpaidAmount = Math.max(0, stored.faceValue - stored.postPaymentAmount)", None)],
    "f3-5.risk-flags": [
        ("逾期>90天", "if (overdueDays > 90) riskFlags.push('逾期超过90天')", None),
        ("30天", "else if (overdueDays > 30) riskFlags.push('逾期超过30天')", None),
        ("期后未付清", "if (stored.faceValue > 0 && unpaidAmount > 0) riskFlags.push('期后尚未付清')", None),
        ("存在抵押担保", "if (stored.collateralAmount > 0 || stored.collateralName) riskFlags.push('存在抵押担保')", None),
    ],
    "f3-5.reclass-suggestion": [
        ("逾期银行承兑 → 短期借款(2001)", "? { code: '2001', name: '短期借款' }", ("reclassTarget", _OVERDUE)),
        ("逾期商业承兑 → 应付账款(2202)", ": { code: '2202', name: '应付账款' }", ("reclassTarget", _OVERDUE)),
        ("逾期银行承兑", "return noteType.includes('银行')", ("reclassTarget", _OVERDUE)),
        ("逾期", "rows.value.filter((r) => r.overdueDays > 0 && r.isAdjusted !== '是'", ("pendingReclassRows", _OVERDUE)),
    ],
    "f3-5.summary": [
        ("Σ 票面金额", "totalAmount: calcSubtotal(rows.value.map((r) => r.faceValue)),", None),
        ("未支付金额", "unpaidAmount: calcSubtotal(rows.value.map((r) => r.unpaidAmount)),", None),
    ],
    "f3-5.high-risk-count": [(
        "逾期 > 90 天或风险提示 ≥ 3 项",
        "highRisk: rows.value.filter((r) => r.overdueDays > 90 || r.riskFlags.length >= 3).length,",
        None,
    )],
    # ── F3-6 关联方 ──
    "f3-6.closing-balance": [(
        "期初余额 + 贷方发生 − 借方发生",
        "const closingBalance = round2(stored.openingBalance + stored.creditMovement - stored.debitMovement)",
        None,
    )],
    "f3-6.concentration": [
        ("÷ 各关联方期末余额合计 × 100", "return (amount / total) * 100", ("calcConcentration", _ENGINE)),
        ("期末余额 ÷", "const concentration = calcConcentration(closingBalance, totalClosing)", None),
        ("各关联方期末余额合计",
         "storedData.value.map((row) => row.openingBalance + row.creditMovement - row.debitMovement),",
         ("totalClosing", _RELATED)),
    ],
    "f3-6.risk-flags": [
        ("集中度 > 30%", "if (concentration > 30) riskFlags.push('关联方余额集中度较高')", None),
        ("期末余额 < 0", "if (closingBalance < 0) riskFlags.push('期末余额为负')", None),
        ("期末余额 > 0 且无期后付款",
         "if (closingBalance > 0 && stored.subsequentPaymentAmount <= 0) riskFlags.push('无期后付款记录')", None),
        ("期后付款 > 期末余额",
         "if (stored.subsequentPaymentAmount > closingBalance && closingBalance >= 0) riskFlags.push('期后付款超过期末余额')",
         None),
        ("关联关系 / 定价政策 / 款项性质未填", "if (!stored.relationship) riskFlags.push('关联关系待核实')", None),
    ],
    "f3-6.summary": [
        ("Σ 期初余额", "openingBalance: calcSubtotal(rows.value.map((row) => row.openingBalance)),", None),
        ("期末余额", "closingBalance: calcSubtotal(rows.value.map((row) => row.closingBalance)),", None),
    ],
    # ── F3-7 检查表 ──
    "f3-7.section-totals": [
        ("Σ 各区凭证金额（本期借方", "const debitTotal = computed(() => calcSubtotal(debitRows.value.map((r) => r.amount)))",
         None),
        ("本期贷方", "const creditTotal = computed(() => calcSubtotal(creditRows.value.map((r) => r.amount)))", None),
        ("资产负债表日后借方",
         "const subsequentTotal = computed(() => calcSubtotal(subsequentRows.value.map((r) => r.amount)))", None),
    ],
    "f3-7.check-ratios": [
        ("检查金额 ÷ 账面金额 × 100",
         "ratio: bookAmount > 0 ? Math.round((checkedAmount / bookAmount) * 10000) / 100 : 0,", None),
        ("借方 = 本期承兑", "bookDebit: calcSubtotal(rows.map((r: any) => rowPeriodDebit(r))),",
         ("calcF3BookAmounts", _VOUCHER)),
        ("贷方 = 本期开票", "bookCredit: calcSubtotal(rows.map((r: any) => rowPeriodCredit(r))),",
         ("calcF3BookAmounts", _VOUCHER)),
        ("期末余额 = 期末审定", "bookClosing: calcSubtotal(rows.map((r: any) => rowClosingAdjusted(r))),",
         ("calcF3BookAmounts", _VOUCHER)),
        ("期末余额", "build('期末余额', book.bookClosing, subsequentTotal.value),", None),
    ],
    "f3-7.low-ratio-hint": [("0 < 检查比例 < 50%", "return ratio > 0 && ratio < 50 ? 'ratio-low' : ''", None)],
    "f3-7.evidence-match": [
        ("|银行回单金额 − 凭证金额| > 0.01",
         "} else if (row.amount > 0 && row.bankAmount > 0 && Math.abs(row.bankAmount - row.amount) > 0.01) {", None),
        ("|发票金额 − 凭证金额| > 0.01",
         "} else if (row.amount > 0 && row.invoiceAmount > 0 && Math.abs(row.invoiceAmount - row.amount) > 0.01) {", None),
    ],
    # ── 附注（两版共用一份条目）──
    "note.class-subtotal": [
        ("Σ 各类别期末余额", "endAmount: calcSubtotal(section1Rows.value.map((r) => r.endAmount)),", None),
        ("期初余额", "priorAmount: calcSubtotal(section1Rows.value.map((r) => r.priorAmount)),", None),
        ("Σ 各类别期末余额", "endAmount: calcSubtotal(section1Rows.value.map((r) => r.endAmount)),",
         ("section1Subtotal", _SOE)),
    ],
    "note.other-items-subtotal": [
        ("Σ 其他应披露事项各行期末余额", "endAmount: calcSubtotal(section2Rows.value.map((r) => r.endAmount)),", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "f3FormulaSheets.ts"), "F3_FORMULA_SHEET_MAP")


_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主模板里 ``currentSheet === 'X'`` 的分发键（script 里用的是 ``currentSheet.value``，不会混进来）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))


_LABEL_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:'\"]+))\s*:\s*'([^']*)'", re.M)


def _roster_labels() -> dict[str, str]:
    text = _read(COMPOSABLES / "f3FormulaSheets.ts")
    body = text[text.index("{", text.index("F3_FORMULA_SHEET_MAP")) + 1:]
    body = body[:body.index("\n}")]
    return {(m.group(1) or m.group(2)): m.group(3) for m in _LABEL_PAIR_RE.finditer(body)}


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_f3_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。"""
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_f3_sheet_code(label) for key, label in labels.items() if resolve_f3_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_resolver_follows_host_branch_order():
    """宿主判定顺序：附注先于编码；带「附注」不带上市 / 国企的归上市；目录、跳过页、空名都返回空串。"""
    cases = {
        "附注披露信息(上市公司)F3-1": "附注上市",
        "F3-note-soe": "附注国企",
        "附注说明": "附注上市",
        "附注\r上市国企": "附注国企",   # JS 的 . 不认 \r：附注.*上市 不中，按「国企」判
        "审定表F3-12": "F3-12",
        "应付票据实质性程序表F3A ": "F3A",
        "底稿目录": "",
        "GT_Custom": "",
        "": "",
        None: "",
    }
    got = {name: resolve_f3_sheet_code(name) for name in cases}
    assert got == cases


def test_f3_4_interest_divides_by_360():
    """F3-4 应计利息按 ÷ 360（票据惯例，不得统一成 365）：元数据、页面引擎、后端值来源写入方同口径。"""
    e = {m["id"]: m for m in sk.load_meta("F3")}["f3-4.payable-interest"]
    assert "÷ 360" in e["formula"] and "365" not in e["formula"], e["formula"]
    block = sk.code_only(sk.definition_block(CFG, "calcInterest", _ENGINE, read=_read))
    body = block[block.index("function calcInterest"):]
    body = body[:body.index("\n}")]
    assert "/ 360" in body and "365" not in body, body
    page = sk.code_only(sk.definition_block(CFG, "computeInterestRow", _INTEREST, read=_read))
    assert "calcInterest(stored.faceValue, stored.interestRate, termDays)" in page
    writer = (REPO / "backend/app/services/formula_hub/checklist_f3_sources.py").read_text("utf-8")
    assert "* term / 360" in writer and "/ 365" not in writer
