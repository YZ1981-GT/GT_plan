"""H8 使用权资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 4，新建）。

条目来自 ``backend/data/formula_meta/h8.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``h8_formula_instance.resolve_h8_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 H8 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.h8_formula_instance import resolve_h8_sheet_code
from app.services.formula_hub.h8_value_bindings import BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useH8FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'H8-1': 'h8/core/H8TabAdjudication.vue',
    'H8-2': 'h8/core/H8TabDetail.vue',
    'H8-3': 'h8/core/H8TabAdjustment.vue',
    'H8-4': 'h8/lease-judgment/H8TabLeaseIdentification.vue',
    'H8-5': 'h8/lease-judgment/H8TabLeaseTerm.vue',
    'H8-6': 'h8/measurement/H8TabMeasurementAnnual.vue',
    'H8-7': 'h8/lease-judgment/H8TabLeaseModification.vue',
    'H8-8': 'h8/depreciation/H8TabDepreciationNoImpair.vue',
    'H8-9': 'h8/depreciation/H8TabDepreciationAlloc.vue',
    'H8-10': 'h8/impairment/H8TabImpairment.vue',
    'H8-11': 'h8/impairment/H8TabRecoverable.vue',
    'H8-12': 'h8/inspection/H8TabDisposalCheck.vue',
    'H8-13': 'h8/inspection/H8TabSimplifiedCheck.vue',
    'H8↔H9联动': 'h8/core/H8TabDetail.vue',
    '附注上市': 'h8/core/H8TabDisclosureListed.vue',
    '附注国企': 'h8/core/H8TabDisclosureSoe.vue',
}
HOST = 'GtH8RightOfUseAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: H8 无计算的表 → 理由（registry 无 H8_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 H8 / 程序表 H8A；H8-14 关联交易不进公式中心清单）。
#: 清单多出的宿主自带联动核对页签（宿主模板没有对应 ``currentSheet`` 字面量——联动状态是顶部状态栏而非分发页签，
#: 旧目录同键，解析器与宿主一致返回空串 ⇒ 同时列 _NON_ROUNDTRIP_KEYS）。
_EXTRA_ROSTER_KEYS: frozenset[str] = frozenset({'H8↔H9联动'})
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'H8', 'H8-14', 'H8A'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'H8↔H9联动'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "h8FormulaSheets.ts"), "H8_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS | _EXTRA_ROSTER_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``X_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "h8FormulaSheets.ts")
    start = text.index("{", text.index("H8_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "h8SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("H8_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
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
    """页签清单每个默认页签名经后端 ``resolve_h8_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    特例（宿主判定同款行为）：「H8↔H9联动」是宿主自带联动核对页签（无物理 sheet，页签名即键本身，解析器与宿主一致返回空串）。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_h8_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_h8_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 H8 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/h8.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
