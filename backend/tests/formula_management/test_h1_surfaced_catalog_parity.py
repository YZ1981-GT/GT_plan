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
from app.services.formula_hub.h1_value_bindings import BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH1FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；多宿主科目组件分布在各自宿主目录）
SHEET_TAB = {
    'H1A': 'shared/CycleTabProcedure.vue',
    'H1-1': 'h1/core/H1TabAdjudication.vue',
    'H1-2': 'h1/core/H1TabDetail.vue',
    'H1-3': 'h1/core/H1TabAdjustment.vue',
    'H1-4': 'h1/inspection/H1TabIdleCheck.vue',
    'H1-5': 'h1/inspection/H1TabPolicyCheck.vue',
    'H1-6': 'h1/core/H1TabAnalysis.vue',
    'H1-7': 'h1/inspection/H1TabAdditionCheck.vue',
    'H1-8': 'h1/inspection/H1TabDisposalCheck.vue',
    'H1-9': 'h1/stocktake/H1TabStocktakePlan.vue',
    'H1-10': 'h1/stocktake/H1TabStocktakeCheck.vue',
    'H1-11': 'h1/stocktake/H1TabStocktakeSummary.vue',
    'H1-12': 'h1/depreciation/H1TabDepreciationStraight.vue',
    'H1-13': 'h1/depreciation/H1TabDepreciationAlloc.vue',
    'H1-14': 'h1/impairment/H1TabImpairment.vue',
    'H1-15': 'h1/impairment/H1TabRecoverable.vue',
    'H1-16': 'h1/inspection/H1TabTitleBuilding.vue',
    'H1-17': 'h1/inspection/H1TabTitleVehicle.vue',
    'H1-18': 'h1/inspection/H1TabRelatedParty.vue',
    'H1-19': 'h1/inspection/H1TabOperatingLease.vue',
    'H1-20': 'h1/inspection/H1TabFinanceLease.vue',
    '附注上市': 'h1/core/H1TabDisclosureListed.vue',
    '附注国企': 'h1/core/H1TabDisclosureSoe.vue',
}
HOST = 'GtH1FixedAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H1 无计算的表 → 理由（registry 无 H1_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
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