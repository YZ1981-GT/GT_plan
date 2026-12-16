# -*- coding: utf-8 -*-
"""D5 应收款项融资公式元数据 parity 守卫（spec formula-center-subject-rollout，改写自 2026-12-13 的静态目录版）。

条目来自 ``backend/data/formula_meta/d5.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 D5 的数据表与科目专有判据。

后端实现条目：``d5-3.approved-adjustment-bringin``（统一刷新时把已审批 1124 调整按往来单位带入 D5-2 明细，前端无挂点，
标签在声明文件 ``d5FormulaDeclarations.ts``）登记进 ``BACKEND_OWNED`` / ``DECLARATION_REGISTRY``。

科目专有判据（保留自静态目录版）：D5-4 贴现利息除以 365（非 360）；底稿目录 ``D5_INDEX_ROWS`` 每张表都在页签清单里。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.routers.wp_surfaced_d import D5_SHARED_SHEETS
from app.services.formula_hub.d5_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import D5_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, host_known_sheets, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD5FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "shared/classAdjudicationModel.ts",
}
#: 页签 → 页面组件（GtD5ReceivablesFinancing 按 currentSheet 分发；D5-2 明细表的页面是 D5TabVoucherCheck）
SHEET_TAB = {
    "D5A": "d5/D5TabProcedure.vue",
    "D5-1": "d5/D5TabAdjudication.vue",
    "D5-2": "d5/D5TabVoucherCheck.vue",
    "D5-3": "d5/D5TabAdjustment.vue",
    "D5-4": "d5/D5TabFairValue.vue",
    "附注上市": "d5/D5TabDisclosure.vue",
    "附注国企": "d5/D5TabDisclosure.vue",
}
HOST = "GtD5ReceivablesFinancing.vue"
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD5CrossSheet.ts"})
#: 后端实现条目：id → ("模块:属性", 理由)。骨架校验 importlib 可解析与 owner 前缀
BACKEND_OWNED: dict[str, tuple[str, str]] = {
    "d5-3.approved-adjustment-bringin": (
        "app.services.formula_hub.d5_linkage_parts:plan_bringin",
        "统一刷新时按往来单位把已审批 1124 调整带入 D5-2 明细行，前端无挂点；带入结果由明细行记录追溯",
    ),
}
#: 声明文件（D5-3 后端实现条目的 JSDoc 标签在这里；生成器从这里扫描）
DECLARATION_FILE = PREFIX + "composables/d5FormulaDeclarations.ts"
#: 声明登记表：id → 理由
DECLARATION_REGISTRY: dict[str, str] = {
    "d5-3.approved-adjustment-bringin": "已审批 1124 调整按往来单位带入 D5-2 期末账项/重分类调整",
}

CFG = sk.SubjectGuardConfig(
    subject="D5",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=D5_NO_COMPUTATION,
    shared_sheets=D5_SHARED_SHEETS,
    declaration_file=DECLARATION_FILE,
)

_ENGINE = PREFIX + "composables/useD5FormulaEngine.ts"
_MODEL = PREFIX + "composables/d5AdjudicationModel.ts"
_ADJ = PREFIX + "composables/useD5Adjudication.ts"
_DETAIL = PREFIX + "composables/useD5Detail.ts"
_ADJUSTMENT = PREFIX + "composables/useD5Adjustment.ts"
_FV = PREFIX + "composables/useD5FairValue.ts"
_DISCLOSURE = PREFIX + "composables/useD5Disclosure.ts"
_CLASS = PREFIX + "composables/shared/classAdjudicationModel.ts"
_TCR = PREFIX + "composables/templateChangeRate.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D5-1 审定表 ──
    "d5-1.audited": [("未审 + 账项调整(AJE) + 重分类调整(RJE)", "audited: unadjusted + aje + rje", ("amounts", _CLASS))],
    # 取数条目，不是 PIN 候选；钉住 D5 核心派生（期末未审 = D5-4 各行（票面 − 公允价值）合计，只计测算了的项目）
    "d5-1.oci-change": [("（票面金额 − 公允价值）", "parseNum(r.faceValue) - parseNum(r.fairValue)",
                         ("readD5AdjudicationModel", _MODEL))],
    "d5-1.fair-value-total": [
        ("小计 − 减:OCI 公允价值变动", "fairValueTotal: minusTotals(subtotal, totalOf([oci]))", None),
        ("小计 −", "amounts(a[p].unadjusted - b[p].unadjusted, a[p].aje - b[p].aje, a[p].rje - b[p].rje)",
         ("minusTotals", _CLASS)),
    ],
    "d5-1.change-amount": [
        ("期末审定 − 期初审定", "return current - prior", None),
        ("期末审定 − 期初审定", "changeAmount: calcChangeAmount(t.prior.audited, t.current.audited)", ("fromTotals", _ADJ)),
    ],
    "d5-1.change-rate": [
        ("÷ 期初审定", "changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited)", None),
        ("(期末审定 − 期初审定) ÷ 期初审定", "return (current - prior) / prior", ("calcTemplateChangeRate", _TCR)),
    ],
    "d5-1.trial-balance-diff": [("公允价值合计审定数 − 试算平衡表数(1124)",
                                 "model.value.fairValueTotal.current.audited - trialBalanceAmount.value", None)],
    # ── D5-2 明细表（J 以期初未审 C 起算：引擎形参名是 priorAudited，调用方传期初未审 ⇒ 同时钉调用方）──
    "d5-2.audited-amount": [
        ("期初未审 + 期初 AJE + 期初 RJE", "return unadjusted + aje + rje", None),
        ("期初未审 + 期初 AJE + 期初 RJE", "calcAuditedAmount(row.priorUnadjusted, row.priorAje, row.priorRje)",
         ("recalcRow", _DETAIL)),
    ],
    "d5-2.end-balance": [
        ("本期增加(H) − 本期减少(I)", "return priorAudited + increase - decrease", None),
        ("期初未审(C)", "calcEndBalance(row.priorUnadjusted, row.periodIncrease, row.periodDecrease)",
         ("recalcRow", _DETAIL)),
    ],
    "d5-2.end-unadjusted": [
        ("期末余额(J) + 被审计单位重分类(K)", "return endBalance + entityReclass", None),
        ("期末余额(J) + 被审计单位重分类(K)", "calcEndUnadjusted(J, row.entityReclass)", ("recalcRow", _DETAIL)),
    ],
    "d5-2.end-audited": [
        ("期末未审(L) + 账项调整(M) + 重分类调整(N)", "return endUnadjusted + aje + rje", None),
        ("账项调整(M) + 重分类调整(N)", "calcEndAudited(L, row.endAje, row.endRje)", ("recalcRow", _DETAIL)),
    ],
    "d5-2.total": [
        ("Σ 明细行", "return sumRows(rows.value, '合计')", None),
        ("Σ 明细行", "endUnadjusted: calcSubtotal(rows.map(r => r.endUnadjusted))", ("sumRows", _DETAIL)),
        ("按类别另出应收票据 / 应收账款小计", "const catRows = rows.value.filter(r => r.category === cat)",
         ("subtotalByCategory", _DETAIL)),
    ],
    # ── D5-3 调整分录（页面显示走组合式函数里同口径的计算属性，一并钉住）──
    "d5-3.check-balance": [
        ("Σ 借方金额 = Σ 贷方金额", "const isBalanced = Math.abs(balanceDiff) < 0.01", None),
        ("Σ 借方金额 = Σ 贷方金额", "const balanceDiff = debitTotal - creditTotal", None),
        ("Σ 借方金额 = Σ 贷方金额", "Math.abs(balanceDiff.value) < 0.01", ("useD5Adjustment", _ADJUSTMENT)),
    ],
    # ── D5-4 公允价值测算 ──
    "d5-4.remaining-days": [
        ("到期日 − 计量日", "return Math.ceil((d2.getTime() - d1.getTime()) / (1000 * 60 * 60 * 24))", None),
        ("到期日 − 计量日", "const G = calcRemainingDays(row.measurementDate, row.maturityDate)",
         ("recalcFairValueRow", _FV)),
    ],
    "d5-4.discount-interest": [
        ("票面金额 × 市场贴现利率 × 剩余天数 ÷ 365", "return faceValue * rate * days / 365", None),
        ("剩余天数", "const I = calcDiscountInterest(row.faceValue, row.discountRate, G)", ("recalcFairValueRow", _FV)),
    ],
    "d5-4.fair-value": [
        ("票面金额 − 贴现利息", "return faceValue - discountInterest", None),
        ("票面金额 − 贴现利息", "const J = calcFairValue(row.faceValue, I)", ("recalcFairValueRow", _FV)),
    ],
    "d5-4.fair-value-total": [
        ("Σ 各行公允价值", "currentTotal += parseNum(row.fairValue)", None),
        # D5-4 页面合计行显示的是这里
        ("Σ 各行公允价值", "fairValue: calcSubtotal(rows.value.map(r => r.fairValue))", ("totalRow", _FV)),
    ],
    "d5-4.oci-diff": [
        ("D5-2 期末审定合计 − D5-4 票面金额合计", "const diff = d52EndAuditedTotal - faceTotal", None),
        ("D5-2 期末审定合计", "d52EndAuditedTotal += parseNum(row.endAudited)", None),
        ("D5-4 票面金额合计", "const faceTotal = totalRow.value.faceValue", None),
    ],
    "d5-4.rate-reasonability": [
        ("|行贴现利率 − 按票面加权平均利率|", "const deviation = Math.abs(row.discountRate - avgRate)", None),
        ("> 2 个百分点", "const threshold = 0.02", None),
        ("按票面加权平均利率", "const avgRate = totalFace > 0 ? weightedRate / totalFace : 0", None),
    ],
    # ── 附注 ──
    "note.impairment-end": [
        ("上年末 + 本期计提 − 收回转回 − 核销", "return priorEnd + provision - reversal - writeOff", None),
        ("上年末 + 本期计提 − 收回转回 − 核销",
         "calcImpairmentEnd(parseNum(row.priorEnd), parseNum(row.provision), parseNum(row.reversal), "
         "parseNum(row.writeOff),)", ("_recalcImpairmentEndBalances", _DISCLOSURE)),
    ],
}
PIN_EXEMPT: dict[str, str] = {}


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "d5FormulaSheets.ts"), "D5_FORMULA_SHEET_MAP")


def _meta_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in sk.load_meta("D5")}


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    backend_owned=BACKEND_OWNED, declaration_registry=DECLARATION_REGISTRY,
    # 宿主 KNOWN_HTML_SHEETS 仍是字面量（主入口 D5 = 底稿目录，不挂公式）
    host_sheet_keys=host_known_sheets(_read(WP / HOST), frozenset({"D5"})),
    read=_read,
)))


def test_index_rows_are_all_in_roster():
    """底稿目录 D5_INDEX_ROWS 里除目录本身外的每张表都在页签清单里（附注编码 D5-附注上市 ↔ 页签键 附注上市）。"""
    text = _read(COMPOSABLES / "d5SheetLabels.ts")
    block = text[text.index("D5_INDEX_ROWS"):text.index("D5_PROC_INDEX_SHEET_MAP")]
    codes = set(re.findall(r"code:\s*'([^']+)'", block)) - {"D5"}
    assert {c.removeprefix("D5-") if c.startswith("D5-附注") else c for c in codes} == _roster()


def test_discount_interest_divides_by_365():
    """D5-4 贴现利息除以 365（非 360）：元数据 formula 与引擎同口径，防口径回漂。"""
    e = _meta_by_id()["d5-4.discount-interest"]
    assert "365" in e["formula"], f"元数据 D5-4 贴现利息公式缺 365：{e['formula']}"
    block = sk.definition_block(CFG, "calcDiscountInterest", _ENGINE, read=_read)
    assert "/ 365" in sk.code_only(block), "calcDiscountInterest 实现不含 / 365（贴现口径变了）"


def test_mutation_backend_owned_wrong_attribute_is_detected():
    """变异：BACKEND_OWNED 登记的属性不存在 ⇒ backend_owned_problems 红并点名。"""
    bad = {"d5-3.approved-adjustment-bringin": ("app.services.formula_hub.d5_linkage_parts:plan_bringinX", "理由")}
    problems = sk.backend_owned_problems(sk.load_meta("D5"), bad)
    assert any("plan_bringinX" in p for p in problems), problems[:3]
