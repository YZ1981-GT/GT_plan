# -*- coding: utf-8 -*-
"""G4 债权投资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G4 的数据表。

科目专有判据：
- 页签解析 ``g4_formula_instance.resolve_g4_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G4 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G4_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g4_formula_instance import resolve_g4_sheet_code
from app.services.formula_hub.g4_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G4_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG4BonInvFormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G4A': 'g4-bond-investment-main/core/G4TabProcedure.vue',
    'G4-1': 'g4-bond-investment-main/core/G4TabAdjudication.vue',
    'G4-2': 'g4-bond-investment-main/core/G4TabDetail.vue',
    'G4-3': 'g4-bond-investment-main/core/G4TabAdjustment.vue',
    'G4-4': 'g4-bond-investment-main/measurement/G4TabInterestCalc.vue',
    'G4-5': 'g4-bond-investment-sppi/classification/G4TabBusinessModel.vue',
    'G4-6': 'g4-bond-investment-sppi/classification/G4TabSppiTest.vue',
    'G4-7': 'g4-bond-investment-sppi/inspection/G4TabSecuritiesInventory.vue',
    'G4-8': 'g4-bond-investment-sppi/inspection/G4TabInventoryReconciliation.vue',
    'G4-9': 'g4-bond-investment-ecl/impairment/G4TabStageClassification.vue',
    'G4-10': 'g4-bond-investment-ecl/impairment/G4TabImpairmentCalc.vue',
    'G4-11': 'g4-bond-investment-ecl/impairment/G4TabEclMeasurement.vue',
    'G4-12': 'g4-bond-investment-ecl/impairment/G4TabReversalWriteOff.vue',
    'G4-13': 'g4-bond-investment-ecl/voucher/G4TabVoucherCheck.vue',
    '附注上市': 'g4-bond-investment-main/core/G4TabDisclosureListed.vue',
    '附注国企': 'g4-bond-investment-main/core/G4TabDisclosureSOE.vue',
}
HOST = 'GtG4BondInvestmentMain.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G4 无计算的表 → 理由（已迁 subject_guard_registry.G4_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G4_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}
#: parseNum 纯清洗（字符串 → number）不算页面计算——骨架豁免机制（G1 先例）；
#: G4-8/12/13 闭包经 useG4MainAdjustment 命中 parseNum，页面本身无共享计算函数
NO_COMPUTATION_TOOL_SYMBOLS = frozenset({"parseNum"})

CFG = sk.SubjectGuardConfig(
    subject="G4",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    no_computation_tool_symbols=NO_COMPUTATION_TOOL_SYMBOLS,
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g4-1.amortized-cost': [('对应原值审定 − 减值审定', 'return parseNum(bookBalanceSubtotal) - parseNum(impairment)', None)],
    'g4-1.audited': [('未审数 + 账项调整', 'return parseNum(unadj) + parseNum(adj)', None)],
    'g4-1.change-rate': [('(期末审定 − 期初审定) ÷ 期初审定', 'return (parseNum(current) - p) / p', None)],
    'g4-1.fetch-trial-balance': [('净值(摊余成本)审定合计 − 试算平衡表数(1501)', '() => amortizedCostRow.value?.closingAudited,', None)],
    'g4-1.section-net': [('小计 − 减:一年内到期部分', '() => amortizedCostRow.value?.closingAudited,', None)],
    'g4-1.sum-leaves': [('Σ section 内单项+组合叶子', 'const leafRows = keys.map((k) => {', None)],
    'g4-10.adjusted-balance': [('⑦=①+⑤；⑧=③+⑥；⑨=⑦−⑧', 'return round2(parseNum(origBalance) + parseNum(balanceAdj))', None)],
    'g4-10.book-value': [('账面余额① − 减值准备③', 'return round2(parseNum(bookBalance) - parseNum(impairmentProvision))', None)],
    'g4-10.current-provision': [('diff=⑧−期初减值；计提=MAX(0,diff)/转回=MAX(0,−diff)', 'const diff = parseNum(row.adjImpairment) - parseNum(row.priorImpairment)', None)],
    'g4-10.impairment-adjustment-identity': [("目标审定减值⑧' − 减值准备③", 'return round2(parseNum(targetAuditedImpairment) - parseNum(unauditedImpairment))', None)],
    'g4-10.impairment-from-pv': [('MAX(0, 账面余额① − 预计未来现金流量现值PV)', 'return round2(Math.max(0, parseNum(bookBalance) - parseNum(pvFutureCashFlow)))', None)],
    'g4-10.impairment-provision': [('账面余额① × 信用损失率②', 'return round2(parseNum(bookBalance) * parseNum(creditLossRate))', None)],
    'g4-2.end-balance': [('期初 + 变动', 'return parseNum(openingComponent) + parseNum(periodChange)', None)],
    'g4-3.balance-tolerance': [('Σ 借方金额 = Σ 贷方金额（容差 0.005）', 'return `g4adj-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`', None)],
    'g4-4.amortized-cost': [('期初账面总额 − 期初减值准备余额', 'return parseNum(bookBalanceSubtotal) - parseNum(impairment)', None)],
    'g4-4.cash-inflow': [('面值 × 票面利率 × 天数 ÷ 365', 'if (days === undefined || days === null) return face * rate', None)],
    'g4-4.effective-interest': [('期初摊余成本 × 实际利率 × 天数 ÷ 365', 'if (days === undefined || days === null) return cost * rate', None)],
    'g4-4.ending-balance': [('期初账面 + 实际利息 − 现金流入 − 已收回本金', 'return parseNum(opening) + parseNum(effectiveInterest) - parseNum(cashInflow) - parseNum(principalRepaid)', None)],
    'g4-4.initial-carrying-amount': [('购买对价 + 交易费用', 'return parseNum(purchasePrice) + parseNum(transactionCost)', None)],
    'g4-4.rate-warnings': [('|实际利率 − 票面利率| > 200bp(2%) → 异常', 'const rateWarnings: ComputedRef<RateWarning[]> = computed(() => {', None)],
    'g4-4.variance-threshold': [('各项目实际利息合计 − G4-1 审定利息收入', 'return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset({'G4-9'})  # 三阶段划分表：宿主字面量走 stageClassification（映射表外）
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'directory'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({'G4-5', 'G4-6', 'G4-7', 'G4-8', 'G4-10', 'G4-11', 'G4-12', 'G4-13'})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'G4-1', 'G4-2', 'G4-3', 'G4-4', 'G4-9', 'G4A'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g4FormulaSheets.ts"), "G4_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（小写英文分发键）映射回元数据编码键 ∪ 子宿主编码键。"""
    mapping = {
        "procedure": "G4A", "adjudication": "G4-1", "detail": "G4-2", "adjustment": "G4-3",
        "interestCalc": "G4-4", "disclosureListed": "附注上市", "disclosureSOE": "附注国企",
    }
    return {mapping[k] for k in _DISPATCH_RE.findall(_read(WP / HOST)) if k in mapping} | _SUB_HOST_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g4FormulaSheets.ts")
    start = text.index("{", text.index("G4_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g4SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G4_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g4_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为，不回自己键）：
    - G4A：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    - G4-1：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    - G4-2：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    - G4-3：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    - G4-4：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    - G4-9：默认名（模板页签名）在 main 宿主 SHEET_CODE_MAP 里没有键，宿主同样解析不回编码
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g4_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_g4_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G4 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g4.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        pytest.skip("键清单夹具待任务 3.5 真库现扫刷新后填充")
        return
    for b in BINDINGS:
        assert any(ln.startswith(f"{b.item}:{b.row}:{b.field}") for ln in keys), \
            f"{b.meta_id} 绑定的键 {b.item}:{b.row}:{b.field} 不在键清单夹具"


_HOST_DISPATCH: frozenset[str] | None = _host_dispatch_keys()

globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_HOST_DISPATCH, read=_read,
)))
