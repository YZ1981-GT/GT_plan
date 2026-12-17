# -*- coding: utf-8 -*-
"""G10 交易性金融负债公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g10.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G10 的数据表。

科目专有判据：
- 页签解析 ``g10_formula_instance.resolve_g10_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G10 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G10_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.g10_formula_instance import resolve_g10_sheet_code
from app.services.formula_hub.g10_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G10_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG10FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G10A': 'g10-trading-financial-liabilities/core/G10TabProcedure.vue',
    'G10-1': 'g10-trading-financial-liabilities/core/G10TabAdjudication.vue',
    'G10-2': 'g10-trading-financial-liabilities/core/G10TabDetail.vue',
    'G10-3': 'g10-trading-financial-liabilities/core/G10TabAdjustment.vue',
    'G10-4': 'g10-trading-financial-liabilities/classification/G10TabClassificationCheck.vue',
    'G10-5': 'g10-trading-financial-liabilities/classification/G10TabFairValueTest.vue',
    'G10-6': 'g10-trading-financial-liabilities/classification/G10TabL3Reconciliation.vue',
    'G10-7': 'g10-trading-financial-liabilities/voucher/G10TabVoucherCheck.vue',
    'G10-8': 'g10-trading-financial-liabilities/voucher/G10TabDerivativeCheck.vue',
    '附注上市': 'g10-trading-financial-liabilities/core/G10TabDisclosureListed.vue',
    '附注国企': 'g10-trading-financial-liabilities/core/G10TabDisclosureSOE.vue',
}
HOST = 'GtG10TradingFinancialLiabilities.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G10 无计算的表 → 理由（已迁 subject_guard_registry.G10_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G10_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G10",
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
    'g10-1.adjusted-amount': [('未审数 + AJE + RJE', 'return unadjusted + aje + rje', None)],
    'g10-1.book-from-parts': [('(一)初始金额 + (二)累计公允价值变动', 'return parseNum(initial) + parseNum(fvAccum)', None)],
    'g10-1.change-amount': [('期末审定 − 期初审定；÷ |期初审定|', 'return currentAudited - priorAudited', None)],
    'g10-1.credit-balance': [('期初未审 + 本期贷方 − 本期借方', 'return opening + credit - debit', None)],
    'g10-1.detail-cross-variance': [('(三)账面审定合计 − G10-2 明细期末合计', 'const detailCrossVariance = computed(() => {', None)],
    'g10-1.has-variance-highlight': [('(三)账面余额审定合计 − 试算平衡表数(2101)', 'const hasVarianceHighlight = computed(() =>', None)],
    'g10-1.subtotal-for-group': [('Σ 各分组行；合计取 (三)账面余额分组', 'const rows = dataRows.value.filter((r) => r.group === group)', None)],
    'g10-1.three-part-mismatches': [('各负债 初始 + 累计FV变动 = 账面（期初/期末）', 'const threePartMismatches = computed(() => {', None)],
    'g10-2.g10-detail-closing-balance': [('期初审定 + 本期初始确认 + 公允价值变动 + 利息 − 本期减少', 'return calcCreditBalance(', None)],
    'g10-3.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g10-6.fv-cross-variance': [('L3 企业期末合计 − G10-5 Level3 审定公允价值合计', 'const fvCrossVariance = computed(() => totals.value.reportedClosing - fvL3AuditedTotal.value)', None)],
    'g10-6.l3-reconciliation': [('期初 + 本期新增 − 本期终止 + 转入 − 转出 + FV变动 + 利息 + 其他', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g10-6.variance': [('企业期末(reportedClosing) − 公式期末', 'return rows.map((r, i) => {', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g10FormulaSheets.ts"), "G10_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g10FormulaSheets.ts")
    start = text.index("{", text.index("G10_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g10SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G10_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g10_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    全部键都必须回自己键。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g10_sheet_code(label) for key, label in labels.items()
             if resolve_g10_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 G10 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g10.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
