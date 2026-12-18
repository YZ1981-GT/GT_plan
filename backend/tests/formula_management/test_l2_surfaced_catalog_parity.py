# -*- coding: utf-8 -*-
"""L2 应付利息公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l2_formula_instance.resolve_l2_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L2 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l2_formula_instance import resolve_l2_sheet_code
from app.services.formula_hub.l2_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L2_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L2A': 'shared/CycleTabProcedure.vue',
    'L2-1': 'l2/core/L2TabAdjudication.vue',
    'L2-2': 'l2/core/L2TabDetail.vue',
    'L2-3': 'l2/core/L2TabAdjustment.vue',
    'L2-4': 'l2/inspection/L2TabInterestCheck.vue',
    '附注上市': 'l2/core/L2TabDisclosureListed.vue',
    '附注国企': 'l2/core/L2TabDisclosureSoe.vue',
}
HOST = 'GtL2InterestPayable.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L2 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L2_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L2_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L2'})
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
    return roster_keys(_read(COMPOSABLES / "l2FormulaSheets.ts"), "L2_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L2_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l2FormulaSheets.ts")
    start = text.index("{", text.index("L2_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l2SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L2_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l2_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L2 默认页签名全部带编码形态或附注关键词 ⇒ 无非回环特例。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l2_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l2_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L2 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l2.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L2 已钉 15/15），覆盖率回铁律 1.00。
_ADJ2 = "audit-platform/frontend/src/components/workpaper/composables/useL2Adjudication.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L2-1 审定表 ──
    "l2-1.begin-audited": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "const beginAudited = row.beginUnadjusted + row.beginAje + row.beginRje", None),
        ("未审数 +", "const endAudited = row.endUnadjusted + row.endAje + row.endRje", None),
    ],
    "l2-1.preferred-sub-keys": [
        ("工具1 + 工具2", "const PREFERRED_SUB_KEYS = ['tool1', 'tool2']", None),
    ],
    "l2-1.total-row": [
        ("不含工具1/工具2子行", "TOTAL_ROW_KEYS.includes(r.rowKey)", None),
    ],
    "l2-1.unadj-change": [
        ("期末−期初", "const unadjChange = row.endUnadjusted - row.beginUnadjusted", None),
        ("变动额÷期初基数", "return change / base", ("calcRate", _ADJ2)),
    ],
    "l2-1.recon-rows": [
        ("应付利息审定 + 应付股利审定 + 其他应付款审定", "const sumEnd = interestEnd + dividendEnd + otherEnd", None),
        ("差异 = 合计 − 报表数", "sumEnd - reportEnd", None),
    ],
    "l2-1.adjudication-vs-detail": [
        ("审定表期末合计 − 明细表期末审定合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None),
        ("明细表期末审定合计",
         "detailTotal += parseNum(row.audited != null ? row.audited : row.endBalance)", None),
    ],
    # ── L2-2 明细表 ──
    "l2-2.recalc-row-formulas": [
        ("期初 + 本期计提 − 本期支付",
         "calcLiabilityEndBalance(row.beginBalance, row.accrued, row.paid)", None),
    ],
    "l2-2.end-unadjusted": [
        ("期末应付 + 被审计单位重分类", "const endUnadjusted = endBalance + row.entityReclass", None),
    ],
    "l2-2.audited": [
        ("期末未审 + AJE + RJE", "const audited = endUnadjusted + row.aje + row.rje", None),
    ],
    "l2-2.adjusted-end": [
        ("审定期初 + 审定计提 − 审定支付",
         "calcLiabilityEndBalance(row.adjustedBegin, row.adjustedAccrued, row.adjustedPaid)", None),
    ],
    "l2-2.subtotal-by-source": [
        ("按 source 分组 Σ 期末应付",
         "result[row.source] = (result[row.source] || 0) + row.endBalance", None),
    ],
    # ── L2-3 调整分录 ──
    "l2-3.current-balance-check": [
        ("Σ 借方金额 = Σ 贷方金额", "return totalCredit - totalDebit", None),
    ],
    "l2-3.aje-net-amount": [
        ("科目 2231", ".filter(e => e.accountCode === L2_GROSS_FALLBACK_STANDARD)", None),
        ("贷方 − 借方", "return totalCredit - totalDebit", None),
    ],
    # ── L2-4 凭证检查 ──
    "l2-4.checked-debit-total": [
        ("Σ 凭证检查行 借方/贷方金额", "rows.value.reduce((s, r) => s + r.debitAmount, 0)", None),
    ],
    "l2-4.debit-check-ratio": [
        ("检查合计 ÷ 本期发生额", "return base === 0 ? 0 : checkedDebitTotal.value / base", None),
    ],
}

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L2", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
