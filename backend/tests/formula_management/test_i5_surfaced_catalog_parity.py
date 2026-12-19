"""I5 其他非流动资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`（波次 5 装配）；本文件只留科目数据表与科目专有判据。

科目专有判据：
- 页签解析 ``i5_formula_instance.resolve_i5_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 值绑定只登记键清单夹具 ``backend/tests/fixtures/value_source_keys/i5.txt`` 内的条目（宁缺勿造，写入方 ``checklist_i_sources`` 真库现扫）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i5_formula_instance import resolve_i5_sheet_code
from app.services.formula_hub.i5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import I5_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI5FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I5-1': 'i5/core/I5TabAdjudication.vue',
    'I5-2': 'i5/core/I5TabDetail.vue',
    'I5-3': 'i5/core/I5TabAdjustment.vue',
    'I5-4': 'i5/core/I5TabTargetedCheck.vue',
    '附注上市': 'i5/core/I5TabDisclosureListed.vue',
    '附注国企': 'i5/core/I5TabDisclosureSoe.vue',
'I5A': 'shared/CycleTabProcedure.vue',
}
HOST = 'GtI5OtherNoncurrentAssets.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I5 无计算的表 → 理由（已迁 subject_guard_registry.I5_NO_COMPUTATION；
#: 波次 5.3：程序表 I5A 宿主用 CycleTabProcedure 渲染，闭包无共享引擎引用）
NO_COMPUTATION: dict[str, str] = I5_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useI5FormulaEngine.ts"
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/i5AdjudicationModel.ts"
_ADJC = "audit-platform/frontend/src/components/workpaper/composables/useI5Adjudication.ts"
_XS = "audit-platform/frontend/src/components/workpaper/composables/useI5CrossSheet.ts"
_ADJUST = "audit-platform/frontend/src/components/workpaper/composables/useI5Adjustment.ts"
_TGT = "audit-platform/frontend/src/components/workpaper/composables/i5TargetedCheckModel.ts"

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── I5-1 审定表 ──
    "i5-1.recalc-i5-adjudication-row": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "const audited = _round2(calcAuditedAmount(unadjusted, aje, rje))", None),
    ],
    "i5-1.asset-end-balance": [
        ("期初 + 本期增加 − 本期减少", "return begin + increase - decrease", None),
    ],
    "i5-1.build-i5-three-layer-lead-from-detail": [
        ("净值 = 原值审定 − 减值审定",
         "endAudited: _round2(a.endAudited - b.endAudited),", ("_subtractLead", _ADJ)),
    ],
    "i5-1.triangle-reconciliation": [
        ("(期初 + 增加 − 减少) − 期末 = 0", "return (begin + increase - decrease) - end", None),
    ],
    "i5-1.tb-difference": [
        ("审定合计 − 试算平衡表数", "subtotals.value.audited - tbUnadjusted.value", None),
    ],
    "i5-1.build-i5-adjudication-cross-check": [
        ("审定期末合计 − I5-2 明细净值期末合计",
         "const auditedVsDetailDiff = _round2(sub.audited - detailEnd)", None),
    ],
    # ── I5-2 明细表 ──
    "i5-2.detail-totals": [
        ("Σ 各行(原值期末审定 − 减值期末审定)", "endBalances.push(hasNested ? gEnd - iEnd : _getNum(row.endBalance))", None),
    ],
    "i5-2.detail-totals-2": [
        ("Σ 各行原值−减值 各列", "endBalance = calcSubtotal(endBalances)", None),
    ],
    # ── I5-3 调整分录 ──
    "i5-3.is-balanced": [
        ("Σ 借方金额 = Σ 贷方金额", "Math.abs(balanceDiff.value) < BALANCE_TOLERANCE", None),
    ],
    # ── I5-4 针对性检查 ──
    "i5-4.summarize-i5-targeted": [
        ("检查合计(样本) ÷ 本期发生额(总体)",
         "coverageRate = Math.round((checkedDebitTotal / periodDebitTotal) * 10000) / 100", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I5 不挂公式（程序表 I5A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I5'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i5FormulaSheets.ts"), "I5_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I5_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i5FormulaSheets.ts")
    start = text.index("{", text.index("I5_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i5SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I5_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_i5_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I5 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i5_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i5_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_bindings_only_use_fixture_keys():
    """值绑定只登记键清单夹具内的条目（宁缺勿造：键清单 = 写入方 ``checklist_i_sources`` 真库现扫）；
    BINDINGS 的 item 必须都在键清单里（波次 2.1 起绑定与写入方同批）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i5.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    key_items = {k.split(":")[0] for k in keys}
    rogue = [b for b in BINDINGS if b.item not in key_items]
    assert not rogue, f"绑定的条目不在键清单夹具里：{[(b.meta_id, b.item) for b in rogue]}"


#: 科目专有的 roster 用例改名，避免与 standard_suite 的同名用例冲突（suite 版断言等价）
test_local_roster_matches_host_dispatch_keys = test_roster_matches_host_dispatch_keys
del test_roster_matches_host_dispatch_keys


globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="I5", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
