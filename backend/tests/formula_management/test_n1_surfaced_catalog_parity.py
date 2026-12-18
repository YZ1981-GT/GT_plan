# -*- coding: utf-8 -*-
"""N1 递延所得税资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/n1.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`
（spec m-n-cycle-formula-second-tier-closure 波次 5.2 接 standard_suite）。

科目专有判据：
- 页签解析 ``n1_formula_instance.resolve_n1_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 N1 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.n1_formula_instance import resolve_n1_sheet_code
from app.services.formula_hub.n1_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'N1A': 'shared/CycleTabProcedure.vue',
    'N1-1': 'n1/core/N1TabAdjudication.vue',
    'N1-2': 'n1/core/N1TabDetail.vue',
    'N1-4': 'n1/calc/N1TabCalcTable.vue',
    'N1-5': 'n1/calc/N1TabLossCheck.vue',
}
HOST = 'GtN1DeferredTaxAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: N1 无计算的表 → 理由（registry 无 N1_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
#: disclosure-* 是附注分发键（N1 元数据无附注条目），N1-3 无元数据条目，index/skip 内部键。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'N1-3', 'skip', 'index', 'disclosure-listed', 'disclosure-soe'})
#: 无宿主字面量、需守卫侧补进分发键集合的特例键。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
#: 页签清单键 → 宿主 currentSheet 字面量（N1A 程序表宿主走 procedure 分支）。
_ROSTER_TO_HOST_KEY: dict[str, str] = {
    'N1A': 'procedure',
}
#: 宿主内部键 → 页签清单键（反向映射：suite 的 roster↔宿主比对在清单键空间进行）。
_HOST_TO_ROSTER_KEY: dict[str, str] = {v: k for k, v in _ROSTER_TO_HOST_KEY.items()}
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（两侧同剔，不放宽断言）。
#: N1A 程序表宿主无字面量分支（normalize 委托后落 procedure 分支），元数据也无 N1A 条目 ⇒ 两侧同剔。
_ROSTER_ONLY: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
#: 默认页签名经宿主判定回环到的不是清单键自身（N1A 程序表 → 宿主键 procedure）。
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'N1A'})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "n1FormulaSheets.ts"), "N1_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主 currentSheet 字面量映射回页签清单键（内部键 procedure 反映射为 N1A，编码键原样；
    剔内部键 index/N1-3/skip/disclosure-*）。"""
    keys = frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))
    mapped = frozenset(_HOST_TO_ROSTER_KEY.get(k, k) for k in keys if k not in _HOST_ONLY_KEYS)
    return (mapped | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``N1_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "n1FormulaSheets.ts")
    start = text.index("{", text.index("N1_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "n1SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("N1_SHEET_LABEL_MAP"))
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


#: 判据 1 豁免（cited_exempt）：N1-5 亏损弥补检查页是「页面 composable（useN1LossCheck）内联重算」双实现形态
#: —— useN1LossCompensationEngine 纯函数引擎（calcUnrecoveredLoss / calcRecognizableAsset /
#: calcRemainingYears / isCompensationExpired）只被 useN1DisclosureSource / __tests__ 引用，
#: N1-5 页面闭包（useN1LossCheck 链）以行字段（isExpired / remainingYears / recognizableAsset）同口径重算，
#: 符号字面量不在页面闭包 ⇒ 判据 1 系统性假红（mn spec 5.2 逐条现核，M 系双实现同款）。
CITED_EXEMPT: frozenset[str] = frozenset({
    # source 里的 totalRecovered 是 JSDoc 历史名（现实现为 totals.recognized 汇总，符号已不存在）
    'n1-5.use-n1-loss-check',
    # source 里的 isInsufficient 是 JSDoc 历史名（现实现为 warnings.sufficiencyConflict / basisMissing）
    'n1-5.use-n1-loss-check-2',
    # 引擎纯函数（useN1LossCompensationEngine）不在 N1-5 页面闭包（同上）
    'n1-5.unrecovered-loss',
    'n1-5.recognizable-asset',
    'n1-5.remaining-years',
    'n1-5.is-compensation-expired',
})


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_n1_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    N1 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_n1_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_n1_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 N1 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/n1.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3：standard_suite 接线 ──────────
# PIN 十五科共用 pins_mn.py（候选逐条人工读前端钉片段，全钉，覆盖率铁律 1.00）。
from tests.formula_management.pins_mn import FORMULA_PIN_N1
from tests.formula_management.subject_guard_registry import N1_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, standard_suite

SUITE_CFG = sk.SubjectGuardConfig(
    subject="N1", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
    no_computation=N1_NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
    declaration_file=None, alias_imports=True,
)

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN_N1, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt={}, pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=REPO / "backend/tests/fixtures/value_source_keys/n1.txt",
    cited_exempt=CITED_EXEMPT,
)))
