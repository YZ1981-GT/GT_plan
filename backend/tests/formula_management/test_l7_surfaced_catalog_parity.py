# -*- coding: utf-8 -*-
"""L7 其他非流动负债公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l7.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l7_formula_instance.resolve_l7_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L7 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l7_formula_instance import resolve_l7_sheet_code
from app.services.formula_hub.l7_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L7_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L7A': 'shared/CycleTabProcedure.vue',
    'L7-1': 'l7/core/L7TabAdjudication.vue',
    'L7-2': 'l7/core/L7TabDetail.vue',
    'L7-3': 'l7/core/L7TabAdjustment.vue',
}
HOST = 'GtL7OtherNoncurrentLiabilities.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L7 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L7_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L7_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L7', 'L7-4', '附注上市', '附注国企'})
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
    return roster_keys(_read(COMPOSABLES / "l7FormulaSheets.ts"), "L7_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L7_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l7FormulaSheets.ts")
    start = text.index("{", text.index("L7_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l7SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L7_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l7_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L7 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l7_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l7_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L7 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l7.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L6/L7 已钉），覆盖率回铁律 1.00。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L7-1 审定表 ──
    "l7-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "l7-1.subtotal": [("Σ 各项目行", "total += safe(a)", None)],
    "l7-1.variance": [("本期审定 − 上期审定", "return safe(current) - safe(previous)", None)],
    "l7-1.variance-rate": [
        ("上期=0∧本期=0→0", "if (p === 0 && c === 0) return 0", None),
        ("上期=0∧本期>0→1", "if (p === 0 && c > 0) return 1", None),
        ("本期÷上期", "return c / p", None),
    ],
    "l7-1.validate-adjudication-vs-detail": [
        ("审定表合计期末审定 −", "safe(adjTotal) - safe(detailTotal)", None),
    ],
    # ── L7-2 明细表 ──
    "l7-2.detail-end-balance": [
        ("期初 + 本期增加 − 本期减少", "safe(begin) + safe(increase) - safe(decrease)", None),
    ],
    # ── L7-3 调整分录（页面显示走 currentBalance → _calcBalance，两处一并钉住）──
    "l7-3.current-balance": [
        ("Σ 借方调整金额 = Σ 贷方调整金额", "ajeBalance.value : rjeBalance.value", None),
        ("Σ 借方调整金额 = Σ 贷方调整金额",
         "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))",
         ("_calcBalance", "audit-platform/frontend/src/components/workpaper/composables/useL7Adjustment.ts")),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L7", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
