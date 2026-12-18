# -*- coding: utf-8 -*-
"""G7 长期股权投资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g7.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G7 的数据表。

科目专有判据：
- 页签解析 ``g7_formula_instance.resolve_g7_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G7 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G7_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g7_formula_instance import resolve_g7_sheet_code
from app.services.formula_hub.g7_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G7_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG7FormulaEngine.ts",
    COMPOSABLES / "useG7LonTerFormulaEngine.ts",
    COMPOSABLES / "useG7SubFormulaEngine.ts",
    COMPOSABLES / "useG7EquityMethodFormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G7A': 'g7-long-term-equity-main/core/G7TabProcedure.vue',
    'G7-1': 'g7-long-term-equity-main/core/G7TabAdjudication.vue',
    'G7-2': 'g7-long-term-equity-main/core/G7TabDetail.vue',
    'G7-3': 'g7-long-term-equity-main/core/G7TabAdjustment.vue',
    'G7-4': 'g7-long-term-equity-method/info/G7TabBasicInfo.vue',
    'G7-5': 'g7-long-term-equity-method/info/G7TabFinancialInfo.vue',
    'G7-6': 'g7-long-term-equity-method/info/G7TabAccountingPolicy.vue',
    'G7-7': 'g7-long-term-equity-subsidiary/initial/G7TabControlJudgment.vue',
    'G7-8': 'g7-long-term-equity-subsidiary/initial/G7TabSameControlMeasurement.vue',
    'G7-9': 'g7-long-term-equity-subsidiary/initial/G7TabNotSameControlMeasurement.vue',
    'G7-10': 'g7-long-term-equity-subsidiary/subsequent/G7TabSubsequentMeasurement.vue',
    'G7-11': 'g7-long-term-equity-subsidiary/disposal/G7TabDisposalSingle.vue',
    'G7-12': 'g7-long-term-equity-subsidiary/disposal/G7TabDisposalPackage.vue',
    'G7-13': 'g7-long-term-equity-method/calculation/G7TabInvestmentCostTest.vue',
    'G7-14': 'g7-long-term-equity-method/calculation/G7TabEquityMethodCalc.vue',
    'G7-15': 'g7-long-term-equity-method/calculation/G7TabInternalTransaction.vue',
    'G7-16': 'g7-long-term-equity-method/impairment/G7TabUnrecognizedLoss.vue',
    'G7-17': 'g7-long-term-equity-method/impairment/G7TabImpairmentTest.vue',
    'G7-18': 'g7-long-term-equity-subsidiary/voucher/G7TabVoucherCheck.vue',
    '附注上市': 'g7-long-term-equity-main/disclosure/G7TabDisclosureListed.vue',
    '附注国企': 'g7-long-term-equity-main/disclosure/G7TabDisclosureSOE.vue',
}
HOST = 'GtG7LongTermEquityMain.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G7 无计算的表 → 理由（已迁 subject_guard_registry.G7_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G7_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G7",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g7-1.adjusted-amount': [('未审数 + AJE + RJE', 'return unadjusted + aje + rje', None)],
    'g7-1.change-rate': [('(current − prior) ÷ prior', 'return (current - prior) / prior', None)],
    'g7-1.debit-balance': [('期初审定 + 借方发生 − 贷方发生', 'return opening + debit - credit', None)],
    'g7-1.g7-account-code': [('期末审定合计 − 试算平衡表数(1511)', "const DRAFT_PREFIX = 'g7-main-draft'", None)],
    'g7-10.cost-method-income': [('被投资方宣告现金股利 × 持股比例', 'return Math.round((parseNum(dividend) * parseNum(ratio)) * 100) / 100', None)],
    'g7-10.dividend-variance': [('应享有股利 − 实际入账股利', 'return Math.round((parseNum(entitled) - parseNum(recorded)) * 100) / 100', None)],
    'g7-10.nci-equity-adjustment': [('购买成本② − 按新增比例享有净资产份额④', 'return Math.round((parseNum(purchaseCost) - parseNum(shareOfNetAssets)) * 100) / 100', None)],
    'g7-10.partial-disposal-individual-gain': [('处置对价④ − 处置日账面① × 减少比例③ ÷ 原比例②', 'const disposedCarrying = (parseNum(bookValue) * parseNum(reducedRatio)) / orig', None)],
    'g7-11.disposal-gain': [('处置对价 − 处置日账面 − 应收股利 + 可转损益OCI', 'return Math.round((parseNum(price) - parseNum(bookValue) - parseNum(dividend) + parseNum(oci)) * 100) / 100', None)],
    'g7-12.calculate-package-row': [('Σ |各次股权变动比例|', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-2': [('MAX(0, 原持股比例 − 累计处置比例)', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-3': [('个别报表账面 × (累计处置比例 ÷ 原持股比例)', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-4': [('剩余股权公允价值 − 剩余账面价值', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-5': [('重新计量利得 + 可转损益OCI（联营合营部分按处置比例）', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-6': [('累计对价 + 剩余股权公允价值 − 合并层面净资产 − 商誉 + 可转损益OCI + 前期各次交易差额', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.calculate-package-row-7': [('权益法比例 × 处置前利润 × 盈余公积计提比例 / × (1 − 计提比例)', '? round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-12.sync-row-from-steps': [('Σ 各次交易对价', 'const cumulativePrice = round(steps.reduce((s, step) => s + parseNum(step.consideration), 0))', None)],
    'g7-13.goodwill': [('初始投资成本 − 享有份额', 'return Math.round((parseNum(initialCost) - parseNum(shareOfNetAssets)) * 100) / 100', None)],
    'g7-13.investment-cost': [('支付对价 + 直接相关费用', 'return Math.round((parseNum(consideration) + parseNum(directCosts)) * 100) / 100', None)],
    'g7-13.share-of-net-assets': [('净资产公允价值 × 持股比例', 'return Math.round((parseNum(netAssetFV) * parseNum(ratio)) * 100) / 100', None)],
    'g7-14.adjusted-net-profit': [('报告净利润 − 内部交易 − 公允价值折旧 + 政策调整 + 其他', 'return Math.round((parseNum(value) * parseNum(ratio)) * 100) / 100', None)],
    'g7-14.closing-recon-variance': [('长投账面余额 − G7-2 审定期末总额', 'return Math.round((parseNum(transactionAmount) * parseNum(grossMargin)) * 100) / 100', None)],
    'g7-14.equity-method-balance': [('期初 + 投资收益 + OCI + 其他权益 − 股利', 'Math.round((parseNum(opening)', None)],
    'g7-14.equity-share': [('值 × 持股比例', 'return Math.round((parseNum(value) * parseNum(ratio)) * 100) / 100', None)],
    'g7-14.ltei-book-balance': [('投资成本期末 + 损益调整期末 + OCI期末 + 其他权益变动期末', 'const share = Math.round(parseNum(auditedNetAssets) * parseNum(ratio) * 100) / 100', None)],
    'g7-14.net-asset-share-variance': [('长投账面余额 − 经审计净资产 × 持股比例', 'const share = Math.round(parseNum(auditedNetAssets) * parseNum(ratio) * 100) / 100', None)],
    'g7-15.elimination-amount': [('顺流:未实现利润全额 / 逆流:未实现利润 × 持股比例', 'return Math.round(profit * 100) / 100', None)],
    'g7-15.unrealized-profit': [('交易金额 × 毛利率', 'return Math.round((parseNum(transactionAmount) * parseNum(grossMargin)) * 100) / 100', None)],
    'g7-16.allocate-excess-loss-waterfall': [('依次冲减：投资账面 → 长期应收 → 其他长期权益（预计负债须职业判断，不自动确认）', 'remaining = ROUND2(remaining - reduceInvestment)', None)],
    'g7-16.recalc-unrecognized-loss-row': [('投资账面价值 + 长期应收款 + 其他长期权益 + 预计负债', 'const diff = parseNum(row.cumulativeLoss) - parseNum(row.totalLongTermEquity)', None)],
    'g7-16.recalc-unrecognized-loss-row-2': [('MAX(0, 应享累计亏损 − 长期权益合计)', 'const diff = parseNum(row.cumulativeLoss) - parseNum(row.totalLongTermEquity)', None)],
    'g7-16.recalc-unrecognized-loss-row-3': [('MAX(0, 超额亏损 − 已冲减投资 − 已冲减长期应收 − 已冲减其他权益 − 已确认预计负债)', 'const diff = parseNum(row.cumulativeLoss) - parseNum(row.totalLongTermEquity)', None)],
    'g7-16.recalc-unrecognized-loss-row-4': [('期末未确认投资损失 − 上期累计未确认', 'const diff = parseNum(row.cumulativeLoss) - parseNum(row.totalLongTermEquity)', None)],
    'g7-16.validate-unrecognized-loss-rows': [('各项冲减金额 ≤ 对应长期权益账面价值；合计 ≤ 超额亏损', 'const sum = ROUND2(r1 + r2 + r3 + r4)', None)],
    'g7-17.impairment-amount': [('MAX(0, 账面价值 − 可收回金额)', 'const diff = parseNum(bookValue) - parseNum(recoverableAmount)', None)],
    'g7-17.recoverable-amount': [('MAX(公允价值减处置费用后净额, 使用价值)', 'Math.max(parseNum(fairValueLessDisposal), parseNum(valueInUse)) * 100,', None)],
    'g7-18.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const sumD = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g7-2.book-value': [('期末小计(成本+权益法调整) − 期末减值准备', 'amountSub(gross.closing, impairment.closing)', None)],
    'g7-2.ending-cost': [('期初投资成本 + 新增投资 − 处置减少', 'amountSum(g7Num(row.openingAmount), g7Num(row.increaseAmount))', ('recalcG7CostRow', 'audit-platform/frontend/src/components/workpaper/composables/g7DetailModel.ts'))],
    'g7-2.ending-equity-adj': [('期初权益法调整 + 权益法增加 − 权益法减少', 'row.equityIncreaseSubtotal = amountSum(', None)],
    'g7-3.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const sumD = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g7-4.holding-ratio-total': [('直接持股比例 + 间接持股比例', 'return (row.directHoldingRatio ?? 0) + (row.indirectHoldingRatio ?? 0)', None)],
    'g7-4.needs-holding-voting-reason': [('合计持股比例 ≠ 表决权比例 → 须填差异原因', 'return holding != null && Math.abs(holding - row.votingRatio) > 0.0001', None)],
    'g7-4.needs-less-than-half-control-reason': [('子公司 且 表决权比例 < 50% → 须填控制原因', "return row.groupType === 'subsidiary' && row.votingRatio != null && row.votingRatio < 50", None)],
    'g7-4.needs-majority-no-control-reason': [('非子公司 且 表决权比例 > 50% → 须填未控制原因', '&& row.votingRatio >= 50', None)],
    'g7-5.count-unaudited-financial-rows': [('Σ auditStatus ∈ {未审, 待确认} 的行数', "if (row.auditStatus === '未审') unaudited += 1", None)],
    'g7-5.financial-change-amount': [('本年金额 − 上年金额', 'return Math.abs(rate) > 0.5', None)],
    'g7-5.financial-change-rate': [('变动额 ÷ 上年金额', 'return Math.abs(rate) > 0.5', None)],
    'g7-5.is-financial-rate-warning': [('|变动率| > 50% → 橙色高亮', 'return Math.abs(rate) > 0.5', None)],
    'g7-6.persist-rows': [('判定「不一致」且调整说明为空 → 阻止落库', 'const shown = missingNote.length <= 3', None)],
    'g7-6.policy-adj-total': [('Σ 判定为「不一致」行的调整金额', "if (row.isConsistent === '一致') s.consistent++", None)],
    'g7-6.try-auto-consistent': [('归一化(被投资方政策) = 归一化(投资方政策) → 一致', 'const shown = missingNote.length <= 3', None)],
    'g7-7.derive-control-triad-hint': [('权力/可变回报/运用权力影响回报 三区段均有「是」 → 控制', "const powerYes = yesCount(sections.find(s => s.id === 'power'))", None)],
    'g7-7.derive-g7-control-route': [('控制+同一控制→G7-8；控制+非同一控制→G7-9；共同控制/重大影响→G7-13、G7-14', "return { code: 'G7-8', label: '转同一控制下企业合并初始计量测试', tone: 'success' }", None)],
    'g7-7.validate-questionnaire-overall': [('（六）综合判断各维度均须有判断结果 → 方可保存', "const overall = sections.find(s => s.id === 'overallJudgment')", None)],
    'g7-8.same-control-cost': [('被合并方账面净资产 × 持股比例', 'moneyCalc.mul(amount(row.ownerEquityBookValue), amount(row.ownershipRatio))', None)],
    'g7-8.same-control-merger-difference': [('初始投资成本③ − 支付对价合计④', 'moneyCalc.sub(row.initialInvestmentCost, row.totalConsideration)', None)],
    'g7-8.same-control-step-cost': [('合并日净资产账面价值④ × 累计持股比例①', 'moneyCalc.mul(mergerDateNetAssets, cumulativeRatio)', None)],
    'g7-9.goodwill': [('初始投资成本 − 享有可辨认净资产公允价值份额', 'moneyCalc.sub(row.initialInvestmentCost, row.shareOfFV)', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset({'G7A', 'G7-1', 'G7-2', 'G7-3', 'G7-4', 'G7-5', 'G7-6', 'G7-7', 'G7-8', 'G7-9', 'G7-10', 'G7-11', 'G7-12', 'G7-13', 'G7-14', 'G7-15', 'G7-16', 'G7-17', 'G7-18', '附注上市', '附注国企'})
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '完整Excel'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g7FormulaSheets.ts"), "G7_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """G7 子宿主（EquityMethod / EquitySubsidiary）用 activeComponent 编码键分发、主宿主字面量是英文键 ⇒
    期望 = 子宿主编码键清单 _EXTRA_HOST_KEYS（与页签清单逐键核对，多宿主事实写死在本守卫）。
"""
    return _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g7FormulaSheets.ts")
    start = text.index("{", text.index("G7_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g7SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G7_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*(?:'([^']+)'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 完整Excel / 参考材料等不挂公式的分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_g7_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g7_sheet_code(label) for key, label in labels.items()
             if resolve_g7_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G7 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g7.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        pytest.skip("键清单夹具待任务 3.5 真库现扫刷新后填充")
        return
    for b in BINDINGS:
        assert any(ln.startswith(f"{b.item}:{b.row}:{b.field}") for ln in keys), \
            f"{b.meta_id} 绑定的键 {b.item}:{b.row}:{b.field} 不在键清单夹具"


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
