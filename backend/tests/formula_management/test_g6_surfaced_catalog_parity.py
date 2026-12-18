# -*- coding: utf-8 -*-
"""G6 其他债权投资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g6.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G6 的数据表。

科目专有判据：
- 页签解析 ``g6_formula_instance.resolve_g6_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G6 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G6_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g6_formula_instance import resolve_g6_sheet_code
from app.services.formula_hub.g6_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G6_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
#: useG6EclFormulaEngine 是 ECL 纯函数库，经 useG6EclImpairmentCalc 间接被 G6-12/13 消费
#: （spec g-cycle 波次 1：不列则 engine 导出名污染 G6-11/G6-13 的无计算证伪）
SHARED = frozenset({
    COMPOSABLES / "useG6OthBonFormulaEngine.ts",
    REPO / "audit-platform/frontend/src/composables/useG6EclFormulaEngine.ts",
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G6A': 'g6-other-bond-investment-main/core/G6TabProcedure.vue',
    'G6-1': 'g6-other-bond-investment-main/core/G6TabAdjudication.vue',
    'G6-2': 'g6-other-bond-investment-main/core/G6TabDetail.vue',
    'G6-3': 'g6-other-bond-investment-main/core/G6TabBadDebtDetail.vue',
    'G6-4': 'g6-other-bond-investment-main/core/G6TabAdjustment.vue',
    'G6-5': 'g6-other-bond-investment-sppi/fair-value/G6TabFairValueTest.vue',
    'G6-6': 'g6-other-bond-investment-sppi/interest/G6TabInterestCalculation.vue',
    'G6-7': 'g6-other-bond-investment-sppi/classification/G6TabBusinessModel.vue',
    'G6-8': 'g6-other-bond-investment-sppi/classification/G6TabSppiTest.vue',
    'G6-9': 'g6-other-bond-investment-sppi/inspection/G6TabSecuritiesInventory.vue',
    'G6-10': 'g6-other-bond-investment-sppi/inspection/G6TabInventoryRollForward.vue',
    'G6-11': 'g6-other-bond-investment-ecl/impairment/G6TabStageClassification.vue',
    'G6-12': 'g6-other-bond-investment-ecl/impairment/G6TabImpairmentCalc.vue',
    'G6-13': 'g6-other-bond-investment-ecl/impairment/G6TabEclMeasurement.vue',
    'G6-14': 'g6-other-bond-investment-ecl/impairment/G6TabReversalWriteOff.vue',
    'G6-15': 'g6-other-bond-investment-ecl/voucher/G6TabVoucherCheck.vue',
    '附注上市': 'g6-other-bond-investment-main/core/G6TabDisclosureListed.vue',
    '附注国企': 'g6-other-bond-investment-main/core/G6TabDisclosureSOE.vue',
}
HOST = 'GtG6OtherBondMain.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G6 无计算的表 → 理由（已迁 subject_guard_registry.G6_NO_COMPUTATION；G6-15 已补条目不再登记）
NO_COMPUTATION: dict[str, str] = G6_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G6",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    no_computation_tool_symbols=frozenset({"parseNum"}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g6-1.audited-amount': [('未审数 + 账项调整', 'return calcAdjustedAmount(unadj, adj)', None)],
    'g6-1.change-amount': [('期末审定 − 期初审定；÷ 期初审定', 'const changeAmount = Math.round((closingAudited - openingAudited) * 100) / 100', None)],
    'g6-1.g6-account-code': [('期末审定合计 − 试算平衡表数(1503)', "export const G6_4_STORAGE_KEY = 'G6-4-rows'", None)],
    'g6-12.adjusted-balance': [('⑦=①+⑤；⑧=③+⑥；⑨=⑦−⑧', 'return round2(parseNum(origBalance) + parseNum(balanceAdj))', None)],
    'g6-12.current-provision': [('diff=⑧−期初减值；计提=MAX(0,diff)/转回=MAX(0,−diff)', 'row.bookValue = Math.round((bal - parseNum(row.impairmentProvision)) * 100) / 100', None)],
    'g6-12.impairment-adjustment': [('Stage1/2: ⑤×②A + ①×(②A−②)；Stage3: 目标⑧−③', 'return round2(ba * ar + ob * (ar - or_))', None)],
    'g6-12.impairment-from-pv': [('MAX(0, 账面余额① − 预计未来现金流量现值PV)', 'return round2(Math.max(0, parseNum(bookBalance) - parseNum(pvFutureCashFlow)))', None)],
    'g6-12.impairment-provision': [('账面余额① × 信用损失率②', 'return round2(parseNum(bookBalance) * parseNum(creditLossRate))', None)],
    'g6-12.subtotal': [('Σ 各列（摊余成本 / 现值 / 减值准备 / 账面余额 / 调整）', "amortizedCost: sumColumn(rows, 'amortizedCost'),", None)],
    'g6-12.total-recovery-rate': [
        ('Σ现值 ÷ Σ账面余额', 'grandTotal.value.pvFutureCashFlow / bal',
         ('totalRecoveryRate', 'audit-platform/frontend/src/components/workpaper/composables/useG6EclImpairmentCalc.ts')),
    ],
    'g6-2.end-balance': [('期初 + 借方发生 − 贷方发生', 'const closingCost = calcPeriodEndComponent(r.openingCost, r.periodCostChange)', None)],
    'g6-4.balance-tolerance': [('Σ 借方金额 = Σ 贷方金额（容差 0.005）', 'return `g6adj-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`', None)],
    'g6-3.totals': [('Σ 期初审定 / 本期计提 / 本期转回 / 本期转销 / 期末审定', 'const openingUnadjusted = round2(leaves.reduce((s, r) => s + parseNum(r.openingUnadjusted), 0))', None)],
    'g6-11.stage-determination': [('已减值→Stage3；SICR且无豁免→Stage2；其余→Stage1', 'if (hasCreditImpairment) return \'Stage3\'',
         ('determineStage', 'audit-platform/frontend/src/composables/useG6EclFormulaEngine.ts'))],
    'g6-11.stage-summary': [('Σ 各审计阶段项目数；不一致 = 企业阶段 ≠ 审计阶段的行数', "if (row.auditStage === 'Stage1') stage1Count += 1", None)],
    'g6-13.term-adjusted-pd': [('1 − (1 − 边际PD)^(月数 ÷ 12)', 'const result = 1 - Math.pow(1 - pd, months / 12)', None)],
    'g6-13.ecl-rate-pd-lgd': [('ECL率 = 期限折算PD × 违约损失率（夹到 0~1）', 'const rate = parseNum(pd) * parseNum(lgd)', None)],
    'g6-13.ecl-rate-loss-rate': [('ECL率 = 基础损失率 + 前瞻性调整（夹到 0~1）', 'const rate = parseNum(baseLossRate) + parseNum(forwardLookingAdj)', None)],
    'g6-13.loss-rate-variance': [('|本期ECL率 − 上期历史损失率|', 'return Math.round(Math.abs(parseNum(eclRate) - parseNum(priorHistoricalLossRate)) * 1e6) / 1e6', None)],
    'g6-14.reversal-limit-check': [('转回金额 ≤ 累计已计提减值准备（容差 0.005）', 'return parseNum(reversalAmount) <= parseNum(accumulatedProvision) + 0.005', None)],
    'g6-14.column-total': [('Σ 各数值（保留 2 位小数）', 'const total = values.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g6-15.checked-amounts': [('检查合计 = Σ 凭证行借方（贷方）金额；检查比例 = 检查合计 ÷ 账面（总体）借贷方发生额', 'return denominator > 0 ? occurrenceDebitChecked.value / denominator : null', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'directory'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({'G6-5', 'G6-6', 'G6-7', 'G6-8', 'G6-9', 'G6-10', 'G6-11', 'G6-12', 'G6-13', 'G6-14', 'G6-15'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g6FormulaSheets.ts"), "G6_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（小写英文分发键）映射回元数据编码键 ∪ 子宿主编码键。"""
    mapping = {
        "procedure": "G6A", "adjudication": "G6-1", "detail": "G6-2", "badDebtDetail": "G6-3",
        "adjustment": "G6-4", "disclosureListed": "附注上市", "disclosureSOE": "附注国企",
    }
    return {mapping[k] for k in _DISPATCH_RE.findall(_read(WP / HOST)) if k in mapping} | _SUB_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g6FormulaSheets.ts")
    start = text.index("{", text.index("G6_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g6SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G6_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g6_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g6_sheet_code(label) for key, label in labels.items()
             if resolve_g6_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G6 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g6.txt").read_text("utf-8").splitlines()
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
