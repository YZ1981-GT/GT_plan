# -*- coding: utf-8 -*-
"""L6 其他应付款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l6.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l6_formula_instance.resolve_l6_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L6 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l6_formula_instance import resolve_l6_sheet_code
from app.services.formula_hub.l6_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L6_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L6A': 'shared/CycleTabProcedure.vue',
    'L6-1': 'l6/core/L6TabAdjudication.vue',
    'L6-2': 'l6/core/L6TabDetail.vue',
    'L6-3': 'l6/core/L6TabAdjustment.vue',
    'L6-4': 'l6/inspection/L6TabSpecialCheck.vue',
}
HOST = 'GtL6SpecialPayables.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L6 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L6_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L6_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L6', '附注上市', '附注国企'})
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
    return roster_keys(_read(COMPOSABLES / "l6FormulaSheets.ts"), "L6_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L6_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l6FormulaSheets.ts")
    start = text.index("{", text.index("L6_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l6SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L6_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l6_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L6 默认页签名全部带编码形态 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l6_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l6_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L6 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l6.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——八科候选逐条人工读前端钉片段（L6 先行），覆盖率回铁律 1.00。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L6-1 审定表 ──
    "l6-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "l6-1.subtotal": [("Σ 各专项项目", "total += safe(a)", None)],
    "l6-1.variance": [("期末审定 − 期初审定", "return safe(current) - safe(prior)", None)],
    "l6-1.variance-rate": [
        ("期初=0∧变动=0→0", "if (p === 0 && variance === 0) return 0", None),
        ("期初=0∧变动>0→1", "if (p === 0 && variance > 0) return 1", None),
        ("变动额÷期初", "return variance / p", None),
    ],
    "l6-1.validate-adjudication-vs-detail": [
        ("审定表合计期末审定 −", "safe(adjTotal) - safe(detailTotal)", None),
    ],
    # ── L6-2 明细表 ──
    "l6-2.detail-end-balance": [
        ("期初 + 本期拨入 − 本期结转 − 本期返还",
         "safe(begin) + safe(creditIn) - safe(carryForward) - safe(refund)", None),
    ],
    # ── L6-3 调整分录（页面显示走 currentBalance → _calcBalance，两处一并钉住）──
    "l6-3.current-balance": [
        ("Σ 借方调整金额 = Σ 贷方调整金额", "ajeBalance.value : rjeBalance.value", None),
        ("Σ 借方调整金额 = Σ 贷方调整金额",
         "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))",
         ("_calcBalance", "audit-platform/frontend/src/components/workpaper/composables/useL6Adjustment.ts")),
    ],
    # ── L6-4 检查表 ──
    "l6-4.check-ratio": [
        ("已检查金额 ÷ 本期发生额", "if (t === 0) return 0", None),
        ("已检查金额 ÷ 本期发生额", "return c / t", None),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L6", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
