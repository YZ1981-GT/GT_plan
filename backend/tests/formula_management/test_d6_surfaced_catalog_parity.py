# -*- coding: utf-8 -*-
"""D6 合同资产公式元数据 parity 守卫（spec formula-center-subject-rollout 批 1，改写自 2026-12-13 的静态目录版）。

条目来自 ``backend/data/formula_meta/d6.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 D6 的数据表与科目专有判据。

后端实现条目（前端无挂点，标签在声明文件 ``d6FormulaDeclarations.ts``）：已审批调整带入明细
（``d6_linkage_parts``）、附注上市版按组合明细期末段推送（``d6_disclosure_extract``）。

科目专有判据：
1. 底稿目录 ``d6SheetLabels.D6_INDEX_ROWS`` 的表（附注编码去 ``D6-`` 前缀，不计主入口 D6）= 页签清单
   （保留自静态目录版「表全覆盖」的取表口径）；
2. 宿主 ``KNOWN_HTML_SHEETS`` 仍是字面量，去掉主入口 D6 后 = 页签清单（标准用例 ``test_roster_matches_host_dispatch_keys``）；
3. D6-2 / D6-3 期末未审以期初未审起算：PIN 钉调用方 ``recalcRow`` / ``recalcImpairmentRow`` 传入的实参。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.routers.wp_surfaced_d import D6_SHARED_SHEETS
from app.services.formula_hub.d6_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import D6_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, host_known_sheets, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
PREFIX = "audit-platform/frontend/src/components/workpaper/"

#: 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD6FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "shared/classAdjudicationModel.ts",
}
#: 页签 → 页面组件（GtD6ContractAssets 按 currentSheet 分发）
SHEET_TAB = {
    "D6A": "d6/D6TabProcedure.vue",
    "D6-1": "d6/D6TabAdjudication.vue",
    "D6-2": "d6/D6TabDetail.vue",
    "D6-3": "d6/D6TabImpairmentDetail.vue",
    "D6-4": "d6/D6TabAdjustment.vue",
    "D6-5": "d6/D6TabRelatedParty.vue",
    "D6-6": "d6/D6TabVoucherCheck.vue",
    "D6-7": "d6/D6TabPolicyCheck.vue",
    "D6-8": "d6/D6TabEclCalculation.vue",
    "D6-9": "d6/D6TabWriteoffCheck.vue",
    "附注上市": "d6/D6TabDisclosure.vue",
    "附注国企": "d6/D6TabDisclosure.vue",
}
HOST = "GtD6ContractAssets.vue"
#: 跨表容器：宿主与 crossSheet 被每张表共用，算进单表闭包会让「无计算」判据恒假
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD6CrossSheet.ts"})
#: 后端实现条目：id → ("模块:属性", 理由)。骨架校验 importlib 可解析与 owner 前缀
BACKEND_OWNED: dict[str, tuple[str, str]] = {
    "d6-1.approved-adjustment-bringin": (
        "app.services.formula_hub.d6_linkage_parts:gross_bringin_spec",
        "统一刷新时把已审批 1141 调整按客户带入 D6-2、1142 / 1231-05 调整按项目带入 D6-3，前端无挂点；"
        "带入结果由明细行记录追溯",
    ),
    "note.listed-groups-push": (
        "app.services.formula_hub.d6_disclosure_extract:groups_target",
        "统一刷新时公式推送把 D6-8 账龄组合各段写进附注上市版按组合明细的期末段，前端无挂点",
    ),
}
#: 声明文件（两条后端实现条目的 JSDoc 标签在这里；生成器从这里扫描）
_DECLARATION_FILE = PREFIX + "composables/d6FormulaDeclarations.ts"
#: 声明登记表：id → 理由
DECLARATION_REGISTRY: dict[str, str] = {
    "d6-1.approved-adjustment-bringin": "已审批 1141 调整按客户带入 D6-2、1142 / 1231-05 调整按项目带入 D6-3 的期末调整列",
    "note.listed-groups-push": "D6-8 账龄组合各段审定余额 / 应计提 / 损失率推送进附注按组合明细期末段",
}

CFG = sk.SubjectGuardConfig(
    subject="D6",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=D6_NO_COMPUTATION,
    shared_sheets=D6_SHARED_SHEETS,
    declaration_file=_DECLARATION_FILE,
)

_ENGINE = PREFIX + "composables/useD6FormulaEngine.ts"
_MODEL = PREFIX + "composables/d6AdjudicationModel.ts"
_CLASS = PREFIX + "composables/shared/classAdjudicationModel.ts"
_TCR = PREFIX + "composables/templateChangeRate.ts"
_ADJ = PREFIX + "composables/useD6Adjudication.ts"
_DETAIL = PREFIX + "composables/useD6Detail.ts"
_IMPAIRMENT = PREFIX + "composables/useD6ImpairmentDetail.ts"
_ADJUSTMENT = PREFIX + "composables/useD6Adjustment.ts"
_RELATED = PREFIX + "composables/useD6RelatedParty.ts"
_ECL = PREFIX + "composables/useD6EclCalculation.ts"
_DISCLOSURE = PREFIX + "composables/useD6Disclosure.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D6-1 审定表 ──
    # 期末未审：借方科目「借 − 贷」在引擎；目录文字写「期初审定」起算，代码以期初未审起算（见 d6-2 两条钉）
    "d6-1.end-unadjusted": [("借方发生 − 贷方发生", "return priorBalance + debit - credit",
                             ("calcEndUnadjustedDebit", _ENGINE))],
    "d6-1.audited": [("未审 + 账项调整(AJE) + 重分类调整(RJE)", "audited: unadjusted + aje + rje", ("amounts", _CLASS))],
    "d6-1.net-value-rows": [
        ("合同资产原值 − 坏账准备", "return { rowKey, label, ...minusTotals(a, b) }", ("readD6AdjudicationModel", _MODEL)),
        ("合同资产原值 − 坏账准备", "total: minusTotals(g.block.total, p.block.total)", ("readD6AdjudicationModel", _MODEL)),
    ],
    "d6-1.block-total": [("小计 − 减:列示于其他非流动资产的合同资产",
                          "total: minusTotals(subtotal, totalOf([deduction]))", ("block", _MODEL))],
    "d6-1.change-rate": [
        ("变动额 ÷ 期初审定", "changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited)", None),
        ("期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'", "if (prior === 0) return current > 0 ? 1 : 'N/A'",
         ("calcTemplateChangeRate", _TCR)),
        ("期初=0 且 审定=0 → 空", "if (prior === 0 && current === 0) return blank", ("calcTemplateChangeRate", _TCR)),
        ("变动额 ÷ 期初审定", "return (current - prior) / prior", ("calcTemplateChangeRate", _TCR)),
    ],
    "d6-1.change-amount": [
        ("期末审定 − 期初审定", "return current - prior", None),
        ("期末审定 − 期初审定", "changeAmount: calcChangeAmount(t.prior.audited, t.current.audited)", ("fromTotals", _ADJ)),
    ],
    "d6-1.net-value-validation": [("净值合计 − (原值合计 − 坏账合计)",
                                   "const diff = totals.block3.total - (totals.block1.total - totals.block2.total)", None)],
    "d6-1.trial-balance-diff": [("净值合计期末审定 − 试算平衡表数",
                                 "model.value.net.total.current.audited - trialBalanceAmount.value", None)],
    # ── D6-2 明细表（🔴 期末未审以期初未审起算）──
    "d6-2.end-unadjusted-debit": [
        ("期初未审 + 借方发生 − 贷方发生", "return priorBalance + debit - credit", None),
        ("期初未审", "calcEndUnadjustedDebit(row.priorUnadjusted, row.debitAmount, row.creditAmount)", ("recalcRow", _DETAIL)),
    ],
    "d6-2.end-audited": [
        ("期末未审 + 账项调整 + 重分类调整", "return endUnadjusted + aje + rje", None),
        ("期末未审 + 账项调整 + 重分类调整", "const endAudited = calcEndAudited(endUnadjusted, row.endAje, row.endRje)",
         ("recalcRow", _DETAIL)),
    ],
    # ── D6-3 减值准备明细（🔴 期末未审以期初未审起算，模板 K = B + SUM(F:G) − SUM(H:J)）──
    "d6-3.impairment-end-unadjusted": [
        ("期初未审 + 计提 + 其他增加 − 转回 − 核销 − 其他减少",
         "return priorUnadjusted + provision + otherIncrease - reversal - writeOff - otherDecrease", None),
        ("期初未审", "row.priorUnadjusted, row.provision, row.otherIncrease,", ("recalcImpairmentRow", _IMPAIRMENT)),
    ],
    "d6-3.end-audited": [
        ("期末未审 + 账项调整 + 重分类调整", "return endUnadjusted + aje + rje", None),
        ("期末未审 + 账项调整 + 重分类调整", "const endAudited = calcEndAudited(endUnadjusted, row.endAje, row.endRje)",
         ("recalcImpairmentRow", _IMPAIRMENT)),
    ],
    "d6-3.reconciliation": [
        ("D6-3 期末审定合计 − D6-1 坏账准备小计", "const diff = d63Total - d61Total", None),
        ("D6-3 期末审定合计", "const d63Total = totalRow.value.endAudited", None),
        ("D6-1 坏账准备小计", "const d61Total = crossSheet.blockTotals.value.block2.subtotal", None),
    ],
    # ── D6-4 调整分录 ──
    "d6-4.balanced": [
        ("Σ 借方金额 = Σ 贷方金额", "Math.abs(balanceDiff.value) < 0.01", None),
        ("Σ 借方金额 = Σ 贷方金额", "debitTotal.value - creditTotal.value", ("balanceDiff", _ADJUSTMENT)),
    ],
    # ── D6-5 关联方 ──
    "d6-5.related-party-end-balance": [
        ("期初余额 + 借方发生 − 贷方发生", "return priorBalance + debit - credit", None),
        ("期初余额 + 借方发生 − 贷方发生",
         "calcRelatedPartyEndBalance(row.priorBalance, row.debitAmount, row.creditAmount)",
         ("recalcRelatedPartyRow", _RELATED)),
    ],
    "d6-5.book-value": [
        ("期末余额 − 坏账准备", "return endBalance - impairment", None),
        ("期末余额 − 坏账准备", "const bookValue = calcBookValue(endBalance, row.impairment)",
         ("recalcRelatedPartyRow", _RELATED)),
    ],
    # ── D6-6 检查表（分母按方向取 D6-2）──
    "d6-6.check-ratio-debit": [
        ("区块(1) 借方检查金额 ÷ D6-2 借方发生合计", "ratio: debitTotal > 0 ? block1Debit / debitTotal : 0", None),
        ("D6-2 借方发生合计", "debitTotal = calcSubtotal(detailRows.map((r: any) => parseNum(r.debitAmount)))", None),
    ],
    "d6-6.check-ratio-credit": [
        ("区块(1) 贷方检查金额 ÷ D6-2 贷方发生合计", "ratio: creditTotal > 0 ? block1Credit / creditTotal : 0", None),
        ("D6-2 贷方发生合计", "creditTotal = calcSubtotal(detailRows.map((r: any) => parseNum(r.creditAmount)))", None),
    ],
    "d6-6.check-ratio-post": [
        ("区块(2) 期后贷方检查金额 ÷ D6-2 期末审定合计",
         "ratio: endAuditedTotal > 0 ? block2Credit / endAuditedTotal : 0", None),
        ("D6-2 期末审定合计", "endAuditedTotal = calcSubtotal(detailRows.map((r: any) => parseNum(r.endAudited)))", None),
    ],
    # 进度条的「÷ 目标样本量」在模板表达式里（定义块够不到），只钉已抽取样本数
    "d6-6.sample-progress": [("已抽取样本数", "block1Rows.value.length + block2Rows.value.length", None)],
    # ── D6-8 减值测算 ──
    "d6-8.expected-provision": [
        ("审定余额 × 预期信用损失率", "return balance * lossRate", None),
        ("审定余额 × 预期信用损失率", "calcExpectedProvision(row.auditedBalance, row.lossRate)", ("recalcSingleRow", _ECL)),
    ],
    "d6-8.ecl-difference": [
        ("应计提 − 账面余额", "return expectedProvision - bookBalance", None),
        ("应计提 − 账面余额", "calcEclDifference(expectedProvision, row.bookBalance)", ("recalcSingleRow", _ECL)),
    ],
    # 挂点 = D6-8 页面合计行实际用的 grandTotal（原挂 useD6CrossSheet.eclReferenceValues 无页面读取，批 1 改挂）
    "d6-8.ecl-reference-values": [
        ("单项合计 + 各组合小计", "expectedProvision: singleTotal.value.provision + groupProvisionSum", None),
        ("各组合小计", "const groupProvisionSum = calcSubtotal(agingGroupTotals.value.map(g => g.provision))", None),
    ],
    "d6-8.ecl-vs-impairment-diff": [("D6-8 ECL 应计提合计 − D6-3 账面减值合计", "const diff = eclTotal - impTotal", None)],
    # ── D6-9 转回核销 ──
    "d6-9.reversal-total": [("Σ D6-9-reversal-rows 转回金额",
                             "reversalRows.value.reduce((sum, r) => sum + r.reversalAmount, 0)", None)],
    "d6-9.writeoff-total": [("Σ D6-9-writeoff-rows 核销金额",
                             "writeoffRows.value.reduce((sum, r) => sum + r.writeoffAmount, 0)", None)],
    "d6-9.reversal-cross-check": [
        ("|D6-9 转回合计 − Σ D6-3 转回列| < 0.01",
         "const reversalDiff = Math.abs(d69ReversalTotal - d63ReversalTotal)", None),
        ("< 0.01 → 通过", "if (reversalDiff < 0.01 && writeoffDiff < 0.01) {", None),
        ("Σ D6-3 转回列", "d63ReversalTotal += parseFloat(row.reversal || row.reversalAmount || 0) || 0", None),
    ],
    "d6-9.writeoff-cross-check": [
        ("|D6-9 核销合计 − Σ D6-3 核销列| < 0.01",
         "const writeoffDiff = Math.abs(d69WriteoffTotal - d63WriteoffTotal)", None),
        ("< 0.01 → 通过", "if (reversalDiff < 0.01 && writeoffDiff < 0.01) {", None),
        ("Σ D6-3 核销列",
         "d63WriteoffTotal += parseFloat(row.writeOff || row.writeOffAmount || row.writeoffAmount || 0) || 0", None),
    ],
    # ── 附注 ──
    "note.percentage": [
        ("该类别金额 ÷ 合计金额 × 100", "return (amount / total) * 100", None),
        ("该类别金额 ÷ 合计金额 × 100", "endPercentage: calcPercentage(r.balance, totalBalance)",
         ("listedSections", _DISCLOSURE)),
    ],
}
PIN_EXEMPT: dict[str, str] = {}


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "d6FormulaSheets.ts"), "D6_FORMULA_SHEET_MAP")


globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS, pin_exempt=PIN_EXEMPT,
    backend_owned=BACKEND_OWNED, declaration_registry=DECLARATION_REGISTRY,
    host_sheet_keys=host_known_sheets(_read(WP / HOST), frozenset({"D6"})),
    read=_read,
)))


def _index_sheets() -> set[str]:
    """底稿目录 ``D6_INDEX_ROWS`` 的表编码：附注编码去 ``D6-`` 前缀，主入口 D6（底稿目录）不挂公式不计。"""
    text = _read(COMPOSABLES / "d6SheetLabels.ts")
    block = text[text.index("D6_INDEX_ROWS"):text.index("D6_PROC_INDEX_SHEET_MAP")]
    codes = set(re.findall(r"code:\s*'([^']+)'", block))
    return {c.removeprefix("D6-") if c.startswith("D6-附注") else c for c in codes} - {"D6", "D6-目录"}


def test_index_sheets_match_roster():
    """底稿目录里的每张表都在页签清单里（静态目录版「表全覆盖」按目录取表，这里钉住两份清单不漂移）。"""
    index = _index_sheets()
    assert len(index) == 12, sorted(index)
    assert index == _roster(), f"目录多 {sorted(index - _roster())}，页签清单多 {sorted(_roster() - index)}"
