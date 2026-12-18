# -*- coding: utf-8 -*-
"""H1 固定资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 H1 的数据表。

科目专有判据：
- 页签解析 ``h1_formula_instance.resolve_h1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H1 值来源现扫 15 键（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）；
  有记录时按写入方口径登记（``h1_value_bindings.BINDINGS`` 三条 = H1-1 三区块明细审定数）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h1_formula_instance import resolve_h1_sheet_code
from app.services.formula_hub.h1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH1FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）。
#: 键集必须与 h1FormulaSheets.ts 一致；H1-9~H1-11 / H1-16~H1-18 / H1A 是宿主分发键但
#: 元数据 @sheet 未覆盖（监盘/权属/关联/程序表），经 _HOST_ONLY_KEYS 剔除。
SHEET_TAB = {
    'H1-1': 'h1/core/H1TabAdjudication.vue',
    'H1-2': 'h1/core/H1TabDetail.vue',
    'H1-3': 'h1/core/H1TabAdjustment.vue',
    'H1-4': 'h1/inspection/H1TabIdleCheck.vue',
    'H1-5': 'h1/inspection/H1TabPolicyCheck.vue',
    'H1-6': 'h1/core/H1TabAnalysis.vue',
    'H1-7': 'h1/inspection/H1TabAdditionCheck.vue',
    'H1-8': 'h1/inspection/H1TabDisposalCheck.vue',
    'H1-12': 'h1/depreciation/H1TabDepreciationStraight.vue',
    'H1-13': 'h1/depreciation/H1TabDepreciationAlloc.vue',
    'H1-14': 'h1/impairment/H1TabImpairment.vue',
    'H1-15': 'h1/impairment/H1TabRecoverable.vue',
    'H1-19': 'h1/inspection/H1TabOperatingLease.vue',
    'H1-20': 'h1/inspection/H1TabFinanceLease.vue',
    '附注上市': 'h1/core/H1TabDisclosureListed.vue',
    '附注国企': 'h1/core/H1TabDisclosureSoe.vue',
}
HOST = 'GtH1FixedAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H1_NO_COMPUTATION 在 registry 为空表（现算无候选）；H1-4/H1-5 留在本地：
#: 其闭包引用共享计算模块 useH1FormulaEngine，迁入 registry 会触发骨架共享模块判据。
#: H1 无计算的表 → 理由。H1-4 闲置检查 / H1-5 会计政策估计检查是勾选判断类检查表
#: （各自 composable 只做录入/汇总，不派生计算值，元数据无条目）。
NO_COMPUTATION: dict[str, str] = {
    'H1-4': '闲置检查表按勾选与提示编制，没有公式计算值',
    'H1-5': '会计政策与会计估计检查表按勾选与提示编制，没有公式计算值',
}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（底稿目录 = 主入口 H1，H1A = 程序表）。
#: H1-9~H1-11 / H1-16~H1-18 是真实分发键但元数据 @sheet 未覆盖，走 _HOST_ONLY_KEYS 剔除。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H1', 'H1A', 'H1-9', 'H1-10', 'H1-11', 'H1-16', 'H1-17', 'H1-18'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset()

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h1FormulaSheets.ts"), "H1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h1FormulaSheets.ts")
    start = text.index("{", text.index("H1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H1_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*(?:'([^']+)'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


# ── spec h-cycle-formula-second-tier-closure 波次 5：接 standard_suite（骨架判据全量启用）──
#: 共享计算模块：H 系页面直接调用各自 composable（引擎函数经页面侧模块转出口），
#: 没有「只在共享模块定义、页面不引用」的函数 ⇒ SHARED 为空（与 D1/D2 同形）。
SUITE_SHARED: frozenset[Path] = frozenset()

SUITE_CFG = sk.SubjectGuardConfig(
    subject="H1",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SUITE_SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'h1-1.audited-amount': [
        ('未审数 + 账项调整(AJE) + 重分类调整(RJE)', 'return unadj + aje + rje', None),
    ],
    'h1-1.asset-end-balance': [
        ('期初余额 + 借方发生 − 贷方发生', 'return begin + debit - credit', None),
    ],
    'h1-1.contra-end-balance': [
        ('期初余额 + 贷方发生(增加) − 借方发生(减少)', 'return begin + credit - debit', None),
    ],
    'h1-1.net-value': [
        ('原值审定 − 累计折旧审定 − 减值准备审定', 'return originalCost - accDepreciation - impairment', None),
    ],
    'h1-1.subtotal': [
        ('Σ 区块内明细行', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h1-1.net-rows': [
        ('期末审定净值 − 期初审定净值', 'const byCat = (rows: AdjudicationRow[]) => {', None),
    ],
    'h1-1.change-rate': [
        ('(期末审定净值 − 期初审定净值) ÷ 期初审定净值', 'if (prior === 0) return null', None),
    ],
    'h1-1.triangle-reconciliation': [
        ('期末 − (期初 + 增加 − 减少)', 'return end - (begin + increase - decrease)', None),
    ],
    'h1-1.difference-rows': [
        ('各科目审定合计 − 试算平衡表数(1601/1602/1603/净值)', 'const tb = options?.tbUnadjusted?.value ?? { cost1601: 0, dep1602: 0, impair1603: 0 }', None),
    ],
    'h1-1.adjustment-check': [
        ('H1-3 汇总 AJE/RJE − 本表 AJE/RJE 合计', 'const h3Aje = options?.h3AjeTotal?.value ?? 0', None),
    ],
    'h1-2.asset-end-balance': [
        ('期初未审 + 本期增加 − 本期减少', 'return begin + debit - credit', None),
    ],
    'h1-2.recalc-detail-row': [
        ('审定期初 + 审定增加 − 审定减少（审定=未审+账项调整）', 'row.costEndUnadj = calcAssetEndBalance(row.costBeginUnadj, row.costIncUnadj, row.costDecUnadj)', None),
    ],
    'h1-2.contra-end-balance': [
        ('期初 + (计提+其他增) − (处置+其他减)', 'return begin + credit - debit', None),
    ],
    'h1-2.impairment-end-balance': [
        ('期初 + (计提+其他增) − (处置+其他减)', 'row.costEndUnadj = calcAssetEndBalance(row.costBeginUnadj, row.costIncUnadj, row.costDecUnadj)', None),
    ],
    'h1-2.net-value': [
        ('原值 − 累计折旧 − 减值准备（期初/期末 × 未审/审定）', 'return originalCost - accDepreciation - impairment', None),
    ],
    'h1-2.subtotal': [
        ('Σ 各明细行', 'return arr.reduce((a, b) => a + b, 0)', None),
    ],
    'h1-2.category-subtotals': [
        ('按资产类别 Σ(期末审定原值/折旧/减值/净值)', 'const map = new Map<string, { category: string; costEndAud: number; depEndAud: number; impairEndAud: number; n', None),
    ],
    'h1-2.cross-validation': [
        ('H1-2 原值/折旧期末审定合计 − H1-1 审定合计', 'const costFromH1 = options?.crossSheetCostAudited?.value', None),
    ],
    'h1-3.adjustment-sync': [
        ('借方调整金额 − 贷方调整金额', 'let totalAje = 0', None),
    ],
    'h1-6.ratio-pct': [
        ('净值 ÷ 资产总额 × 100%', 'if (!(denominator > 0)) return null', None),
    ],
    'h1-6.ratio-pct-2': [
        ('本期计提折旧 ÷ 期末原值 × 100%', 'if (!(denominator > 0)) return null', None),
    ],
    'h1-6.ratio-pct-3': [
        ('累计折旧 ÷ 期末原值 × 100%', 'if (!(denominator > 0)) return null', None),
    ],
    'h1-6.ratio-pct-4': [
        ('减值准备余额 ÷ 期末原值 × 100%', 'if (!(denominator > 0)) return null', None),
    ],
    'h1-6.ratio-multiple': [
        ('期末原值 ÷ 本期产品产量', 'if (!(denominator > 0)) return null', None),
    ],
    'h1-6.new-rate': [
        ('净值 ÷ 原值 × 100%', 'if (originalCost === 0) return null', None),
    ],
    'h1-6.avg-useful-life': [
        ('原值 ÷ 年折旧额 / 净值 ÷ 年折旧额', 'if (!(annualDepreciation > 0)) return null', None),
    ],
    'h1-6.proportion': [
        ('本类净值 ÷ 净值合计 × 100%', 'if (total === 0) return null', None),
    ],
    'h1-6.change-rate': [
        ('本期增加 ÷ 期初原值 / (期末 − 期初) ÷ 期初', 'if (prior === 0) return null', None),
    ],
    'h1-6.depreciation-recalc': [
        ('预期折旧 = 平均原值 × 综合年折旧率；平均原值 = (期初 + 期末原值) ÷ 2', 'const t = faTotals.value', None),
    ],
    'h1-6.deferred-tax-recalc': [
        ('暂时性差异 = 账面价值 − 计税基础；DTA/DTL = 差异 × 税率', 'const t = faTotals.value', None),
    ],
    'h1-6.anomalies': [
        ('成新率<20% / 增减率>50% / 比率变动>阈值(pp 5 / 相对 20%)', 'const flags: AnomalyFlag[] = []', None),
    ],
    'h1-7.net-value': [
        ('原值 − 累计折旧 − 减值准备', 'return originalCost - accDepreciation - impairment', None),
    ],
    'h1-7.coverage-rate': [
        ('已检查金额 ÷ 本期增加合计 × 100%', 'return {', None),
    ],
    'h1-7.trace-amount-diff': [
        ('源单据金额 − 账面入账金额', 'row.amountDiff = round2(_num(row.sourceAmount) - _num(row.bookAmount))', None),
    ],
    'h1-7.needs-amount-mismatch-warning': [
        ('|账面原值 − 发票/合同金额| > 1 元', 'const book = _num(row.originalCost)', None),
    ],
    'h1-7.needs-provisional-dep-warning': [
        ('暂估入账 ∧ 无折旧起算日/验收日/增加日', "const isProv = row.isProvisional === 'Y' || String(row.remark || '').includes('暂估')", None),
    ],
    'h1-7.cip-transfer-in-total': [
        ('Σ(增加方式=在建工程转入)原值', '.filter((r) => isCipTransferMethod(r.additionMethod))', None),
    ],
    'h1-7.cash-paid-total': [
        ('Σ 样本支付金额', 'calcSubtotal(rows.value.map((r) => r.paymentAmount)),', None),
    ],
    'h1-8.net-value': [
        ('原值 − 累计折旧 − 减值准备', 'return originalCost - accDepreciation - impairment', None),
    ],
    'h1-8.disposal-gain-loss': [
        ('处置收入 − 净值 − 处置费用', 'return income - netValue - disposalCost', None),
    ],
    'h1-8.coverage-rate': [
        ('样本原值合计 ÷ 本期减少合计 × 100%', 'return {', None),
    ],
    'h1-8.needs-scrap-residual-warning': [
        ('报废/损毁 ∧ 清理收入=0 ∧ 净值>0', 'if (!isScrapMethod(row.disposalMethod)) return false', None),
    ],
    'h1-12.straight-line': [
        ('原值 × (1 − 残值率) ÷ 使用年限 ÷ 12', 'if (usefulLifeYears <= 0) return 0', None),
    ],
    'h1-12.double-declining': [
        ('账面净值 × 2 ÷ 使用年限 ÷ 12；最后 24 个月转直线法(净值 ÷ 剩余月数)', 'if (usefulLifeYears <= 0 || totalMonths <= 0) return 0', None),
    ],
    'h1-12.sum-of-years': [
        ('原值 × (1 − 残值率) × 剩余年限 ÷ 年数总和 ÷ 12', 'if (usefulLifeYears <= 0) return 0', None),
    ],
    'h1-12.units-of-production': [
        ('原值 × (1 − 残值率) ÷ 预计总工作量 × 当月工作量', 'if (totalUnits <= 0) return 0', None),
    ],
    'h1-12.depreciation-with-impairment': [
        ('减值后 = (账面净值 − 残值) ÷ 剩余月数；减值前按原月折旧接力', 'const totalMonths = usefulLifeYears * 12', None),
    ],
    'h1-12.multi-impairment-test': [
        ('各段 = (原值 − 累计折旧 − 累计减值 − 残值) ÷ 剩余月数', 'const salvage = input.cost * input.salvageRate', None),
    ],
    'h1-12.full-depreciation-date': [
        ('开始使用次月 + 使用月限 − 1 天所在月末', 'const start = parseDepDate(startDate)', None),
    ],
    'h1-12.monthly-dep-diff': [
        ('账面月折旧 − 测算月折旧 / 账面累计 − 测算累计', 'const pe = periodEnd.value || undefined', None),
    ],
    'h1-13.row-alloc-sum': [
        ('生产成本 + 制造费用 + 销售费用 + 管理费用 + 研发费用 + 其他', 'return (', None),
    ],
    'h1-13.is-row-balanced': [
        ('行分配合计 = H1-12 该类别折旧总额', 'if (row._isSummary || row._isReconcile) return true', None),
    ],
    'h1-13.col-totals': [
        ('各费用科目 Σ(各分类分配额)', 'const t = {', None),
    ],
    'h1-13.vs-h12-diff': [
        ('Σ 分配 − H1-12 折旧总额', 'const categoryDiffs = computed(() => {', None),
    ],
    'h1-13.reconciliation-rows': [
        ('本表各费用列合计 − 对方底稿(F5/F2/K8/K9/I6)折旧数', 'const snap = counterpartSnapshot.value', None),
    ],
    'h1-14.indications': [
        ('市价下跌/技术法律环境变化/市场利率提高/陈旧损坏/闲置终止使用/绩效低于预期 任一=是→存在迹象', 'const calcRows = ref<ImpairmentCalcRow[]>([])', None),
    ],
    'h1-14.recoverable-amount': [
        ('MAX(公允价值减处置费用净额③, 预计未来现金流量现值④)', 'Math.max(fairValueLessDisposal.value, dcfResult.value.totalPV),', None),
    ],
    'h1-14.required-provision': [
        ('MAX(账面价值② − 可收回金额⑤, 0)', 'row.recoverableAmount = Math.max(Number(row.fairValueLessDisposal) || 0, Number(row.dcfValue) || 0)', None),
    ],
    'h1-14.supplement-total': [
        ('MAX(应计提⑥ − 已计提⑦, 0)', 'const overProvisionTotal = computed(() => Math.max(-totalDiff.value, 0))', None),
    ],
    'h1-14.category-totals': [
        ('按固定资产类别 Σ(账面/可收回/应计提/已计提/补提)', 'const map = new Map<string, ImpCategoryTotal>()', None),
    ],
    'h1-14.dcf-sync-check': [
        ('H1-14 行 ③公允净额/④DCF − H1-15 同名资产组测算值', 'return calcRows.value.map((row) => {', None),
    ],
    'h1-14.k11-reconcile': [
        ('H1-14 本期补提合计 − K11 固定资产减值损失', 'const h14Supplement = supplementTotal.value', None),
    ],
    'h1-15.resolve-fair-value': [
        ('公允价值(销售协议价>活跃市场价>估计价) − 处置费用合计', "if (fv.salesAgreementPrice > 0) return { value: fv.salesAgreementPrice, source: '销售协议价格' }", None),
    ],
    'h1-15.cost-of-equity': [
        ('无风险利率 + β × (市场收益率 − 无风险利率)', 'return rf + beta * (rm - rf)', None),
    ],
    'h1-15.wacc-after-tax': [
        ('权益占比×权益成本 + 债务占比×债务成本×(1−税率)', 'const total = totalDebt + totalEquity', None),
    ],
    'h1-15.pre-tax-discount-rate': [
        ('税后 WACC ÷ (1 − 税率)', 'const t = taxRate / 100', None),
    ],
    'h1-15.dcf-present-value': [
        ('Σ(现金流ᵢ ÷ (1 + 折现率)^ᵢ)', 'if (cashFlows.length === 0) return 0', None),
    ],
    'h1-15.terminal-value': [
        ('永续现金流 ÷ (折现率 − 增长率)', 'if (discountRate <= growthRate) return 0', None),
    ],
    'h1-15.recoverable-amount': [
        ('MAX(公允价值减处置费用净额, DCF 总现值)', 'Math.max(fairValueLessDisposal.value, dcfResult.value.totalPV),', None),
    ],
    'h1-15.implied-impairment': [
        ('MAX(账面价值 − 可收回金额, 0)', 'Math.max(bookValue.value - recoverableAmount.value, 0),', None),
    ],
    'h1-15.sensitivity-matrix': [
        ('折现率 ± 偏移 × 增长率 ± 偏移 → 可收回金额网格', 'const baseRate = effectiveDiscountRate.value / 100', None),
    ],
    'h1-19.lease-return-rate': [
        ('净收益 ÷ 原值 × 100%', 'if (originalCost === 0) return null', None),
    ],
    'h1-20.finance-lease-receivable': [
        ('最低租赁收款额 + 初始直接费用', 'return (Number(minLeaseReceipt) || 0) + (Number(initialDirectCosts) || 0)', None),
    ],
    'h1-20.gross-lease-investment': [
        ('最低租赁收款额 + 未担保余值 + 初始直接费用', 'unguaranteedResidual = 0,', None),
    ],
    'h1-20.unearned-finance-income': [
        ('(最低租赁收款额 + 未担保余值) − 租赁投资净额', 'unguaranteedResidual = 0,', None),
    ],
    'h1-20.pv-to-fv-ratio': [
        ('租赁付款额现值 ÷ 公允价值 × 100%', 'if (!(Number(fairValue) > 0)) return null', None),
    ],
    'h1-20.solve-lease-implicit-rate-pct': [
        ('求解 r 使 NPV(r)=0：−净投资 + Σ租金/(1+r)^t + 未担保余值/(1+r)^n = 0', 'const net = Number(opts.netInvestment) || 0', None),
    ],
    'h1-20.build-finance-lease-amortization': [
        ('融资收入 = 期初净投资 × 内含利率；净额减少 = 租金 − 融资收入；期末 = 期初 − 净额减少', 'const rate = (Number(opts.implicitRatePct) || 0) / 100', None),
    ],
    'note.derive-fully-depreciated-from-detail': [
        ('净值 ≤ 原值 × 残值率(默认5%) ∧ 累计折旧>0 → 按类别汇总账面原值', 'detailRows: Array<{', None),
    ],
    'note.derive-soe-fully-depreciated': [
        ('按国企分类标签汇总账面原值（净值≤残值 ∧ 累计折旧>0）', 'detailRows: Record<string, unknown>[],', None),
    ],
}

PIN_EXEMPT: dict[str, str] = {}

#: 键清单夹具（波次 2.5 现扫 15 键）：非空 ⇒ standard_suite 的反向断言生效（三集合覆盖全部 id）
KEYS_FIXTURE = REPO / "backend/tests/fixtures/value_source_keys/h1.txt"

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_min=0.99, host_sheet_keys=_host_dispatch_keys(), keys_fixture=KEYS_FIXTURE, read=_read,
)))



def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 程序表 / 无元数据覆盖的检查表等分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_h1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    H1 默认页签名全部带编码形态（H1-12 取「折旧测算表（不含减值）-直线法H1-12」）⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()