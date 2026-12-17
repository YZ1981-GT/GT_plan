# -*- coding: utf-8 -*-
"""G8 其他权益工具投资公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g8.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G8 的数据表。

科目专有判据：
- 页签解析 ``g8_formula_instance.resolve_g8_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 G8 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G8_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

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
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    'g8-1.adjusted-amount': [('未审数 + 账项调整', 'return parseNum(unadjusted) + parseNum(adjustment)', None)],
    'g8-1.change-amount': [('期末审定 − 期初审定；÷ |期初审定|', 'return parseNum(currentAudited) - parseNum(priorAudited)', None)],
    'g8-1.detail-cross-variance': [('期末审定合计 − G8-2 明细期末合计', 'const detailCrossVariance = computed(() => {', None)],
    'g8-1.fv-cross-variance': [('期末审定合计 − G8-4 审定公允价值合计', 'const fvCrossVariance = computed(() => {', None)],
    'g8-1.load-trial-balance-from-api': [('期末审定合计 − 试算平衡表数(1503)', "const adjJson = opts.allResponses.value.get('G8-adjustment-rows')?.remark", None)],
    'g8-1.subtotal': [('Σ 各公允价值行', 'return values.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g8-2.ending-balance': [('期初审定 + 增加 − 减少 + 公允价值变动', 'return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100', None)],
    'g8-2.oci-cumulative-ending': [('期初累计 + 本期 OCI − 转入留存收益', 'return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100', None)],
    'g8-3.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g8-4.fair-value-amount': [('数量 × 单价（保留 2 位）', 'return Math.round(parseNum(qty) * parseNum(unitPrice) * 100) / 100', None)],
    'g8-4.fair-value-diff': [('审定公允价值 − 未审公允价值', 'return Math.round((parseNum(audited) - parseNum(unadjusted)) * 100) / 100', None)],
    'g8-4.fair-value-price-impact': [('审定数量 × (审定单价 − 未审单价)', 'return parseNum(currentAudited) - parseNum(priorAudited)', None)],
    'g8-4.fair-value-qty-impact': [('(审定数量 − 未审数量) × 未审单价', 'return parseNum(currentAudited) - parseNum(priorAudited)', None)],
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
    """值来源库没有 G8 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g8.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
