# -*- coding: utf-8 -*-
"""N2 应交税费公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/n2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`
（spec m-n-cycle-formula-second-tier-closure 波次 5.2 接 standard_suite）。

科目专有判据：
- 页签解析 ``n2_formula_instance.resolve_n2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 N2 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.n2_formula_instance import resolve_n2_sheet_code
from app.services.formula_hub.n2_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
#: 宿主 dispatch 现扫（2026-12-19，spec mn 5.2）：N2-8 城建税/附加 → N2TabOtherTaxCalc、
#: N2-9 房产税等 → N2TabPropertyTax、N2-10 土地增值税 → N2TabLvt、N2A 程序表 → OnlyOffice 兜底。
SHEET_TAB = {
    'N2A': 'GtOnlyOfficeSheet.vue',
    'N2-1': 'n2/core/N2TabAdjudication.vue',
    'N2-2': 'n2/core/N2TabDetail.vue',
    'N2-8': 'n2/calc/N2TabOtherTaxCalc.vue',
    'N2-9': 'n2/calc/N2TabPropertyTax.vue',
    'N2-10': 'n2/calc/N2TabLvt.vue',
}
HOST = 'GtN2TaxesPayable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: N2 无计算的表 → 理由（registry 无 N2_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
#: N2 底稿目录键是 'N2'（'N2 || 底稿目录' 分支），N2A 有字面量分支（GtOnlyOfficeSheet 兜底）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'N2', 'N2-11', 'N2-3', 'N2-4', 'N2-5', 'N2-6', 'N2-7', '底稿目录'})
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
    return roster_keys(_read(COMPOSABLES / "n2FormulaSheets.ts"), "N2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主 currentSheet 字面量（N 系宿主用编码键分发，N2A 有字面量分支 ⇒ 直接比对；
    剔内部键：底稿目录 N2 / 无元数据覆盖的分发键）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``N2_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "n2FormulaSheets.ts")
    start = text.index("{", text.index("N2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "n2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("N2_SHEET_LABEL_MAP"))
    label_map = {(m.group(1) or m.group(2)): m.group(3)
                 for m in _ROSTER_PAIR_RE.finditer(lt[ls + 1:lt.index("\n}", ls)])}
    pairs = {}
    for m in re.finditer(r"^\s*(?:\'([^\']+)\'|([^\s:\x27\x22]+))\s*:\s*(?:\'([^\']+)\'|[^\n]+)", body, re.M):
        key = m.group(1) or m.group(2)
        val = m.group(3) if m.group(3) is not None else label_map.get(key, "")
        pairs[key] = val
    return pairs


#: 判据 1 豁免（cited_exempt）：N2 双实现形态（M1 同款，理由见 M1 守卫 CITED_EXEMPT 注释）。
CITED_EXEMPT: frozenset[str] = frozenset({
    # CrossSheet 引擎（useN2CrossSheet）只被 N2TabIndex / useN2VatSource* 引用，不在 N2-1 审定表页闭包；
    # rowValidations（行级校验）现由页面 composable useN2Adjudication14 内联重算（同口径）
    'n2-1.diff',
    'n2-1.adjudication-vs-detail',
    'n2-1.adjudication-vs-calc-tables',
    # source 里的 triggerWriteback 是 JSDoc 历史名（tb-writeback-explicit-publish-gate 改显式发布门，
    # 现名 writebackTB 在 N2-1 页面闭包 useN2Adjudication14 内真实引用，符号判据由 symbol 承担）
    'n2-1.writeback-tb',
    # CrossSheet 引擎现无 N2-1 页面接线（accrualToN4 只在 useN2CrossSheet 内部）
    'n2-1.accrual-to-n4',
    # vatToSurtax 在 useN2CrossSheet 内部（N2-8 页面经 useN2OtherTaxCalc 只用 calcSurtax）
    'n2-8.vat-to-surtax',
})


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_n2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    N2 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_n2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_n2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 N2 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/n2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3：standard_suite 接线 ──────────
# PIN 十五科共用 pins_mn.py（候选逐条人工读前端钉片段，全钉，覆盖率铁律 1.00）。
from tests.formula_management.pins_mn import FORMULA_PIN_N2
from tests.formula_management.subject_guard_registry import N2_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, standard_suite

SUITE_CFG = sk.SubjectGuardConfig(
    subject="N2", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
    no_computation=N2_NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
    declaration_file=None, alias_imports=True,
)

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN_N2, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt={}, pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=REPO / "backend/tests/fixtures/value_source_keys/n2.txt",
    cited_exempt=CITED_EXEMPT,
)))
