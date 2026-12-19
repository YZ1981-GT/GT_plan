"""I4 长期待摊费用公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i4.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`（波次 5 装配）；本文件只留科目数据表与科目专有判据。

科目专有判据：
- 页签解析 ``i4_formula_instance.resolve_i4_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 值绑定只登记键清单夹具 ``backend/tests/fixtures/value_source_keys/i4.txt`` 内的条目（宁缺勿造，写入方 ``checklist_i_sources`` 真库现扫）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i4_formula_instance import resolve_i4_sheet_code
from app.services.formula_hub.i4_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import I4_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI4FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I4-1': 'i4/core/I4TabAdjudication.vue',
    'I4-2': 'i4/core/I4TabDetail.vue',
    'I4-3': 'i4/core/I4TabAdjustment.vue',
    'I4-4': 'i4/core/I4TabPolicyCheck.vue',
    'I4-5': 'i4/core/I4TabTargetedCheck.vue',
    'I4-6': 'i4/amortization/I4TabAmortizationStraight.vue',
    'I4-7': 'i4/amortization/I4TabAmortizationUnits.vue',
    '附注上市': 'i4/core/I4TabDisclosureListed.vue',
    '附注国企': 'i4/core/I4TabDisclosureSoe.vue',
'I4A': 'shared/CycleTabProcedure.vue',
}
HOST = 'GtI4LongTermPrepaid.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I4 无计算的表 → 理由（已迁 subject_guard_registry.I4_NO_COMPUTATION；
#: 波次 5.3：程序表 I4A 宿主用 CycleTabProcedure 渲染，闭包无共享引擎引用；
#: I4-6/I4-7 摊销测算表的元数据条目已删（JSDoc 死标签），页面实现走 useI4AmortizationEngine 纯函数）
NO_COMPUTATION: dict[str, str] = I4_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useI4FormulaEngine.ts"
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/i4AdjudicationModel.ts"
_ADJC = "audit-platform/frontend/src/components/workpaper/composables/useI4Adjudication.ts"
_XS = "audit-platform/frontend/src/components/workpaper/composables/useI4CrossSheet.ts"
_ADJUST = "audit-platform/frontend/src/components/workpaper/composables/useI4Adjustment.ts"
_POL = "audit-platform/frontend/src/components/workpaper/composables/useI4PolicyCheck.ts"
_TGT = "audit-platform/frontend/src/components/workpaper/composables/i4TargetedCheckModel.ts"
_DIS = "audit-platform/frontend/src/components/workpaper/composables/i4DisclosureModel.ts"

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── I4-1 审定表 ──
    "i4-1.recalc-i4-adjudication-row": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "const audited = _round2(calcAuditedAmount(unadjusted, aje, rje))", None),
    ],
    "i4-1.asset-end-balance": [
        ("期初 + 本期增加 − 本期摊销 − 本期减少", "return begin + increase - amortization - decrease", None),
    ],
    "i4-1.triangle-reconciliation": [
        ("期末 − (期初 + 增加 − 摊销 − 减少) = 0",
         "return end - (begin + increase - amortization - decrease)", None),
    ],
    "i4-1.tb-difference": [
        ("审定合计 − 试算平衡表数(1801)", "subtotals.value.audited - tbUnadjusted.value", None),
    ],
    "i4-1.build-i4-adjudication-cross-check": [
        ("审定期末合计 − I4-2 明细期末余额合计",
         "const auditedVsDetailDiff = _round2(sub.audited - detailEnd)", None),
    ],
    # ── I4-2 明细表 ──
    "i4-2.detail-totals": [
        ("Σ 各行期末余额", "const auditedEnding = calcSubtotal(r.map((x) => x.auditedEnding))", None),
    ],
    "i4-2.detail-totals-2": [
        ("Σ 各行本期摊销", "const auditedAmortization = calcSubtotal(r.map((x) => x.auditedAmortization))", None),
    ],
    # ── I4-6/I4-7 摊销测算：条目已按宁缺勿造删除（JSDoc 死标签清理，见 i4.json diff），
    #    页面真实实现 = calcStraightLineAmortTest / calcUnitsAmortByStandard（useI4AmortizationEngine）。
    # ── I4-3 调整分录 ──
    "i4-3.is-balanced": [
        ("Σ 借方金额 = Σ 贷方金额", "Math.abs(balanceDiff.value) < BALANCE_TOLERANCE", None),
    ],
    # ── I4-4 政策检查（静态定义表，钉 CAS 定义映射行）──
    "i4-4.cas-items": [
        ("五维判断均「是」→政策适当；任一「否」→需关注", "CAS_CHECK_DEFS.map((d) => ({", None),
    ],
    # ── I4-5 针对性检查 ──
    "i4-5.summarize-i4-targeted": [
        ("检查合计(样本) ÷ 本期发生额(总体)",
         "coverageRate = Math.round((checkedDebitTotal / periodDebitTotal) * 10000) / 100", None),
    ],
    # ── 附注 ──
    "note.i4-disclosure-end": [
        ("期初 + 增加 − 摊销 − 其他减少",
         "_num(row.beginBalance) + _num(row.increase) - _num(row.amortization) - _num(row.otherDecrease)", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I4 不挂公式（程序表 I4A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I4'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i4FormulaSheets.ts"), "I4_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I4_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i4FormulaSheets.ts")
    start = text.index("{", text.index("I4_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i4SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I4_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_i4_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I4 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i4_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i4_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_bindings_only_use_fixture_keys():
    """值绑定只登记键清单夹具内的条目（宁缺勿造：键清单 = 写入方 ``checklist_i_sources`` 真库现扫）；
    BINDINGS 的 item 必须都在键清单里（波次 2.1 起绑定与写入方同批）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i4.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    key_items = {k.split(":")[0] for k in keys}
    rogue = [b for b in BINDINGS if b.item not in key_items]
    assert not rogue, f"绑定的条目不在键清单夹具里：{[(b.meta_id, b.item) for b in rogue]}"


#: 科目专有的 roster 用例改名，避免与 standard_suite 的同名用例冲突（suite 版断言等价）
test_local_roster_matches_host_dispatch_keys = test_roster_matches_host_dispatch_keys
del test_roster_matches_host_dispatch_keys


globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="I4", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None,
                                  # I4-6/I4-7 摊销测算页闭包仅引用 calcSubtotal 做表尾合计（Σ 各行列值），
                                  # 无派生公式条目——照 g-cycle G1-9/G1-14 parseNum 先例，
                                  # 纯聚合工具不作为「无计算」证伪命中。
                                  no_computation_tool_symbols=frozenset({'calcSubtotal'})),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
