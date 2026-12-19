"""I6 研发费用公式元数据 parity 守卫（spec formula-center-subject-rollout 批 5，新建）。

条目来自 ``backend/data/formula_meta/i6.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`（波次 5 装配）；本文件只留科目数据表与科目专有判据。

科目专有判据：
- 页签解析 ``i6_formula_instance.resolve_i6_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 值绑定只登记键清单夹具 ``backend/tests/fixtures/value_source_keys/i6.txt`` 内的条目（宁缺勿造，写入方 ``checklist_i_sources`` 真库现扫）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.i6_formula_instance import resolve_i6_sheet_code
from app.services.formula_hub.i6_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import I6_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({
    COMPOSABLES / "useI6FormulaEngine.ts"
})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'I6-1': 'i6/core/I6TabAdjudication.vue',
    'I6-2': 'i6/core/I6TabDetail.vue',
    'I6-3': 'i6/core/I6TabAdjustment.vue',
    'I6-4': 'i6/core/I6TabTargetedCheck.vue',
    'I6-5': 'i6/cutoff/I6TabCutoffForward.vue',
    'I6-6': 'i6/cutoff/I6TabCutoffBackward.vue',
    '附注上市': 'i6/core/I6TabDisclosureListed.vue',
    '附注国企': 'i6/core/I6TabDisclosureSoe.vue',
'I6A': 'shared/CycleTabProcedure.vue',
}
HOST = 'GtI6ResearchDevelopmentExpense.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: I6 无计算的表 → 理由（已迁 subject_guard_registry.I6_NO_COMPUTATION；
#: 波次 5.3：程序表 I6A 宿主用 CycleTabProcedure 渲染，闭包无共享引擎引用；
#: I6-6 不登记：其页面闭包经 useCycleCutoff → useI2FormulaEngine 真实调用跨期/金额计算函数
#: （calcDateDiffDays / isCrossPeriod / calcCrossPeriodAmount），证伪判据成立，不是「无计算」表）
NO_COMPUTATION: dict[str, str] = I6_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {
    # I6-6 与 I6-5 共用截止样本聚合条目（i6-5.cutoff-samples 的实现同时读 I6-5/I6-6 两表样本键）
    "I6-6": "I6-5",
}

_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useI6FormulaEngine.ts"
_ADJC = "audit-platform/frontend/src/components/workpaper/composables/useI6Adjudication.ts"
_XS = "audit-platform/frontend/src/components/workpaper/composables/useI6CrossSheet.ts"
_TGT = "audit-platform/frontend/src/components/workpaper/composables/i6TargetedCheckModel.ts"
_DIS = "audit-platform/frontend/src/components/workpaper/composables/i6DisclosureModel.ts"

FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── I6-1 审定表 ──
    # 上期/本期两行调用在 computedRows（useI6Adjudication.ts）块内，元数据 symbol 是引擎函数 ⇒ 跨文件定位
    "i6-1.audited-amount": [
        ("上期未审(B) + 上期AJE(C) + 上期RJE(D)",
         "const 上期审定 = calcAuditedAmount(row.上期未审, row.上期AJE, row.上期RJE)",
         ("computedRows", _ADJC)),
    ],
    "i6-1.audited-amount-2": [
        ("本期未审(F) + 本期AJE(G) + 本期RJE(H)",
         "const 本期审定 = calcAuditedAmount(row.本期未审, row.本期AJE, row.本期RJE)",
         ("computedRows", _ADJC)),
    ],
    "i6-1.computed-rows": [
        ("本期审定(I) − 上期审定(E)", "const 变动额 = 本期审定 - 上期审定", None),
    ],
    "i6-1.i6-change-rate": [
        ("IF(E=0∧J=0→0; E=0∧J>0→1; 否则→J/E)", "if (e === 0 && j === 0) return 0", None),
    ],
    "i6-1.subtotal": [
        ("各列 Σ 明细行", "return arr.reduce((sum, v) => sum + parseNum(v), 0)", None),
    ],
    "i6-1.validate-vri601": [
        ("费用化(I6本期审定) + 资本化(I2) = 研发总额（容差 0.01）",
         "const actual = parseNum(expenseI6) + parseNum(capitalizedI2)", None),
    ],
    "i6-1.tb-difference": [
        ("本期审定合计 − 试算平衡表数", "return totalRow.value.本期审定 - tbUnadjusted.value", None),
    ],
    "i6-1.detail-cross-validation": [
        ("本期审定合计 − I6-2 月度合计之和", "if (Math.abs(detailTotal - adjTotal) > 0.01) {", None),
    ],
    # ── I6-2 月度明细 ──
    "i6-2.monthly-total": [
        ("Σ(1月 ~ 12月)", "return monthlyAmounts.reduce((sum, v) => sum + parseNum(v), 0)", None),
    ],
    "i6-2.detail-monthly-totals": [
        ("各月列 Σ 所有行", "monthlyTotals[0] += _getNum(row.month1)", None),
    ],
    "i6-2.i6-expense-amount": [
        ("Σ(12月合计)", "return calcMonthlyTotal(detailMonthlyTotals.value)", None),
    ],
    # ── I6-3 调整分录 ──
    "i6-3.debit-credit-balance": [
        ("Σ 借方合计 = Σ 贷方合计（容差 0.01）",
         "const isBalanced = computed(() => Math.abs(balanceDiff.value) < BALANCE_TOLERANCE)", None),
    ],
    # ── I6-4 针对性检查 ──
    "i6-4.summarize-i6-targeted": [
        ("检查合计(样本) ÷ 本期审定合计(总体)",
         "coverageRate = Math.round((checkedDebitTotal / periodDebitTotal) * 10000) / 100", None),
    ],
    # ── 附注 ──
    "note.build-i6-disclosure-reconcile-view": [
        ("I6 费用化 + I2 资本化 = 研发总额",
         "const discTotal = summarizeI6Disclosure(discRows.filter((r) => r.item !== '合计')).currentAmount", None),
    ],
}
PIN_EXEMPT: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式的分发键（主入口 I6 不挂公式（程序表 I6A 在清单里，两侧同在））。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'I6'})
_EXTRA_HOST_KEYS: frozenset[str] = frozenset()
_SUB_HOST_KEYS: frozenset[str] = frozenset({})
_NON_ROUNDTRIP_KEYS: frozenset[str] = frozenset({})

_DISPATCH_RE = re.compile(r"currentSheet === '([^']+)'")


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "i6FormulaSheets.ts"), "I6_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键）。"""
    return frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS

_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``I6_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "i6FormulaSheets.ts")
    start = text.index("{", text.index("I6_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "i6SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("I6_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_i6_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    I6 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_i6_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_i6_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_bindings_only_use_fixture_keys():
    """值绑定只登记键清单夹具内的条目（宁缺勿造：键清单 = 写入方 ``checklist_i_sources`` 真库现扫）；
    BINDINGS 的 item 必须都在键清单里（波次 2.1 起绑定与写入方同批）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/i6.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    key_items = {k.split(":")[0] for k in keys}
    rogue = [b for b in BINDINGS if b.item not in key_items]
    assert not rogue, f"绑定的条目不在键清单夹具里：{[(b.meta_id, b.item) for b in rogue]}"


#: 科目专有的 roster 用例改名，避免与 standard_suite 的同名用例冲突（suite 版断言等价）
test_local_roster_matches_host_dispatch_keys = test_roster_matches_host_dispatch_keys
del test_roster_matches_host_dispatch_keys


globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="I6", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
