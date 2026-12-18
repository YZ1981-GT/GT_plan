# -*- coding: utf-8 -*-
"""G8 其他权益工具投资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g8.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G8 的数据表。

科目专有判据：
- 页签解析 ``g8_formula_instance.resolve_g8_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G8 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
- G8-5 / G8-6 核实有真计算（合计、勾稽、借贷平衡、覆盖率）已移出「无计算」并补条目
  （spec g-cycle-formula-second-tier-closure 波次 1，2026-12-18）。

「无计算」登记在 :mod:`subject_guard_registry`（``G8_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g8_formula_instance import resolve_g8_sheet_code
from app.services.formula_hub.g8_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G8_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG8FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G8A': 'g8-other-equity-instruments/core/G8TabProcedure.vue',
    'G8-1': 'g8-other-equity-instruments/core/G8TabAdjudication.vue',
    'G8-2': 'g8-other-equity-instruments/core/G8TabDetail.vue',
    'G8-3': 'g8-other-equity-instruments/core/G8TabAdjustment.vue',
    'G8-4': 'g8-other-equity-instruments/valuation/G8TabFairValueTest.vue',
    'G8-5': 'g8-other-equity-instruments/valuation/G8TabDesignationCheck.vue',
    'G8-6': 'g8-other-equity-instruments/voucher/G8TabVoucherCheck.vue',
    '附注上市': 'g8-other-equity-instruments/core/G8TabDisclosureBase.vue',
    '附注国企': 'g8-other-equity-instruments/core/G8TabDisclosureBase.vue',
}
HOST = 'GtG8OtherEquityInstruments.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G8 无计算的表 → 理由（已迁 subject_guard_registry.G8_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G8_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G8",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    no_computation_tool_symbols=frozenset({'parseNum'}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # G8-1 审定表（engine 定义、审定页 owner）
    'g8-1.adjusted-amount': [('未审数 + 账项调整', 'return parseNum(unadjusted) + parseNum(adjustment)', ('calcAdjustedAmount', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-1.subtotal': [('Σ 各公允价值行', 'return values.reduce((s, v) => s + parseNum(v), 0)', ('calcSubtotal', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-1.change-amount': [('期末审定 − 期初审定；÷ |期初审定|', 'return parseNum(currentAudited) - parseNum(priorAudited)', ('calcChangeAmount', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-1.load-trial-balance-from-api': [('期末审定合计 − 试算平衡表数(1503)', 'const variance = computed(() => totalRow.value.closingAdjusted - trialBalanceAmount.value)', None)],
    'g8-1.detail-cross-variance': [('期末审定合计 − G8-2 明细期末合计', 'return totalRow.value.closingAdjusted - detailTotalClosing.value', None)],
    'g8-1.fv-cross-variance': [('期末审定合计 − G8-4 审定公允价值合计', 'return totalRow.value.closingAdjusted - fvAuditedTotal.value', None)],
    # G8-2 明细表（useG8Detail 真实现）
    'g8-2.totals': [('Σ 各明细行期末成本、期末公允价值变动累计、期末余额、期末审定数等逐列合计', 'closingTotal: calcSubtotal(rows.value.map((r) => r.closingTotal)),', None)],
    'g8-2.adj-cross-variance': [('明细审定合计 − G8-1 期末审定合计', 'return totals.value.closingAdjusted - adjudicationClosingTotal.value', None)],
    # G8-3 调整分录（useG8Adjustment.balanceOk）
    'g8-3.balanced': [('|Σ借方 − Σ贷方| < 0.01', 'isDebitCreditBalanced(rows.value.map((r) => r.debitAmount), rows.value.map((r) => r.creditAmount)),', None)],
    # G8-4 公允价值测试（engine 定义）
    'g8-4.fair-value-amount': [('数量 × 单价（保留 2 位）', 'return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100', ('calcFairValueAmount', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-4.fair-value-diff': [('审定公允价值 − 未审公允价值', 'return Math.round((parseNum(audited) - parseNum(unadjusted)) * 100) / 100', ('calcFairValueDiff', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-4.fair-value-qty-impact': [('(审定数量 − 未审数量) × 未审单价', '(parseNum(auditedQty) - parseNum(unadjQty)) * parseNum(unadjPrice)', ('calcFairValueQtyImpact', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    'g8-4.fair-value-price-impact': [('审定数量 × (审定单价 − 未审单价)', 'parseNum(auditedQty) * (parseNum(auditedPrice) - parseNum(unadjPrice))', ('calcFairValuePriceImpact', 'audit-platform/frontend/src/components/workpaper/composables/useG8FormulaEngine.ts'))],
    # G8-5 指定适当性（useG8DesignationCheck）
    'g8-5.total-book-value': [('Σ 各行期末账面价值', 'rows.value.reduce((s, r) => s + (Number(r.closingBookValue) || 0), 0)', None)],
    'g8-5.detail-book-diff': [('本表账面合计 − G8-2 明细期末账面合计', 'const bookDiff = Math.round((totalBookValue.value - detailTotal) * 100) / 100', None)],
    # G8-6 抽凭核对（useG8VoucherCheck）
    'g8-6.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'isDebitCreditBalanced(rows.value.map((r) => r.debitAmount), rows.value.map((r) => r.creditAmount)),', None)],
    'g8-6.coverage': [('笔数覆盖 = 已抽笔数 ÷ 总体笔数；金额覆盖 = 样本发生额 ÷ 总体金额', 'calcG8CoverageRates(rows.value, samplingParams.value)', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '参考中证协'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g8FormulaSheets.ts"), "G8_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g8FormulaSheets.ts")
    start = text.index("{", text.index("G8_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g8SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G8_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g8_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g8_sheet_code(label) for key, label in labels.items()
             if resolve_g8_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G8 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g8.txt").read_text("utf-8").splitlines()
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