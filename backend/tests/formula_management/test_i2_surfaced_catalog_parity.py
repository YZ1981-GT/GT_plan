"""I2 开发支出公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``i2_formula_instance.resolve_i2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 I2 值来源现扫 0 条（2026-12-16）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i2_formula_instance import resolve_i2_sheet_code
from app.services.formula_hub.i2_value_bindings import BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI2FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I2-1': 'i2/core/I2TabAdjudication.vue',
    'I2-2': 'i2/core/I2TabDetail.vue',
    'I2-3': 'i2/core/I2TabAdjustment.vue',
    'I2-4': 'i2/inspection/I2TabPolicyCheck.vue',
    'I2-5': 'i2/core/I2TabAnalysis.vue',
    'I2-6': 'i2/inspection/I2TabCapitalization.vue',
    'I2-7': 'i2/inspection/I2TabProjectDetail.vue',
    'I2-8': 'i2/inspection/I2TabMaterialCheck.vue',
    'I2-11': 'i2/inspection/I2TabOutsourceCheck.vue',
    'I2-12': 'i2/inspection/I2TabTargetedCheck.vue',
    'I2-13': 'i2/cutoff/I2TabCutoffForward.vue',
    'I2-14': 'i2/cutoff/I2TabCutoffBackward.vue',
    'I2-15': 'i2/impairment/I2TabImpairment.vue',
    'I2-16': 'i2/impairment/I2TabRecoverable.vue',
    '附注上市': 'i2/core/I2TabDisclosureListed.vue',
    '附注国企': 'i2/core/I2TabDisclosureSoe.vue',}
HOST = 'GtI2DevelopmentExpenditure.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I2 无计算的表 → 理由（registry 无 I2_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I2 / I2-9 人员认定与 I2-10 工时检查无元数据覆盖（程序表 I2A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I2', 'I2-10', 'I2-9'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i2FormulaSheets.ts"), "I2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I2_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i2FormulaSheets.ts")
    start = text.index("{", text.index("I2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I2_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（剔宿主内部键：底稿目录 / 程序表 / 无元数据覆盖的分发键）。"""
    expect = _host_dispatch_keys()
    assert _roster() == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - expect)}，宿主多 {sorted(expect - _roster())}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_i2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I2 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 I2 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
