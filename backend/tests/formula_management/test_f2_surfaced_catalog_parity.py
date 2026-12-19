# -*- coding: utf-8 -*-
"""F2 存货公式元数据 parity 守卫（2026-12-19 F-3 补齐：F2 此前无 parity 守卫）。

条目来自 ``backend/data/formula_meta/f2.json``（前端 JSDoc 标签生成），判据全部调骨架
:mod:`meta_parity_skeleton`，用例外壳见 :mod:`subject_guard_suite`；本文件只留 F2 的数据表。

F2 是全科目唯一的**四宿主**科目（``host`` 传元组，一层闭包取并集）+ **三个共享引擎**：
- GtF2InventoryMain（F2A、F2-1~14、F2-16、F2-18~20、附注两版）；F2-3/4/6/8/9 经 detailConfig、
  F2-29~32 经 cutoffConfig 间接分发（无 currentSheet 字面量 ⇒ 补进 ``_EXTRA_HOST_KEYS``）；
- GtF2StocktakeBundle（F2-21A、F2-21~26；el-tabs + tabComponent map 分发，无字面量）；
- GtF2InventoryValuation（F2-33~35、F2-38~44、F2-47~49、F2-52）；
- GtF2InventorySpecial（F2-55A、F2-55~58、F2-61A、F2-61~72；组件在 ``f2-special/`` 目录）。

「无计算」/「待搬标签」两类登记（2026-12-19 现扫，证据 tmp_formula_audit/_probe_f2all.py 等）：
- ``F2_NO_COMPUTATION``（registry）20 键真无页面聚合公式（程序表/问卷/计划/清单/访谈登记等；
  F2-24/25/26 闭包仅经监盘 OCR 的 parseNum 纯转换，
  tool_symbols 覆盖后仍是真无计算）；
- ``PENDING_TAG_MIGRATION``（本文件）32 键「有计算、待搬标签」——页面闭包**确实**引用共享引擎函数
  （明细表 calcSubtotal 族 / 截止 calcSubtotal / 检查 parseNum+calcSubtotal / 分析 calcChangeRate 族 /
  估值同引擎兄弟表全符号 / Special 各自 *Formulas），只是 @formula 标签未搬上、元数据没生成条目。
  第四态是骨架 ``pending_tag_migration`` 的反证伪判据：这些表**必须**命中计算函数，命中为空即红。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.formula_hub.f2_value_bindings import SUBJECT_BINDINGS
from tests.formula_management import meta_parity_skeleton as sk
from tests.formula_management.subject_guard_registry import F2_NO_COMPUTATION
from tests.formula_management.subject_guard_suite import SuiteData, roster_keys, standard_suite

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"

#: 共享计算模块：只在这里「定义」的函数不算页面在用（F2 三引擎：核心 / 计价减值 / Special）
SHARED = frozenset({
    COMPOSABLES / "useF2InvMaiFormulaEngine.ts",
    COMPOSABLES / "useF2InvValFormulaEngine.ts",
    COMPOSABLES / "useF2SpecialFormulaEngine.ts",
})
#: 页签 → 页面组件（相对 workpaper_dir；四宿主各自子目录，Special 组在 f2-special/）
SHEET_TAB: dict[str, str] = {
    # ── GtF2InventoryMain（f2/ core + analysis + detail + inspection）──
    "F2A": "f2/core/F2TabProcedure.vue",
    "F2-1": "f2/core/F2TabAdjudication.vue",
    "F2-2": "f2/core/F2TabDetailSummary.vue",
    "F2-3": "f2/detail/F2DetailSheet.vue",
    "F2-4": "f2/detail/F2DetailSheet.vue",
    "F2-5": "f2/detail/F2DetailSheetTurnover.vue",
    "F2-6": "f2/detail/F2DetailSheet.vue",
    "F2-7": "f2/detail/F2DetailSheetOutsourced.vue",
    "F2-8": "f2/detail/F2DetailSheet.vue",
    "F2-9": "f2/detail/F2DetailSheet.vue",
    "F2-10": "f2/detail/F2DetailSheetDev.vue",
    "F2-11": "f2/detail/F2DetailSheetDevCost.vue",
    "F2-12": "f2/detail/F2DetailSheetContractPerf.vue",
    "F2-13": "f2/detail/F2DetailSheetBio.vue",
    "F2-14": "f2/core/F2TabAdjustment.vue",
    "F2-16": "f2/analysis/F2TabPolicy.vue",
    "F2-18": "f2/analysis/F2TabOverallAnalysis.vue",
    "F2-19": "f2/analysis/F2TabProductionSales.vue",
    "F2-20": "f2/analysis/F2TabCostComparison.vue",
    "F2-29": "f2/inspection/F2CutoffSheet.vue",
    "F2-30": "f2/inspection/F2CutoffSheet.vue",
    "F2-31": "f2/inspection/F2CutoffSheet.vue",
    "F2-32": "f2/inspection/F2CutoffSheet.vue",
    "附注上市": "f2/core/F2TabDisclosureListed.vue",
    "附注国企": "f2/core/F2TabDisclosureSoe.vue",
    # ── GtF2StocktakeBundle（f2/stocktake）──
    "F2-21A": "f2/stocktake/F2TabStocktakeProcedure.vue",
    "F2-21": "f2/stocktake/F2TabStocktakePlan.vue",
    "F2-22": "f2/stocktake/F2TabStocktakeQuestionnaire.vue",
    "F2-23": "f2/stocktake/F2TabStocktakeSummary.vue",
    "F2-24": "f2/stocktake/F2TabStocktakeReconcile.vue",
    "F2-25": "f2/stocktake/F2TabStocktakeSampleResult.vue",
    "F2-26": "f2/stocktake/F2TabStocktakeRollforward.vue",
    # ── GtF2InventoryValuation（f2/valuation）──
    "F2-33": "f2/valuation/F2TabPurchaseInboundCheck.vue",
    "F2-34": "f2/valuation/F2TabMaterialUsageCheck.vue",
    "F2-35": "f2/valuation/F2TabSubcontractCheck.vue",
    "F2-38": "f2/valuation/F2TabValuationAvg.vue",
    "F2-39": "f2/valuation/F2TabValuationFifo.vue",
    "F2-40": "f2/valuation/F2TabStandardCostTest.vue",
    "F2-41": "f2/valuation/F2TabProductionCostDetail.vue",
    "F2-42": "f2/valuation/F2TabDirectLaborAnalysis.vue",
    "F2-43": "f2/valuation/F2TabOverheadDetail.vue",
    "F2-44": "f2/valuation/F2TabCostAllocation.vue",
    "F2-47": "f2/valuation/F2TabImpairmentTest.vue",
    "F2-48": "f2/valuation/F2TabObsoleteInventory.vue",
    "F2-49": "f2/valuation/F2TabImpairmentReversal.vue",
    "F2-52": "f2/valuation/F2TabRelatedPurchase.vue",
    # ── GtF2InventorySpecial（f2-special/ contract + ipo）──
    "F2-55A": "f2-special/contract/F2TabContractProcedure.vue",
    "F2-55": "f2-special/contract/F2TabContractCostDetail.vue",
    "F2-56": "f2-special/contract/F2TabContractCostCheck.vue",
    "F2-57": "f2-special/contract/F2TabImpairment.vue",
    "F2-58": "f2-special/contract/F2TabLossContract.vue",
    "F2-61A": "f2-special/ipo/F2TabIpoProcedure.vue",
    "F2-61": "f2-special/ipo/F2TabPurchasePrice.vue",
    "F2-62": "f2-special/ipo/F2TabUnitPrice.vue",
    "F2-63": "f2-special/ipo/F2TabCapacityEnergy.vue",
    "F2-64": "f2-special/ipo/F2TabUnitConsumption.vue",
    "F2-65": "f2-special/ipo/F2TabRelatedPartyInquiry.vue",
    "F2-66": "f2-special/ipo/F2TabRelatedPartyMarket.vue",
    "F2-67": "f2-special/ipo/F2TabUndisclosedParty.vue",
    "F2-68": "f2-special/ipo/F2TabSupplierStructure.vue",
    "F2-69": "f2-special/ipo/F2TabSupplierChecklist.vue",
    "F2-70": "f2-special/ipo/F2TabSupplierInfoCheck.vue",
    "F2-71": "f2-special/ipo/F2TabInterviewSummary.vue",
    "F2-72": "f2-special/ipo/F2TabInterviewDetail.vue",
}
#: 四宿主（多宿主科目，骨架 host 元组；一层闭包并集挂每张表）
HOSTS: tuple[str, ...] = (
    "GtF2InventoryMain.vue",
    "GtF2StocktakeBundle.vue",
    "GtF2InventoryValuation.vue",
    "GtF2InventorySpecial.vue",
)
CROSS_TABLE_CONTAINERS = frozenset({
    *HOSTS,
    # useF2Adjudication 是审定共享 composable（F2-1 等经闭包带入），其 calcAuditedEnd/calcNetValue
    # 属审定链路；各明细表自身无 @formula 标签，判据 1 仍逐条查它们自己的实现（非绕过）。
    "composables/useF2Adjudication.ts",
})
#: F2 无计算的表 → 理由（已迁 subject_guard_registry.F2_NO_COMPUTATION；20 键）
NO_COMPUTATION: dict[str, str] = F2_NO_COMPUTATION

#: 「有计算、待搬标签」（第四态，骨架 pending_tag_migration）：页面闭包有共享引擎真实计算，
#: @formula 标签未搬、元数据无条目。分六组，理由注明真实计算来源 composable；搬完标签生成条目后
#: 须把键移出本表（骨架 sheet_coverage 判「待搬表有条目」红，防滞留）。
PENDING_TAG_MIGRATION: dict[str, str] = {
    # ── 通用明细表组（F2DetailSheet 共用 useF2DetailSheet 计算：小计/单价/期末额/期末余额）──
    # F2-3 主表已搬标签有条目；4/6/8/9 共用同一页面组件未搬
    "F2-4": "材料采购/在途物资明细：同 F2DetailSheet 引擎（hasPostPeriod 期后结转），标签未搬",
    "F2-6": "自制半成品明细：同 F2DetailSheet 引擎，标签未搬",
    "F2-8": "库存商品明细：同 F2DetailSheet 引擎（hasSalesOrderCols/hasSalesLedgerRecon），标签未搬",
    "F2-9": "发出商品明细：同 F2DetailSheet 引擎（dispatched 身份列），标签未搬",
    # ── 专用明细组（各自 Sheet composable 直接 import 主引擎计算）──
    "F2-5": "周转材料明细：useF2DetailTurnover 用 calcSubtotal/calcUnitPrice 等，标签未搬",
    "F2-7": "委托加工物资明细：useF2DetailOutsourced 用 calcUnitPrice/calcSubtotal，标签未搬",
    "F2-10": "开发产品明细：useF2DevProductSheet 用 calcEndAmount/calcSubtotal/calcUnitPrice，标签未搬",
    "F2-11": "开发成本明细：useF2DevCostSheet 用 calcEndAmount/calcSubtotal，标签未搬",
    "F2-12": "合同履约成本明细：useF2ContractPerfSheet 用 calcEndAmount/calcSubtotal，标签未搬",
    "F2-13": "消耗性生物资产明细：useF2BioAssetSheet 用 calcEndAmount/calcEndBalance/calcSubtotal，标签未搬",
    # ── 监盘组（OCR 导入 parseNum 纯转换之外，F2-24/25/26 真无聚合 ⇒ 不在本表）──
    # ── 截止测试组（useF2CutoffSheet 用 calcSubtotal 汇总样本金额）──
    "F2-29": "截止测试-入库(账→单)：useF2CutoffSheet 用 calcSubtotal，标签未搬",
    "F2-30": "截止测试-入库(单→账)：同上，标签未搬",
    "F2-31": "截止测试-出库(账→单)：同上，标签未搬",
    "F2-32": "截止测试-出库(单→账)：同上，标签未搬",
    # ── 分析组（各自 composable 有变动率/周转率等真实派生）──
    "F2-18": "存货总体分析表：useF2OverallAnalysis 用 calcTurnoverRate/calcChangeRate 等，标签未搬",
    "F2-19": "产销量变动分析表：useF2ProductionSales 用 calcChangeRate/calcSubtotal，标签未搬",
    "F2-20": "产品年度成本比较分析：useF2CostComparison 用 calcChangeRate/isChangeRateExceeding，标签未搬",
    # ── 检查/核查组（useF2InspectionCheck 族用 parseNum+calcSubtotal）──
    "F2-33": "存货采购入库检查表：useF2InspectionCheckFormulas 用 parseNum/calcSubtotal，标签未搬",
    "F2-34": "材料领用检查表：同上，标签未搬",
    "F2-35": "委托加工物资核查表：同上（经 useF2SubcontractCheck），标签未搬",
    # ── 计价减值组（同引擎兄弟表 F2-38/40/41/44/47/48 已有条目，这几张共用同款计算未搬标签）──
    "F2-39": "计价方法测试-先进先出：与 F2-38 同引擎（useF2ValuationTestFormulas 全符号），标签未搬",
    "F2-42": "直接人工分析表：useF2DirectLaborMatrixFormulas 用 calcSubtotal/calcChangeRate，标签未搬",
    "F2-43": "制造费用明细表：useF2OverheadMatrixFormulas 同上，标签未搬",
    "F2-49": "跌价转回：useF2ImpairmentReversalFormulas 用 calcSubtotal（NRV 族来自兄弟表闭包），标签未搬",
    "F2-52": "关联采购分析表：useF2RelatedPurchaseFormulas 用 calcPriceVariance/calcSubtotal，标签未搬",
    # ── Special 组（各自 *Formulas composable import Spe 引擎）──
    "F2-55": "合同履约成本构成明细：useF2ContractCostFormulas 用 calcAuditedAmount/calcSubtotal，标签未搬",
    "F2-56": "合同履约成本检查表：useF2ContractCostCheckFormulas 用 calcSubtotal，标签未搬",
    "F2-57": "合同履约成本减值测算：useF2ContractCostImpairmentFormulas 用 calcSubtotal，标签未搬",
    "F2-58": "亏损合同预计损失测算：useF2LossContractFormulas 用 calcSubtotal/isLossContract，标签未搬",
    "F2-61": "原材料采购价格分析表：useF2PurchasePriceFormulas 用 calcSubtotal，标签未搬",
    # ── 附注两版（披露计算在 useF2DisclosureListed/Soe：parseNum/calcSubtotal/calcNetValue/calcAuditedEnd，
    #    经 f2DataResourceInventory 组织披露数据）——E1 同型：纯展示组件挂披露同步链路，条目待搬 ──
    "附注上市": "存货附注（上市模板）：useF2DisclosureListed 有披露小计/净值计算，标签未搬",
    "附注国企": "存货附注（国企模板）：useF2DisclosureSoe 同上，标签未搬",
    # F2-62 单价分析已有条目（f2.json 在册）；F2-64 单耗分析的自有公式层（useF2UnitConsumptionFormulas）
    # 不经三引擎 ⇒ 都不在本表，真实缺口见文件尾注
}

SHARED_SHEETS: dict[str, str] = {}

CFG = sk.SubjectGuardConfig(
    subject="F2",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOSTS,
    shared_modules=SHARED,
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=NO_COMPUTATION,
    pending_tag_migration=PENDING_TAG_MIGRATION,
    shared_sheets=SHARED_SHEETS,
    declaration_file=None,
    # parseNum 是纯数值清洗（字符串→number），F2-24/25/26 等监盘/登记表经 OCR 导入引用它不算计算；
    # serializeRows 族同理（主引擎导出）。
    no_computation_tool_symbols=frozenset({"parseNum", "serializeRows", "deserializeRows"}),
)

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。过渡期未打钉（同 E1/F1），逐条豁免待后续批次补。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {}

_DISPATCH_RE = re.compile(r"currentSheet\s*===\s*'([^']+)'")

#: Main 宿主字面量里 detailConfig/cutoffConfig 间接分发的键 + StocktakeBundle（el-tabs 无字面量）+ 附注
#: （Main 用「附注上市/附注国企」中文字面量，已被 _DISPATCH_RE 抓到；其余宿主无附注分支）。
_EXTRA_HOST_KEYS: frozenset[str] = frozenset({
    "F2-3", "F2-4", "F2-6", "F2-8", "F2-9",              # Main detailConfig（f2DetailSheetConfigs）
    "F2-29", "F2-30", "F2-31", "F2-32",                  # Main cutoffConfig（f2CutoffSheetConfigs）
    "F2-21A", "F2-21", "F2-22", "F2-23", "F2-24", "F2-25", "F2-26",  # StocktakeBundle el-tabs
})
#: 页签清单键在守卫侧视为已由宿主分发的额外键（比对时并入 host_sheet_keys）

def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _roster() -> frozenset[str]:
    return roster_keys(_read(COMPOSABLES / "f2FormulaSheets.ts"), "F2_FORMULA_SHEET_MAP")


def _host_dispatch_keys() -> frozenset[str]:
    """四宿主 currentSheet 字面量并集 + config/el-tabs 间接分发的特例键（与 roster 全量比对）。"""
    keys: set[str] = set()
    for h in HOSTS:
        keys |= set(_DISPATCH_RE.findall(_read(WP / h)))
    return frozenset(keys) | _EXTRA_HOST_KEYS


#: 未钉 PIN 候选的过渡豁免（pin_min=0.0 只关比例判据，逐条硬判据仍在 ⇒ 逐条豁免并注明理由）
PIN_EXEMPT: dict[str, str] = {}
for _e in sk.load_meta("F2"):
    if _e["id"] in sk.pin_candidates([_e]) and _e["id"] not in FORMULA_PIN:
        PIN_EXEMPT[_e["id"]] = "F-3 补齐批（2026-12-19）未打钉：逐条 PIN 待后续批次按公式口径补"

#: 键清单夹具（F2 值来源现扫：F2-3/F2-47/F2-48 三表 10 键）：非空 ⇒ 反向覆盖断言生效
KEYS_FIXTURE = REPO / "backend/tests/fixtures/value_source_keys/f2.txt"

globals().update(standard_suite(SuiteData(
    cfg=CFG, formula_pin=FORMULA_PIN, roster=_roster(), bindings=SUBJECT_BINDINGS,
    pin_exempt=PIN_EXEMPT, host_sheet_keys=_host_dispatch_keys(), read=_read,
    keys_fixture=KEYS_FIXTURE if KEYS_FIXTURE.is_file() else None,
    pin_min=0.0,
)))

# ── 本地补充用例 ─────────────────────────────────────────────────────────────

def test_pending_tag_migration_claims_are_falsifiable():
    """第四态反证伪（照骨架 coverage_problems 语义，F2 侧全量跑一遍并给组级报错信息）。"""
    problems = [p for p in sk.coverage_problems(CFG, sk.load_meta("F2"), read=_read)
                if "待搬标签" in p or "待搬" in p]
    assert not problems, "\n".join(problems)


def test_no_computation_without_hits_keeps_parse_num_exempt():
    """F2-24/25/26 的证伪只靠 parseNum 纯转换支撑：一旦引擎导出变化（新增真实计算符号），
    registry 的登记会自动被 standard_suite 的证伪用例打红——本用例钉「当前 tool_symbols 集合」。"""
    assert sk.no_computation_hits(CFG, "F2-24", read=_read) == []
    assert sk.no_computation_hits(CFG, "F2-25", read=_read) == []
    assert sk.no_computation_hits(CFG, "F2-26", read=_read) == []


# ── 真实遗留缺口备忘（不在本守卫范围，搬标签是实施工程非守卫判定）───────────────
# ① PENDING_TAG_MIGRATION 30 键：页面有计算、@formula 标签未搬（明细/截止/检查/分析/估值/Special/附注
#    七组）。搬标签 → gen --write 重生成 f2.json → 键移出 pending（骨架 sheet_coverage 会点名滞留）。
# ② F2-64 单耗分析：自有公式层 useF2UnitConsumptionFormulas（结构合计/占比/变动阈值）不 import 三引擎，
#    骨架反证伪测不到它；搬标签时须先把它接进 SHARED 或单列为第四引擎。
# ③ E1-26 现金流交易分析同理（E1 守卫 NO_COMPUTATION 登记理由已注明「逐笔登记」）。
