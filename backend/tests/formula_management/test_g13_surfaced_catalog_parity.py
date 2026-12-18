# -*- coding: utf-8 -*-
"""G13 公允价值变动损益公式元数据 parity 守卫（spec formula-center-subject-rollout 批 3，新建）。

条目来自 ``backend/data/formula_meta/g13.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 G13 的数据表。

科目专有判据：
- 页签解析 ``g13_formula_instance.resolve_g13_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 「G13-跨源」是特例表（跨底稿勾稽，无宿主 currentSheet 字面量，判定不返回该键）；
- 共享库 G13 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。

「无计算」登记在 :mod:`subject_guard_registry`（``G13_NO_COMPUTATION``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.formula_hub.g13_formula_instance import resolve_g13_sheet_code
from app.services.formula_hub.g13_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import G13_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useG13FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'G13A': 'g13-fair-value-changes/G13TabProcedure.vue',
    'G13-1': 'g13-fair-value-changes/G13TabAdjudication.vue',
    'G13-2': 'g13-fair-value-changes/G13TabDetail.vue',
    'G13-3': 'g13-fair-value-changes/G13TabAdjustment.vue',
    'G13-跨源': 'g13-fair-value-changes/G13TabDetail.vue',
    '附注上市': 'g13-fair-value-changes/G13TabDisclosureListed.vue',
    '附注国企': 'g13-fair-value-changes/G13TabDisclosureSOE.vue',
}
HOST = 'GtG13FairValueChanges.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: G13 无计算的表 → 理由（已迁 subject_guard_registry.G13_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = G13_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同或同组件不同条目），不共用
SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="G13",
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
    'g13-1.adjusted-amount': [('未审数 + 账项调整', 'return unadjusted + adjustment', None)],
    'g13-1.change-amount': [('本期审定 − 上期审定；÷ |上期审定|', 'return currentAudited - priorAudited', None)],
    'g13-1.g13-account-code': [('本期审定合计 − 试算平衡表数(6101 发生额)', 'export const G13_BELONG_TO_ADJ: Record<string, string> = {', None)],
    'g13-2.fair-value-from-parts': [('成本 + 累计公允价值变动', 'return parseNum(cost) + parseNum(cumulativeFvChange)', None)],
    'g13-2.fv-change': [('期末公允价值 − 期初公允价值', 'return closing - opening', None)],
    'g13-2.is-bs-fv-reconciled': [('成本 + 累计公允价值变动 = 公允价值（容差 0.01）', 'return Math.abs(calcFairValueFromParts(cost, cumulativeFvChange) - parseNum(fairValue)) <= tolerance', None)],
    'g13-2.variance': [('|公允价值变动 − 审定数| ≤ 容差', 'return Math.abs(fvChange - adjustedAmount) <= tolerance', None)],
    'g13-3.is-debit-credit-balanced': [('|Σ借方 − Σ贷方| < 0.01', 'const d = debits.reduce((s, v) => s + parseNum(v), 0)', None)],
    'g13-x.use-g13-external-cross': [('G13-2 各源公允价值变动 ↔ G1/G8/G9/G10 发布的 g-cycle:source-fv', 'const externalBySource = ref<Partial<Record<G13FvSource, number>>>({})', None)],
}
PIN_EXEMPT: dict[str, str] = {}

_EXTRA_HOST_KEYS: frozenset[str] = frozenset({'G13-跨源'})  # 特例表：跨底稿 FV 变动勾稽（宿主无字面量，组件挂 G13-2 明细表）
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'底稿目录'})
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'G13-跨源'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "g13FormulaSheets.ts"), "G13_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）∪ 子宿主编码键。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "g13FormulaSheets.ts")
    start = text.index("{", text.index("G13_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "g13SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("G13_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_g13_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为，不回自己键）：
    - G13-跨源：特例表：默认名「跨底稿勾稽G13-跨源」无 G13-数字 编码形态，宿主判定返回空串
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_g13_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_g13_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """写入方上线（checklist_g_details + linkage_gcyc）后：键清单空 ⇒ skip（夹具待真库现扫刷新）；

    非空 ⇒ 每条值绑定能在夹具里找到记录（照 test_rollout_value_bindings 同判据；
    G13 审定结论键见 checklist_g_details._CONCLUSIONS）。
    """
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/g13.txt").read_text("utf-8").splitlines()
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
