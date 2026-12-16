# -*- coding: utf-8 -*-
"""D4 营业收入公式元数据 parity 守卫（spec formula-center-subject-rollout 批 1，改写自静态目录版）。

条目来自 ``backend/data/formula_meta/d4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 D4 的数据表与科目专有判据。

迁移时删掉的幽灵条目（理由见 ``tmp_formula_center_rollout/manual_D4.json``）由 :data:`GHOST_SYMBOLS` /
:data:`DEAD_CROSS_SHEET` 钉住不回来：旧目录挂的 ``useD4CrossSheet.adjustmentTotals / adjudicationForDisclosure /
costFromTb`` 全仓零调用，旧守卫只因宿主一层闭包里有 ``useD4CrossSheet`` 的声明而假绿。
"""
from __future__ import annotations

import json
from pathlib import Path

from app.routers.wp_surfaced_d import D4_SHARED_SHEETS
from app.services.formula_hub.d4_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import D4_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD4FormulaEngine.ts",
}
#: 页签 → 页面组件（GtD4OperatingRevenue 按 currentSheet 分发）
SHEET_TAB = {
    "D4A":   "d4/core/D4TabProcedure.vue",
    "D4-1":  "d4/core/D4TabAdjudication.vue",
    "D4-2":  "d4/core/D4TabRevenueDetail.vue",
    "D4-3":  "d4/core/D4TabOtherRevenue.vue",
    "D4-4":  "d4/core/D4TabAdjustment.vue",
    "D4-5":  "d4/policy/D4TabPolicyCheck.vue",
    "D4-6":  "d4/analysis/D4TabIndicator.vue",
    "D4-7":  "d4/analysis/D4TabMarginMonthly.vue",
    "D4-8":  "d4/analysis/D4TabProductMargin.vue",
    "D4-9":  "d4/analysis/D4TabCustomerStructure.vue",
    "D4-10": "d4/analysis/D4TabCustomerPrice.vue",
    "D4-11": "d4/analysis/D4TabProductPrice.vue",
    "D4-12": "d4/inspection/D4TabContract.vue",
    "D4-13": "d4/inspection/D4TabErpCheck.vue",
    "D4-14": "d4/inspection/D4TabVoucherCheck.vue",
    "D4-15": "d4/inspection/D4TabCompleteness.vue",
    "D4-16": "d4/inspection/D4TabExport.vue",
    "D4-17": "d4/inspection/D4TabCutoffForward.vue",
    "D4-18": "d4/inspection/D4TabCutoffBackward.vue",
    "D4-19": "d4/inspection/D4TabDiscount.vue",
    "D4-20": "d4/inspection/D4TabReturn.vue",
    "D4-21": "d4/related/D4TabRelatedPrice.vue",
    "D4-22A": "d4/ipo/D4TabIpoProcedure.vue",
    "D4-22": "d4/ipo/D4TabIpoIndicator.vue",
    "D4-23": "d4/ipo/D4TabInvoiceCompare.vue",
    "D4-24": "d4/ipo/D4TabThirdParty.vue",
    "D4-25": "d4/ipo/D4TabDealer.vue",
    "D4-26": "d4/ipo/D4TabOverseas.vue",
    "D4-27": "d4/ipo/D4TabUndisclosedRp.vue",
    "D4-28": "d4/ipo/D4TabCustomerChecklist.vue",
    "D4-29": "d4/ipo/D4TabCustomerDetail.vue",
    "D4-30": "d4/ipo/D4TabInterviewSummary.vue",
    "D4-31": "d4/ipo/D4TabInterviewDetail.vue",
    "D4-31T": "d4/ipo/D4TabInterviewTemplate.vue",
    "D4-32": "d4/ipo/D4TabFundFlow.vue",
    "D4-33": "d4/other/D4TabOtherMargin.vue",
    "D4-34": "d4/other/D4TabOtherContract.vue",
    "D4-35": "d4/other/D4TabOtherCheck.vue",
    "D4-36": "d4/other/D4TabOtherCutoff.vue",
    "附注上市": "d4/core/D4TabDisclosureListed.vue",
    "附注国企": "d4/core/D4TabDisclosureSoe.vue",
}
HOST = "GtD4OperatingRevenue.vue"
#: 跨表容器：宿主与 crossSheet 被每张表共用；useD4Adjudication 定义各 composable 共用的 ``UseD4BaseOptions`` 类型，
#: ``import type`` 也会把它拉进页面闭包（D4-5 会计政策检查等问卷页因此带上审定表的引擎调用）⇒「无计算」证伪时排除
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD4CrossSheet.ts", "composables/useD4Adjudication.ts"})
#: 「无计算」登记（共享登记，含迁移删掉幽灵条目后变成无计算的 D4-5）
NO_COMPUTATION: dict[str, str] = D4_NO_COMPUTATION
#: 后端实现条目：id → ("模块:属性", 理由)。骨架校验 importlib 可解析与 owner 前缀
BACKEND_OWNED: dict[str, tuple[str, str]] = {
    "d4-4.approved-adjustment-bringin": (
        "app.services.formula_hub.d4_adjustment_bringin:plan",
        "统一刷新时把已审批 6001 / 6051 调整按产品、项目带入 D4-2 / D4-3 明细，前端无挂点；带入结果见明细行",
    ),
}
#: 声明文件（后端实现条目的 JSDoc 标签在这里；生成器从这里扫描）
_DECLARATION_FILE = PREFIX + "composables/d4FormulaDeclarations.ts"
#: 声明登记表：id → 理由
DECLARATION_REGISTRY: dict[str, str] = {
    "d4-4.approved-adjustment-bringin": "已审批 6001 / 6051 调整按产品、项目带入 D4-2 本期审计调整与 D4-3 账项调整",
}

CFG = sk.SubjectGuardConfig(
    subject="D4",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=D4_SHARED_SHEETS,
    declaration_file=_DECLARATION_FILE,
)

_ENGINE = PREFIX + "composables/useD4FormulaEngine.ts"
_ADJ = PREFIX + "composables/useD4Adjudication.ts"
_ADJUSTMENT = PREFIX + "composables/useD4Adjustment.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D4-1 审定表 ──
    "d4-1.audited-amount": [("未审 + 账项调整(AJE) + 重分类调整(RJE)", "return unadjusted + aje + rje", None)],
    "d4-1.grand-total-row": [("主营业务收入小计 + 其他业务收入小计",
                              "currentAudited: mainSub.currentAudited + otherSub.currentAudited", None)],
    "d4-1.difference-row": [
        ("营业收入审定合计 − 试算平衡表数(6001 + 6051)",
         "return grandTotalRow.value.currentAudited - trialBalanceRow.value.total", None),
        ("6001 + 6051", "total: tb6001 + tb6051", ("trialBalanceRow", _ADJ)),
    ],
    "d4-1.main-cross-validation": [
        ("D4-1 主营小计 − D4-2 明细合计", "const mine = mainSubtotal.currentUnadjusted + mainSubtotal.currentAje", None),
        ("D4-2 明细合计", "const t = detailAggregates.value.total.main", None),
    ],
    "d4-1.other-cross-validation": [
        ("D4-1 其他小计 − D4-3 合计", "const mine = otherSubtotal.currentUnadjusted + otherSubtotal.currentAje", None),
        ("D4-3 合计", "const t = detailAggregates.value.total.other", None),
    ],
    "d4-1.change-rate": [
        ("(本期审定 − 上期审定) ÷ 上期审定", "return (current - prior) / prior", None),
        ("上期审定=0 → N/A", "if (prior === 0) return 'N/A'", None),
    ],
    "d4-1.adjustment-totals-check": [
        ("逐行调整合计(AJE + RJE)", "const rowSumMainAdj = mainSub.currentAje + mainSub.currentRje", None),
        ("D4-4 调整分录按科目合计(贷方 − 借方)", "const amount = parseNum(row.creditAmount) - parseNum(row.debitAmount)",
         ("adjustmentTotals", _ADJ)),
    ],
    # ── D4-2 / D4-3 明细表 ──
    "d4-2.monthly-total": [("Σ(1月 ~ 12月)", "return months.reduce((sum, v) => sum + v, 0)", None)],
    "d4-2.audited-with-adj": [("本期未审合计 + 本期审计调整", "return unadjustedTotal + adjustment", None)],
    "d4-2.change-rate": [("(本期 − 上期) ÷ 上期", "return (current - prior) / prior", None)],
    "d4-2.subtotal": [
        ("Σ 各产品行", "const auditAdjustment = calcSubtotal(allRows.map(r => r.auditAdjustment))", None),
        ("1~12 月", "months.push(calcSubtotal(allRows.map(r => r.months[m] ?? 0)))", None),
    ],
    "d4-2.tb-check": [
        ("D4-2 合计本期审定 − 试算平衡表数(6001)", "return { diff: subtotalRow.value.audited - tb6001 }", None),
        ("试算平衡表数(6001)", "const tb6001 = parseNum(allResponses.value.get('D4-1-adj-tb-6001')?.remark)", None),
    ],
    "d4-3.audited-with-adj": [("本期未审 + 本期审计调整", "return unadjustedTotal + adjustment", None)],
    "d4-3.proportion": [("本项 ÷ 合计 × 100%", "return (item / total) * 100", None)],
    "d4-3.subtotal": [
        ("Σ 各项目行", "const currentUnadjusted = calcSubtotal(allRows.map(r => r.currentUnadjusted))", None),
        ("本期审计调整", "const currentAdjustment = calcSubtotal(allRows.map(r => r.currentAdjustment))", None),
    ],
    "d4-3.tb-check": [
        ("D4-3 合计本期审定 − 试算平衡表数(6051)", "return { diff: subtotalRow.value.currentAudited - tb6051 }", None),
        ("试算平衡表数(6051)", "const tb6051 = parseNum(allResponses.value.get('D4-1-adj-tb-6051')?.remark)", None),
    ],
    # ── D4-4 调整分录 ──
    "d4-4.balanced": [
        ("Σ 借方金额 = Σ 贷方金额", "return Math.abs(balanceDiff.value) < BALANCE_TOLERANCE", None),
        ("Σ 借方金额", "return debitTotal.value - creditTotal.value", ("balanceDiff", _ADJUSTMENT)),
    ],
    # ── D4-7 ~ D4-11 分析程序 ──
    "d4-7.margin-months": [("(收入 − 成本) ÷ 收入",
                            "monthly.value.revenue.map((r, i) => r === 0 ? 0 : (r - monthly.value.cost[i]) / r)", None)],
    "d4-8.gross-margin": [
        ("(收入 − 成本) ÷ 收入", "const margin = m.revAmt === 0 ? 0 : profit / m.revAmt", None),
        ("(收入 − 成本)", "const profit = m.revAmt - m.costAmt", None),
        ("÷ 收入", "const curMargin = sumCur.revAmt === 0 ? 0 : curProfit / sumCur.revAmt", "totals"),
    ],
    "d4-9.customer-proportion": [("本客户审定金额 ÷",
                                  "amountRatio: period.totalAmount === 0 ? 0 : r.amount / period.totalAmount", None)],
    "d4-9.concentration-warning": [
        ("前 5 名客户销售金额合计 ÷ 本期销售总额", "const ratio = top5Sum / currentPeriod.value.totalAmount", None),
        ("> 50%", "if (ratio > 0.5) return", None),
        ("前 5 名", "const top5Sum = currentPeriod.value.rows.slice(0, 5).reduce((s, r) => s + r.amount, 0)", None),
    ],
    "d4-10.amount-ratio": [("销售金额 ÷ 本期销售总额",
                            "amountRatio: totalAmount.value === 0 ? 0 : r.amount / totalAmount.value", None)],
    "d4-10.price-abnormal": [
        ("|差|>20%", "if (!name || maxDiff <= ABNORMAL_THRESHOLD) continue", None),
        ("(单价 − 均价或市价) ÷ 均价或市价", "(r.unitPrice - r.avgPrice) / r.avgPrice", "computedRows"),
        ("(单价 − 均价或市价) ÷ 均价或市价", "(r.unitPrice - r.marketPrice) / r.marketPrice", "computedRows"),
        ("|差|>20%", "const ABNORMAL_THRESHOLD = 0.2", "ABNORMAL_THRESHOLD"),
    ],
    "d4-11.price-abnormal": [
        ("|差|>10%", "if (!name || maxDiff <= ABNORMAL_THRESHOLD) continue", None),
        ("(单价 − 定价或市价) ÷ 定价或市价", "(r.unitPrice - r.listPrice) / r.listPrice", "computedRows"),
        ("(单价 − 定价或市价) ÷ 定价或市价", "(r.unitPrice - r.marketPrice) / r.marketPrice", "computedRows"),
        ("|差|>10%", "const ABNORMAL_THRESHOLD = 0.1", "ABNORMAL_THRESHOLD"),
    ],
    # ── D4-12 ~ D4-21 检查程序 ──
    "d4-12.coverage-rate": [("已检查金额 ÷ 收入合计 × 100%",
                             "return Math.min((totalContractAmount.value / totalRevenue) * 100, 100)", None)],
    "d4-14.anomaly-rate": [("异常笔数 ÷ 已检查笔数 × 100%", "return (anomalous / total) * 100", None)],
    "d4-14.total-voucher-amount": [("Σ 各事项凭证金额",
                                    "transactions.value.reduce((sum, t) => sum + parseNum(t.voucher.amount), 0)", None)],
    "d4-14.coverage-rate": [("检查金额合计 ÷ 营业收入审定合计 × 100%（最高 100%）",
                             "return Math.min((totalVoucherAmount.value / periodRevenue) * 100, 100)", None)],
    "d4-14.sampling-progress": [("已检查事项笔数 ÷ 目标样本量 × 100%（最高 100%）",
                                 "return Math.min((transactions.value.length / target) * 100, 100)", None)],
    "d4-15.consistency-rate": [("一致项数 ÷ 检查事项数 × 100%（取整）",
                                "return Math.round((consistentCount.value / itemCount.value) * 100)", None)],
    "d4-16.change-amount": [("本期 − 上期", "return current - prior", None)],
    "d4-17.is-cross-period-forward": [("→ 跨期", "return vd <= cd && dd > cd", None)],
    "d4-18.is-cross-period-backward": [("→ 跨期", "return dd <= cd && vd > cd", None)],
    "d4-19.discount-rate": [("折扣金额 ÷ 收入金额", "return discountAmount / revenueAmount", None)],
    "d4-21.price-diff-rate": [("(关联方单价 − 非关联方单价) ÷ 非关联方单价 × 100%",
                               "return ((relatedPrice - nonRelatedPrice) / nonRelatedPrice) * 100", None)],
    "d4-21.related-proportion": [
        ("÷ 营业收入审定数 × 100%", "return calcProportion(relatedSalesTotal.value, totalRevenue)", None),
        ("关联方销售合计", "return calcSubtotal(rows.value.map(r => parseNum(r.salesAmount)))", "relatedSalesTotal"),
    ],
    # ── D4-23 ~ D4-32 IPO 专项 ──
    "d4-23.revenue-invoice-diff": [
        ("− (增值税发票金额 + 普通发票金额)", "row.diff = row.revenueTotal - row.invoiceTotal", None),
        ("(主营业务收入 + 其他业务收入)", "row.revenueTotal = main + other", None),
        ("(增值税发票金额 + 普通发票金额)", "row.invoiceTotal = vat + plain", None),
    ],
    "d4-29.completion-rate": [
        ("已填字段数 ÷ (客户数 × 检查字段数) × 100%", "return Math.round((filled / totalFields) * 100)", None),
        ("客户数 × 检查字段数", "const totalFields = customers.value.length * CUSTOMER_FIELDS.length", None),
    ],
    "d4-31.risk-findings": [
        ("关联关系/资金往来", "if (rel.some(r => r.includes('供应商') || r.includes('关联方'))) {", None),
        ("资金往来", "if (d.q4_otherFunds === '是') out.push(", None),
    ],
    # ── D4-33 ~ D4-36 其他业务收入 ──
    "d4-33.gross-margin-rate": [("(收入 − 成本) ÷ 收入", "return (revenue - cost) / revenue", None)],
    "d4-34.change-amount": [("本期 − 上期", "return current - prior", None)],
    "d4-35.anomaly-rate": [("异常笔数 ÷ 已检查笔数 × 100%", "return (anomalyCount / totalChecked) * 100", None)],
    "d4-35.coverage-rate": [("已检查金额 ÷ 收入合计 × 100%", "return (checkedAmount / revenueTotal) * 100", None)],
    "d4-36.is-cross-period-forward": [
        ("→ 跨期", "return vd <= cd && dd > cd", None),
        ("→ 跨期", "return dd <= cd && vd > cd", ("isCrossPeriodBackward", _ENGINE)),
    ],
    # ── 附注 ──
    "note.report-reconcile": [
        ("明细审定合计（D4-2 主营 + D4-3 其他业务）− 本表(1)收入合计", "diff: detailAudited - pageTotal", None),
        ("明细审定合计（D4-2 主营 + D4-3 其他业务）",
         "const detailAudited = agg.total.main.currentAudited + agg.total.other.currentAudited", None),
        ("本表(1)收入合计", "const pageTotal = section1Total.value.currentRevenue", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 迁移时删掉的幽灵条目里的符号（零调用或全仓不存在），元数据不得再引用
GHOST_SYMBOLS = ("isSuspiciousFundFlow", "anomaly_cnt", "total_checked", "checked_amt", "cur_margin", "diff_ratio")
#: useD4CrossSheet 里全仓零调用的 computed（旧目录挂在这里），元数据不得再挂到它们上
DEAD_CROSS_SHEET = ("adjustmentTotals", "adjudicationForDisclosure", "costFromTb")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "d4FormulaSheets.ts"), "D4_FORMULA_SHEET_MAP")


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    backend_owned=BACKEND_OWNED, declaration_registry=DECLARATION_REGISTRY, read=_read,
)))


def test_host_known_sheets_derive_from_roster():
    """宿主 KNOWN_HTML_SHEETS 由页签清单派生（主入口 D4 另加），不再手写一份。"""
    host = _read(WP / HOST)
    assert "new Set(['D4', ...Object.keys(D4_FORMULA_SHEET_MAP)])" in host
    assert set(SHEET_TAB) == _roster()


def test_ghost_symbols_are_not_cited_anywhere_in_d4_meta():
    for e in sk.load_meta("D4"):
        text = " ".join(str(e.get(k) or "") for k in ("formula", "source", "symbol", "owner"))
        hits = [g for g in GHOST_SYMBOLS if g in text]
        assert not hits, f"{e['id']}「{e['name']}」引用了已删幽灵条目的符号 {hits}"


def test_dead_cross_sheet_computeds_are_not_mounted():
    """旧目录把 D4-4 回写 / 附注取数挂在 useD4CrossSheet 的零调用 computed 上；元数据不得再挂回去，且它们确实仍零调用。"""
    cross = PREFIX + "composables/useD4CrossSheet.ts"
    mounted = [e["id"] for e in sk.load_meta("D4") if e["file"] == cross and e["symbol"] in DEAD_CROSS_SHEET]
    assert not mounted, f"这些条目挂回了 useD4CrossSheet 的零调用 computed：{mounted}"
    users = []
    for path in WP.rglob("*"):
        if path.suffix not in (".ts", ".vue") or "__tests__" in path.parts or path.name == "useD4CrossSheet.ts":
            continue
        if "d4" not in path.parts and not path.name.startswith(("useD4", "d4", "GtD4")):
            continue  # 只看 D4 的页面与 composable（别的科目也有同名 crossSheet 属性）
        code = sk.uses_only(_read(path))
        users += [f"{path.name}:{sym}" for sym in DEAD_CROSS_SHEET
                  if f"crossSheet.{sym}" in code or f"crossSheet?.{sym}" in code]
    assert not users, f"useD4CrossSheet 的这些 computed 有了消费方，重新评估是否该挂公式：{users}"


def test_disclosure_entries_read_what_the_disclosure_tabs_show():
    """附注页签的收入 / 成本来自 useD4Disclosure（试算表缓存），两张附注页都用。"""
    meta = {e["id"]: e for e in sk.load_meta("D4")}
    for meta_id, symbol in (("note.revenue-disclosure", "crossSheetRevenue"), ("note.cost-from-tb", "crossSheetCost")):
        assert meta[meta_id]["file"] == PREFIX + "composables/useD4Disclosure.ts", meta[meta_id]["file"]
        assert meta[meta_id]["symbol"] == symbol
        for tab in ("附注上市", "附注国企"):
            assert sk.used_in(CFG, tab, symbol, read=_read), f"{tab} 页面不再用 {symbol}"


def test_value_binding_keys_are_in_fixture():
    """每条值绑定都能在入库键清单里找到记录（与 test_rollout_value_bindings 同判据；D4 登记进该守卫前先在这里钉）。"""
    from app.services.formula_hub.formula_value_bindings import row_pattern_matches

    lines = (REPO / "backend/tests/fixtures/value_source_keys/d4.txt").read_text("utf-8").splitlines()
    keys = set()
    for line in lines:
        if line.strip():
            item, *mid, field = line.strip().split(":")
            keys.add((item, ":".join(mid), field))
    missing = [f"{b.item}:{b.row}:{b.field}（{b.meta_id}）" for b in SUBJECT_BINDINGS.bindings
               if not any(i == b.item and f == b.field and row_pattern_matches(b.row, r) for i, r, f in keys)]
    assert missing == [], f"这些绑定在真实值来源键里没有记录：{missing}"
    meta_ids = {e["id"] for e in sk.load_meta("D4")}
    assert {b.meta_id for b in SUBJECT_BINDINGS.bindings} <= meta_ids


def test_meta_file_lists_every_entry_once():
    data = json.loads((REPO / "backend/data/formula_meta/d4.json").read_text("utf-8"))
    ids = [e["id"] for e in data["entries"]]
    assert len(ids) == len(set(ids)) == len(sk.load_meta("D4"))
