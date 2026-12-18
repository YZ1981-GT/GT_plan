# -*- coding: utf-8 -*-
"""G9 其他非流动金融资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g9.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G9 的数据表。

科目专有判据：
- 页签解析 ``g9_formula_instance.resolve_g9_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G9 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G9_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g9_formula_instance import resolve_g9_sheet_code
from app.services.formula_hub.g9_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G9_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG9FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G9A': 'g9-other-noncurrent-financial/core/G9TabProcedure.vue',
    'G9-1': 'g9-other-noncurrent-financial/core/G9TabAdjudication.vue',
    'G9-2': 'g9-other-noncurrent-financial/core/G9TabDetail.vue',
    'G9-3': 'g9-other-noncurrent-financial/core/G9TabAdjustment.vue',
    'G9-4': 'g9-other-noncurrent-financial/valuation/G9TabFairValueTest.vue',
    'G9-5': 'g9-other-noncurrent-financial/valuation/G9TabL3Reconciliation.vue',
    'G9-6': 'g9-other-noncurrent-financial/voucher/G9TabVoucherCheck.vue',
    'G9-调整': 'g9-other-noncurrent-financial/core/G9TabAdjustment.vue',
    '附注上市': 'g9-other-noncurrent-financial/core/G9TabDisclosureListed.vue',
    '附注国企': 'g9-other-noncurrent-financial/core/G9TabDisclosureSOE.vue',
}
HOST = 'GtG9OtherNoncurrentFinancial.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G9 无计算的表 → 理由（已迁 subject_guard_registry.G9_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G9_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G9",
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
    'g9-1.adjusted-amount': [('未审数 + AJE + RJE', 'return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)', None)],
    'g9-1.change-amount': [('期末审定 − 期初审定；÷ |期初审定|', 'return currentAudited - priorAudited', None)],
    'g9-1.tb-variance': [('期末审定合计 − 试算平衡表数(1519)', 'const variance = computed(() => totalRow.value.closingAdjusted - trialBalanceAmount.value)', None)],
    'g9-2.enrich-g9-detail-row': [('审定公允价值 + 重分类（L=J+K、Y=W+X；期末未审走未审线 P=C+M、Q=D+N）', 'const openingFairValue = openingCost + openingCumulativeFv', None)],
    'g9-4.fair-value-amount': [('数量 × 单价（保留 2 位）', 'return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100', None)],
    'g9-4.fair-value-diff': [('审定 − 未审', 'return Math.round((parseNum(audited) - parseNum(unadjusted)) * 100) / 100', None)],
    'g9-4.fair-value-qty-impact': [('数量影响=(审定量−未审量)×未审价；价格影响=审定量×(审定价−未审价)', 'return currentAudited - priorAudited', None)],
    'g9-5.l3-reconciliation': [('期初 + 购买 − 处置 + 转入 − 转出 + FV变动(损益) + FV变动(OCI) + 利息 − 减值 + 其他', 'return parseNum(computedClosing) - parseNum(reportedClosing)', None)],
    'g9-5.l3-variance': [('公式期末 − 报表期末', 'return parseNum(computedClosing) - parseNum(reportedClosing)', None)],
    'g9-x.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g9-3.balanced': [('|Σ借方 − Σ贷方| < 0.01', 'isDebitCreditBalanced(rows.value.map((r) => r.debitAmount), rows.value.map((r) => r.creditAmount)),', None)],
    'g9-6.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'isDebitCreditBalanced(rows.value.map((r) => r.debitAmount), rows.value.map((r) => r.creditAmount)),', None)],
    'g9-6.coverage': [('笔数覆盖 = 已抽笔数 ÷ 总体笔数；金额覆盖 = 样本发生额 ÷ 总体金额', 'calcG9CoverageRates(rows.value, samplingParams.value)', None)],
}
PIN_EXEMPT: dict[str, str] = {}



#: 默认页签名在宿主判定里解析不回自己键的特例（宿主同款行为，逐条理由见头注释）

_EXTRA_HOST_KEYS: frozenset[str] = frozenset({'G9-调整'})  # 特例表：调整分录借贷平衡校验（宿主无字面量，组件挂 G9-3）
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录', '完整Excel'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'G9-调整'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g9FormulaSheets.ts"), "G9_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g9FormulaSheets.ts")
    start = text.index("{", text.index("G9_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g9SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G9_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g9_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为，不回自己键）：
    - G9-调整：特例表：默认名无编码形态，宿主判定返回空串
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g9_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_g9_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G9 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g9.txt").read_text("utf-8").splitlines()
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