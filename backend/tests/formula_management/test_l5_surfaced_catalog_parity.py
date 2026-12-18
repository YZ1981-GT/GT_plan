# -*- coding: utf-8 -*-
"""L5 长期应付款公式元数据 parity 守卫（spec formula-center-subject-rollout 批 7，新建）。

条目来自 ``backend/data/formula_meta/l5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`；本文件是 3 用例态（页签清单 / 回环 / 无绑定），不接 standard_suite。

科目专有判据：
- 页签解析 ``l5_formula_instance.resolve_l5_sheet_code`` 移植自宿主 ``currentSheet`` 判定；
- 共享库 L5 值来源现扫 0 条（2026-12-17）⇒ 键清单为空时不得登记值绑定（宁缺勿造）。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.l5_formula_instance import resolve_l5_sheet_code
from app.services.formula_hub.l5_value_bindings import BINDINGS, SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import L5_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = frozenset({})
#: 页签 → 页面组件（宿主按 currentSheet 分发；组件分布在各自宿主子目录）
SHEET_TAB = {
    'L5A': 'shared/CycleTabProcedure.vue',
    'L5-1': 'l5/core/L5TabAdjudication.vue',
    'L5-2': 'l5/core/L5TabDetail.vue',
    'L5-3': 'l5/core/L5TabUnrecognizedDetail.vue',
    'L5-5': 'l5/amortization/L5TabAmortization.vue',
}
HOST = 'GtL5LongTermPayables.vue'
CROSS_TABLE_CONTAINERS = frozenset({HOST})
#: L5 无计算的表 → 理由（波次 5.1 已迁 subject_guard_registry.L5_NO_COMPUTATION）
NO_COMPUTATION: dict[str, str] = L5_NO_COMPUTATION
#: 附注条目各挂各表（上市 / 国企组件不同），不共用
SHARED_SHEETS: dict[str, str] = {}

#: 宿主 currentSheet 字面量中不挂公式 / 无元数据覆盖的分发键（两侧同剔，不放宽断言）。
_HOST_ONLY_KEYS: frozenset[str] = frozenset({'L5', 'L5-4', 'L5-6', 'L5-7', '附注上市', '附注国企'})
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
    return roster_keys(_read(COMPOSABLES / "l5FormulaSheets.ts"), "L5_FORMULA_SHEET_MAP")



def _host_dispatch_keys() -> frozenset[str]:
    """主宿主 currentSheet 字面量（剔内部键，补无字面量的特例键；清单侧无元数据覆盖的键同剔）。"""
    return (frozenset(_DISPATCH_RE.findall(_read(WP / HOST))) - _HOST_ONLY_KEYS | _EXTRA_HOST_KEYS) - _ROSTER_ONLY



_ROSTER_PAIR_RE = re.compile(r"^\s*(?:'([^']+)'|([^\s:\x27\x22]+))\s*:\s*'([^']+)'", re.M)


def _roster_labels() -> dict[str, str]:
    """页签清单键 → 默认页签名（值可为字面量或 ``L5_SHEET_LABEL_MAP['K']`` 引用，引用时去标签表取值）。"""
    text = _read(COMPOSABLES / "l5FormulaSheets.ts")
    start = text.index("{", text.index("L5_FORMULA_SHEET_MAP"))
    body = text[start + 1:text.index("\n}", start)]
    labels_file = COMPOSABLES / "l5SheetLabels.ts"
    if not labels_file.is_file():
        return {(m.group(1) or m.group(2)): m.group(3) for m in _ROSTER_PAIR_RE.finditer(body)}
    lt = _read(labels_file)
    ls = lt.index("{", lt.index("L5_SHEET_LABEL_MAP"))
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
    """页签清单每个默认页签名经后端 ``resolve_l5_sheet_code`` 回到自己的键（与宿主 currentSheet 同判定）。

    L5 默认页签名全部带编码形态 ⇒ 无非回环特例；附注键宿主有分发但元数据未覆盖（走 _HOST_ONLY_KEYS）。
    """
    labels = _roster_labels()
    assert set(labels) == _roster()
    wrong = {key: resolve_l5_sheet_code(label) for key, label in labels.items()
             if key not in _NON_ROUNDTRIP_KEYS and resolve_l5_sheet_code(label) != key}
    assert not wrong, f"默认页签名没回到自己的键：{wrong}"


def test_no_value_source_records_means_no_bindings():
    """值来源库没有 L5 记录（键清单为空）时不得登记值绑定；有了记录再按写入方口径登记（宁缺勿造）。"""
    keys = [ln for ln in (REPO / "backend/tests/fixtures/value_source_keys/l5.txt").read_text("utf-8").splitlines()
            if ln.strip()]
    if not keys:
        assert BINDINGS == ()

# ── 波次 5.2：standard_suite 接线（照 I 版模板；科目数据表沿用上方本地表）──────────────
# PIN：l-cycle 波次 5.2 续——候选逐条人工读前端钉片段（L5 已钉），覆盖率回铁律 1.00。
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/useL5Adjudication.ts"
_XS = "audit-platform/frontend/src/components/workpaper/composables/useL5CrossSheet.ts"
_ENG = "audit-platform/frontend/src/components/workpaper/composables/useL5FormulaEngine.ts"
_AMO = "audit-platform/frontend/src/components/workpaper/composables/useL5AmortizationEngine.ts"
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── L5-1 审定表 ──
    "l5-1.derive-row": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
         "const beginAudited = row.beginUnadjusted + row.beginAje + row.beginRje", None),
        ("未审数 +", "const endAudited = row.endUnadjusted + row.endAje + row.endRje", None),
    ],
    "l5-1.computed-net-rows": [
        ("原值 − 未确认融资费用", "for (const f of SUM_FIELDS) base[f] = (gross as any)[f] - (unrec as any)[f]",
         ("netRow", _ADJ)),
    ],
    "l5-1.use-l5-adjudication": [
        ("审定数 − 减：一年内到期", "endDisclosed: endAudited - base.endCurrent", ("netRow", _ADJ)),
    ],
    "l5-1.gross-total": [
        ("Σ 三类(融资租赁/分期付款/其他)", "sumRows(adjudicationData.grossRows, '原值合计')", None),
    ],
    "l5-1.recon-total": [
        ("长期应付款(=净值最终审定) + 专项应付款(手填) = 合计",
         "const reconTotal = computed(() => netFinalAudited.value + specialPayableAudited.value)", None),
    ],
    # ── L5-2 / L5-3 明细（引擎两方向） ──
    "l5-2.liability-end-balance": [
        ("期初 + 贷方发生(新增应付) − 借方发生(偿还)", "return beginning + credit - debit", None),
    ],
    "l5-3.contra-liability-end-balance": [
        ("期初 + 借方发生(新增未确认) − 贷方发生(摊销冲减)", "return beginning + debit - credit", None),
    ],
    # ── L5-5 摊销表 ──
    "l5-5.amortization": [
        ("期初摊余成本 × 实际利率(EIR)", "return amortizedCost * eir", None),
    ],
    "l5-5.end-cost": [
        ("期初 − 付款 + 摊销", "return begin - repayment + amortization", None),
    ],
    "l5-5.validate-schedule": [
        ("|末期期末摊余成本| < 1", "const isValid = Math.abs(tailDiff) < 1", None),
    ],
}
# l5-1.adjudication-vs-detail / l5-3.unrecognized-vs-amortization 是 cited_exempt 的跨表勾稽，
# 但仍是 PIN 候选（formula 含运算符）⇒ 各钉一处实现（useL5CrossSheet computed）：
FORMULA_PIN["l5-1.adjudication-vs-detail"] = [
    ("审定表合计审定数 − 明细表期末余额合计", "detailTotal += parseNum(row.endBalance)",
     ("adjudicationVsDetail", _XS)),
    ("审定表合计审定数 −", "const adjTotal = parseNum(adjResp?.remark)",
     ("adjudicationVsDetail", _XS)),
]
FORMULA_PIN["l5-3.unrecognized-vs-amortization"] = [
    ("L5-3 未确认余额合计 − L5-5 未摊销余额合计", "unrecTotal += parseNum(row.unrecognizedBalance)",
     ("unrecognizedVsAmortization", _XS)),
    ("L5-5 未摊销余额合计", "const amortTotal = parseNum(amortResp?.remark)",
     ("unrecognizedVsAmortization", _XS)),
]

globals().update(standard_suite(SuiteData(
    cfg=sk.SubjectGuardConfig(subject="L5", workpaper_dir=WP, sheet_tab=SHEET_TAB, host=HOST,
                                  shared_modules=frozenset(SHARED),
                                  cross_table_containers=frozenset(CROSS_TABLE_CONTAINERS),
                                  no_computation=NO_COMPUTATION, shared_sheets=SHARED_SHEETS,
                                  declaration_file=None, alias_imports=True),
    formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt={},
    pin_min=1.0,
    cited_exempt=frozenset({
        # 页面闭包无符号的三条跨表勾稽（判据 1 豁免，如实登记非缺陷）：
        # 实现于 useL5CrossSheet，计算结果写 checklist_responses（L5-L5-1-adjudication-total /
        # L5-L5-3-rows / L5-L5-5-unamortized-total），由推送规则与 L8-4 利息汇聚跨表消费——
        # 无单页签挂点，判据 1 的「每张登记表页面闭包须引用符号」不适用（l-cycle 波次 5.2 现核）。
        "l5-1.adjudication-vs-detail",
        "l5-3.unrecognized-vs-amortization",
        "l5-5.publish-amortization-calculated",
    }),
    host_sheet_keys=_host_dispatch_keys(), read=_read,
)))
