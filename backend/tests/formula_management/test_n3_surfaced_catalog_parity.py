# -*- coding: utf-8 -*-
"""N3 递延所得税负债公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/n3.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`
（spec m-n-cycle-formula-second-tier-closure 波次 5.2 接 standard_suite）。

科目专有判据：
- 页签解析 ``n3_formula_instance.resolve_n3_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 N3 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.n3_formula_instance import resolve_n3_sheet_code
from app.services.formula_hub.n3_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
#: 宿主 dispatch 现扫（2026-12-19，spec mn 5.2）：N3A 程序表 → OnlyOffice 兜底。
SHEET_TAB = {
    'N3A': 'GtOnlyOfficeSheet.vue',
    'N3-1': 'n3/core/N3TabAdjudication.vue',
    'N3-2': 'n3/core/N3TabDetail.vue',
}
HOST = 'GtN3DeferredTaxLiabilities.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: N3 无计算的表 → 理由（registry N3_NO_COMPUTATION；N3A 程序表 OnlyOffice 兜底，无 HTML 计算页）
NO_COMPUTATION: dict[str, str] = {
    'N3A': '审计程序表：只记录程序执行状态与结论，无数值计算',
}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'N3', 'N3-3', '底稿目录'})
#: 无宿主字面量、需守卫侧补进分发键集合的特例键。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（两侧同剔，不放宽断言）。
_ROSTER_ONLY: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset()

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "n3FormulaSheets.ts"), "N3_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY


_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``N3_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "n3FormulaSheets.ts")
    start = text.index("{", text.index("N3_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "n3SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("N3_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


#: 判据 1 豁免（cited_exempt）：N3 双实现形态（M1 同款，理由见 M1 守卫 CITED_EXEMPT 注释）。
CITED_EXEMPT: frozenset[str] = frozenset({
    # source 里的 triggerWriteback 是 JSDoc 历史名（tb-writeback-explicit-publish-gate 改显式发布门，
    # 现名 writebackTB 在 N3-1 页面闭包 composable 内真实引用，符号判据由 symbol 承担）
    'n3-1.writeback-tb',
})


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_n3_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    N3 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_n3_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_n3_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 N3 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/n3.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3：standard_suite 接线 ──────────
# PIN 十五科共用 pins_mn.py（候选逐条人工读前端钉片段，全钉，覆盖率铁律 1.00）。
from tests.formula_management.pins_mn import FORMULA_PIN_N3
from tests.formula_management.subject_guard_suite import SuiteData, standard_suite

SUITE_CFG = sk.SubjectGuardConfig(
    subject="N3", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
    no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
    declaration_file=None, alias_imports=True,
    cited_exempt=CITED_EXEMPT,
)

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN_N3, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt={}, pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=REPO / "backend/tests/fixtures/value_source_keys/n3.txt",
)))

# 本地用例与 suite 同名（suite 亦生成 roster↔宿主比对），保持本地校验改名单挂。
def test_local_roster_matches_host_dispatch_keys():
    assert _roster() == _host_dispatch_keys(), (
        f"页签清单与宿主分发键不一致：清单多 {sorted(_roster() - _host_dispatch_keys())}，"
        f"宿主多 {sorted(_host_dispatch_keys() - _roster())}")
