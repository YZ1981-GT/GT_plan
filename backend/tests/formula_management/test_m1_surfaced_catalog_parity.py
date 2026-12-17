# -*- coding: utf-8 -*-
"""M1 应付股利公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/m1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``m1_formula_instance.resolve_m1_sheet_code`` 移植自宿主 ``currentSheet`` 判定
  （宿主分发键是 ``index`` / ``procedure`` / ``disclosure-*`` 内部键，守卫侧经映射表比对）；
- 共享库 M1 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.m1_formula_instance import resolve_m1_sheet_code
from app.services.formula_hub.m1_value_bindings import BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset()
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'M1A': 'shared/CycleTabProcedure.vue',
    'M1-1': 'm1/core/M1TabAdjudication.vue',
    'M1-2': 'm1/core/M1TabDetail.vue',
    'M1-3': 'm1/core/M1TabAdjustment.vue',
    'M1-4': 'm1/calc/M1TabFxRate.vue',
    'M1-5': 'm1/calc/M1TabDividendCalc.vue',
    'M1-6': 'm1/inspection/M1TabDividendCheck.vue',
    '附注上市': 'm1/core/M1TabDisclosureListed.vue',
    '附注国企': 'm1/core/M1TabDisclosureSoe.vue',
}
HOST = 'GtM1DividendsPayable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: M1 无计算的表 → 理由（registry 无 M1_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
#: 宿主内部键中清单不挂公式的键（底稿目录 index；程序表宿主有 procedure 字面量、清单 MxA 已映射过去）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'index'})
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（本科目无此类键）。
_ROSTER_ONLY: frozenset[str] = frozenset()
#: 宿主内部键无对应字面量分发（宿主未写 disclosure-soe 分支等）时由守卫侧补进。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
#: 默认页签名经宿主判定回环到的不是清单键自身（内部键分发键）。
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'M1A', '附注上市', '附注国企'})

#: 页签清单键 → 宿主 currentSheet 字面量（M 系宿主用内部键分发：程序表 / 附注 / 底稿目录）。
_ROSTER_TO_HOST_KEY: dict[str, str] = {
    'index': 'index',
    'procedure': 'procedure',
    '附注上市': 'disclosure-listed',
    '附注国企': 'disclosure-soe',
    'M1A': 'procedure',
}

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "m1FormulaSheets.ts"), "M1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主 currentSheet 字面量映射回页签清单键（剔宿主内部键，补无字面量的特例键）。"""
    mapped = {_ROSTER_TO_HOST_KEY[k] for k in _roster() if k in _ROSTER_TO_HOST_KEY}
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) | mapped) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``M1_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "m1FormulaSheets.ts")
    start = text.index("{", text.index("M1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "m1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("M1_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


def _roster_mapped() -> frozenset[str]:
    """页签清单键映射到宿主键空间（无映射的键 = 编码键；两侧同剔 _ROSTER_ONLY，不放宽断言）。"""
    return frozenset(_ROSTER_TO_HOST_KEY.get(k, k) for k in _roster() - _ROSTER_ONLY)


def test_roster_matches_host_dispatch_keys():
    """页签清单与宿主分发键一致（清单键经内部键映射后与宿主字面量在宿主键空间比对；两侧同剔，不放宽断言）。"""
    expect = _host_dispatch_keys()
    actual = _roster_mapped()
    assert actual == expect, (
        f"页签清单与宿主分发键不一致：清单多 {sorted(actual - expect)}，宿主多 {sorted(expect - actual)}")


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_m1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    M1 默认页签名 M1-x 编码键直接回环；M1A / 附注两键 resolve 回宿主内部键（procedure / disclosure-*）⇒ 归特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_m1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_m1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 M1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/m1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()
