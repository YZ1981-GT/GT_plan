# -*- coding: utf-8 -*-
"""M3 库存股公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/m3.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`
（spec m-n-cycle-formula-second-tier-closure 波次 5.2 接 standard_suite）。

科目专有判据：
- 页签解析 ``m3_formula_instance.resolve_m3_sheet_code`` 移植自宿主 ``currentSheet`` 判定
  （宿主分发键是 ``index`` / ``procedure`` / ``disclosure-*`` 内部键，守卫侧经映射表比对）；
- 共享库 M3 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.m3_formula_instance import resolve_m3_sheet_code
from app.services.formula_hub.m3_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_suite import roster_keys

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset()
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'M3A': 'shared/CycleTabProcedure.vue',
    'M3-1': 'm3/core/M3TabAdjudication.vue',
    'M3-2': 'm3/core/M3TabDetail.vue',
    'M3-3': 'm3/core/M3TabAdjustment.vue',
    'M3-4': 'm3/calc/M3TabFxInvest.vue',
    'M3-5': 'm3/inspection/M3TabTreasuryCheck.vue',
    '附注上市': 'm3/core/M3TabDisclosureListed.vue',
}
HOST = 'GtM3TreasuryStock.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: M3 无计算的表 → 理由（registry 无 M3_NO_COMPUTATION，就地空表；3 用例态不校验它）
NO_COMPUTATION: dict[str, str] = {}
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
#: 宿主内部键中清单不挂公式的键（底稿目录 index）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'index'})
#: 清单侧有、宿主字面量没有且元数据未覆盖的键（m3.json 无附注国企条目，预存缺口如实剔除）。
_ROSTER_ONLY: frozenset[str] = frozenset({'附注国企'})
#: 宿主内部键无对应字面量分发（宿主未写 disclosure-soe 分支等）时由守卫侧补进。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset()
#: 默认页签名经宿主判定回环到的不是清单键自身（内部键分发键）。
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({'M3A', '附注上市', '附注国企'})

#: 页签清单键 → 宿主 currentSheet 字面量（M 系宿主用内部键分发：程序表 / 附注 / 底稿目录）。
_ROSTER_TO_HOST_KEY: dict[str, str] = {
    'index': 'index',
    'procedure': 'procedure',
    '附注上市': 'disclosure-listed',
    'M3A': 'procedure',
}
#: 宿主内部键 → 页签清单键（反向映射：suite 的 roster↔宿主比对在清单键空间进行）。
_HOST_TO_ROSTER_KEY: dict[str, str] = {v: k for k, v in _ROSTER_TO_HOST_KEY.items()}

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "m3FormulaSheets.ts"), "M3_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """宿主 currentSheet 字面量映射回页签清单键（内部键 procedure/disclosure-* 反映射，编码键原样）。"""
    keys = frozenset(_DISPATCH_RE.findall(_read(WP / HOST)))
    return frozenset(_HOST_TO_ROSTER_KEY.get(k, k) for k in keys if k not in _HOST_ONLY_KEYS) | _EXTRA_HOST_KEYS



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``M3_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "m3FormulaSheets.ts")
    start = text.index("{", text.index("M3_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "m3SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("M3_SHEET_LABEL_MAP"))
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


def _roster_in_scope() -> frozenset[str]:
    """suite 比对用的页签清单（剔 _ROSTER_ONLY：宿主 GtM3 无 ``disclosure-soe`` 分发分支，
    附注国企页走 OnlyOffice fallback 无 HTML 页面组件 ⇒ 与 SHEET_TAB / 宿主分发键同剔两侧）。"""
    return _roster() - _ROSTER_ONLY


#: 判据 1 豁免（cited_exempt）：M 系双实现形态（M1 同款，理由见 M1 守卫 CITED_EXEMPT 注释）。
CITED_EXEMPT: frozenset[str] = frozenset({
    # saveAndWriteback 是历史函数名（tb-writeback-explicit-publish-gate 改名 publishToTb，只在注释里）
    'm3-1.writeback-tb',
    # CrossSheet 引擎（useM3CrossSheet）现无页面接线（只有 useM3TreasuryCheck / __tests__ 引用）；
    # M3-1 页面内联重写同口径 crossSheetDiff（审定↔明细勾稽由后端 m_extra_checks 承接）
    'm3-1.adjudication-vs-detail',
    # M3-2 明细表模板驱动（GtMCycleDetailTable，公式列由在线编辑侧重算后同步，前端不重复计算），
    # useM3FormulaEngine 只被审定表/调整表 composable 引用，不在 M3-2 页面闭包
    'm3-2.contra-equity-end-balance',
    'm3-2.audited-amount',
    'm3-2.subtotal',
    # source 里的 onAdjustmentCreated 是 JSDoc 历史名（useM3Adjustment 现为保存时 emit 'adjustment:created'）；
    # symbol=useM3Adjustment 在 M3-3 页面闭包真引用，符号判据由 symbol 承担
    'm3-3.use-m3-adjustment-2',
    # CrossSheet 引擎现无页面接线（hasRemainingDiff / cancellationToM2M4 只在 useM3CrossSheet 内部）
    'm3-5.cancellation-to-m2-m4',
    'm3-5.use-m3-cross-sheet',
    # note.use-m3-adjudication @sheet 含「附注国企」，但宿主无 disclosure-soe 分支（附注国企页 OO fallback，
    # 无 HTML 页面组件）；附注页经 handlePullFromAdjudication 直读 responses 取审定合计，不引用审定 composable
    'note.use-m3-adjudication',
})


def test_default_labels_resolve_back_to_their_keys():
    """页签清单每个默认页签名经后端 ``resolve_m3_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    M3 默认页签名 M3-x 编码键直接回环；M3A / 附注上市 resolve 回宿主内部键（procedure / disclosure-listed）⇒ 归特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_m3_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_m3_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 M3 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/m3.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3：standard_suite 接线 ──────────
# PIN 十五科共用 pins_mn.py（候选逐条人工读前端钉片段，全钉，覆盖率铁律 1.00）。
from tests.formula_management.pins_mn import FORMULA_PIN_M3
from tests.formula_management.subject_guard_registry import M3_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, standard_suite

SUITE_CFG = sk.SubjectGuardConfig(
    subject="M3", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
    no_computation=M3_NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
    declaration_file=None, alias_imports=True,
)

globals().update(standard_suite(SuiteData(
    cfg=SUITE_CFG, formula_pin=FORMULA_PIN_M3, roster=_roster_in_scope(), bindings=SUBJECT_BINDINGS,
    pin_exempt={}, pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=REPO / "backend/tests/fixtures/value_source_keys/m3.txt",
    cited_exempt=CITED_EXEMPT,
)))
