# -*- coding: utf-8 -*-
"""K1 其他应收款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 6，新建）。

条目来自 ``backend/data/formula_meta/k1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite
（spec jk-cycle-formula-second-tier-closure 5.4：K1 以双向断言过渡，标准套件待 PIN 批次接入）。

科目专有判据：
- 页签解析 ``k1_formula_instance.resolve_k1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 K1 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
- 过渡期双向断言（5.4，jk spec）：键清单为空时「三集合 = 元数据全部 id 且互斥」的等式仍必须成立
  （单向的「键空 ⇒ 无绑定」拦不住失效登记 / 漏覆盖），刷新落库后由 standard_suite 的反向断言接管。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.k1_formula_instance import resolve_k1_sheet_code
from app.services.formula_hub.formula_value_bindings import subject_bindings
from app.services.formula_hub.k1_value_bindings import BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({COMPOSABLES / "useK1FormulaEngine.ts",})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'K1-1': 'k1/core/K1TabAdjudication.vue',
    'K1-2': 'k1/core/K1TabDetail.vue',
    'K1-3': 'k1/impairment/K1TabBadDebtDetail.vue',
    'K1-4': 'k1/core/K1TabAdjustment.vue',
    'K1-5': 'k1/inspection/K1TabLargeAmount.vue',
    'K1-6': 'k1/inspection/K1TabPolicyCheck.vue',
    'K1-7': 'k1/impairment/K1TabStageCheck.vue',
    'K1-8': 'k1/impairment/K1TabBadDebtCalc.vue',
    'K1-9': 'k1/inspection/K1TabWriteoffCheck.vue',
    'K1-10': 'k1/inspection/K1TabOverdueCheck.vue',
    'K1-11': 'k1/inspection/K1TabRelatedParty.vue',
    'K1-12': 'k1/inspection/K1TabReceivableCheck.vue',
    '附注上市': 'k1/core/K1TabDisclosureListed.vue',
    '附注国企': 'k1/core/K1TabDisclosureSoe.vue',}
HOST = 'GtK1OtherReceivables.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: K1 无计算的表 → 理由（3 用例态不校验它，就地空表）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'K1', 'K1A'})
#: 无宿主字面量、需守卫侧补进分发键集合的特例键。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（两侧同剔，不放宽断言）。
_ROSTER_ONLY: frozenset[str] = frozenset()
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset()

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "k1FormulaSheets.ts"), "K1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或标签表引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "k1FormulaSheets.ts")
    start = text.index("{", text.index("K1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "k1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("K1_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_k1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    K1 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_k1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_k1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 K1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/k1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()


def test_binding_triple_covers_every_meta_id_and_is_disjoint():
    """过渡期双向断言（spec jk-cycle 5.4）：键清单为空时「值绑定 ∪ 勾稽绑定 ∪ REALTIME = 元数据全部 id
    且两两互斥」的等式仍必须成立。

    单向的「键空 ⇒ 无绑定」拦不住两类静默漂移：元数据删条目后 REALTIME 留下失效登记、
    新条目漏登记三集合。写入方落库 + 夹具现扫非空后，standard_suite 的
    ``binding_coverage_problems`` 反向断言接管覆盖方向，本条等式继续保留（成本为零）。
    """
    meta = sk.load_meta("K1")
    ids = {e["id"] for e in meta}
    bindings = subject_bindings("K1")
    value_ids = {b.meta_id for b in bindings.bindings}
    check_ids = set(bindings.check_bindings)
    realtime_ids = set(bindings.realtime)
    assert (value_ids | check_ids | realtime_ids) == ids, (
        f"K1 三集合与元数据 id 不相等：漏覆盖 {sorted(ids - (value_ids | check_ids | realtime_ids))}，"
        f"失效登记 {sorted((value_ids | check_ids | realtime_ids) - ids)}")
    assert not (value_ids & check_ids), f"同 id 同时有值绑定与勾稽绑定：{sorted(value_ids & check_ids)}"
    assert not (realtime_ids & value_ids) and not (realtime_ids & check_ids), \
        f"REALTIME 与绑定重叠（过期登记）：{sorted((realtime_ids & value_ids) | (realtime_ids & check_ids))}"
