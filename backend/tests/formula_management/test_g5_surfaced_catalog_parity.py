# -*- coding: utf-8 -*-
"""G5 长期应收款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G5 的数据表。

科目专有判据：
- 页签解析 ``g5_formula_instance.resolve_g5_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G5 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G5_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g5_formula_instance import resolve_g5_sheet_code
from app.services.formula_hub.g5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G5_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG5LonTerFormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G5A': 'g5-long-term-receivable/core/G5TabProcedure.vue',
    'G5-1': 'g5-long-term-receivable/core/G5TabAdjudication.vue',
    'G5-2': 'g5-long-term-receivable/core/G5TabBalanceDetail.vue',
    'G5-3': 'g5-long-term-receivable/core/G5TabBadDebtDetail.vue',
    'G5-4': 'g5-long-term-receivable/core/G5TabAdjustment.vue',
    'G5-5': 'g5-long-term-receivable/measurement/G5TabLeaseAmortization.vue',
    'G5-6': 'g5-long-term-receivable/measurement/G5TabInstallmentSales.vue',
    'G5-7': 'g5-long-term-receivable/measurement/G5TabFactoringCheck.vue',
    'G5-8': 'g5-long-term-receivable/measurement/G5TabEclPolicy.vue',
    'G5-9': 'g5-long-term-receivable/impairment/G5TabStageClassification.vue',
    'G5-10': 'g5-long-term-receivable/impairment/G5TabImpairmentCalc.vue',
    'G5-11': 'g5-long-term-receivable/impairment/G5TabReversalWriteoff.vue',
    'G5-12': 'g5-long-term-receivable/voucher/G5TabVoucherCheck.vue',
    '附注上市': 'g5-long-term-receivable/core/G5TabDisclosureListed.vue',
    '附注国企': 'g5-long-term-receivable/core/G5TabDisclosureSOE.vue',
}
HOST = 'GtG5LongTermReceivable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G5 无计算的表 → 理由（已迁 subject_guard_registry.G5_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G5_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G5",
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
    'g5-1.audited-amount': [('未审 + AJE + RJE', 'return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)', None)],
    'g5-1.change-amount': [('期末审定 − 期初审定', 'const changeAmount = closingAdjusted - openingAdjusted', None)],
    'g5-1.tb-check': [('期末审定合计 − 试算平衡表数(1531)', 'const BUCKET_TO_ROW: Record<string, { gross: string; provision?: string }> = {', None)],
    'g5-2.end-balance': [('期末余额 = 合同总额 − 已收回金额', 'row.closingBalance = parseNum(row.contractAmount) - parseNum(row.recoveredAmount)', None)],
    'g5-3.balanced': [('Σ 借方金额 = Σ 贷方金额', 'const isBalanced = computed(() => isDebitCreditBalanced(', None)],
    'g5-3.totals': [('Σ 期初审定 / 本期计提 / 本期转回 / 本期转销 / 期末审定', 'const openingAudited = round2(openingUnadjusted + openingAdjustment)', None)],
    'g5-5.build-reconcile-row': [('最低租赁收款额 + 未担保余值期末 + 初始直接费用', 'const last = periods[periods.length - 1]', None)],
    'g5-5.carrying-amount': [('净投资期末 − 减值准备 − 已核销', 'const carryingAmount = netEnding - impairment - writtenOff', None)],
    'g5-5.ending-receivable': [('期初应收 − 本期收款；期初未实现 − 本期收益', 'return parseNum(openingReceivable) - parseNum(periodCollection)', None)],
    'g5-5.lease-financing-income': [('期初净投资额 × 内含利率', 'return parseNum(netInvestment) * parseNum(implicitRate)', None)],
    'g5-5.net-investment': [('应收融资租赁款 − 未实现融资收益', 'return parseNum(receivable) - parseNum(unrealizedIncome)', None)],
    'g5-5.sync-minimum-lease-payment': [('各期租金 + 承租人担保余值 + 第三方担保余值', 'for (let i = 1; i < group.periods.length; i++) {', None)],
    'g5-5.validate-continuity': [('第N期期初应收/未实现 = 第N-1期期末（容差 0.01）', 'for (let i = 1; i < group.periods.length; i++) {', None)],
    'g5-5.variance': [('审计期末 − 账面期末', 'const last = periods[periods.length - 1]', None)],
    'g5-6.ending-receivable': [('期初应收 − 本期收款；期初摊余 + 本期收益 − 本期收款', 'return parseNum(openingReceivable) - parseNum(periodCollection)', None)],
    'g5-6.installment-financing-income': [('期初摊余成本 × 实际利率', 'return parseNum(amortizedCost) * parseNum(effectiveRate)', None)],
    'g5-6.net-investment': [('期初应收 − 期初未实现', 'return parseNum(receivable) - parseNum(unrealizedIncome)', None)],
    'g5-6.recalc-initial': [('应收总额 − 公允价值', 'group.initial.unrealizedIncome =', None)],
    'g5-6.received-principal': [('本期收款 − 本期融资收益', 'period.principalCollected = collection - period.periodIncome', None)],
    'g5-6.validate-continuity': [('应收 + 未实现均需连贯（容差 0.01）', 'for (let i = 1; i < group.periods.length; i++) {', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '完整Excel'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g5FormulaSheets.ts"), "G5_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g5FormulaSheets.ts")
    start = text.index("{", text.index("G5_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g5SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G5_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g5_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g5_sheet_code(label) for key, label in labels.items()
             if resolve_g5_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G5 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g5.txt").read_text("utf-8").splitlines()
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
