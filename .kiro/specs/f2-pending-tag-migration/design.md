# F2 存货待搬标签迁移（设计）

> 2026-12-19。前置事实全部来自守卫批现扫（ef6011177），实施会话可免重复调查。

## 现扫事实（2026-12-19，证据 tmp_formula_audit/FIX_BATCH_DONE.md）

### 表分类三态（roster 64 键）

| 态 | 键数 | 明细 |
|----|------|------|
| 已有条目 | 12 | F2-1(10)/F2-2(6)/F2-3(2)/F2-14(2)/F2-38(5)/F2-40(2)/F2-41(2)/F2-44(2)/F2-47(7)/F2-48(2)/F2-62(3)/F2-64(4) |
| 待搬标签（第四态） | 30 | 见 §分组建档 |
| 真无计算（registry） | 20 | F2A/F2-16/F2-21A/F2-21/22/23/24/25/26/F2-55A/F2-61A/F2-63/F2-65~72 |

### 分组建档（30 键，PENDING_TAG_MIGRATION 现值）

| 组 | 键 | 计算来源 composable | 引擎符号（守卫现扫命中） |
|----|----|--------------------|------------------------|
| 通用明细 | F2-4/6/8/9 | useF2DetailSheet（f2/detail/F2DetailSheet.vue 四表共用） | calcEndAmount/calcEndBalance/calcSubtotal/calcUnitPrice |
| 专用明细 | F2-5/7/10/11/12/13 | useF2DetailTurnover / useF2DetailOutsourced / useF2DevProductSheet / useF2DevCostSheet / useF2ContractPerfSheet / useF2BioAssetSheet | calcEndAmount/calcSubtotal/calcUnitPrice/calcEndBalance（各自子集） |
| 截止测试 | F2-29/30/31/32 | useF2CutoffSheet（f2/inspection/F2CutoffSheet.vue 四表共用） | calcSubtotal（另有 isCutoffCorrect/isCutoffCrossPeriod 在主引擎） |
| 分析 | F2-18/19/20 | useF2OverallAnalysis / useF2ProductionSales / useF2CostComparison | calcTurnoverRate/calcChangeRate/calcSubtotal/isChangeRateExceeding/parseNum |
| 检查 | F2-33/34/35 | useF2InspectionCheckFormulas（F2-33/34）+ useF2SubcontractCheck（F2-35，经 useF2InspectionCheckFormulas） | parseNum/calcSubtotal |
| 估值 | F2-39/42/43/49/52 | useF2ValuationTestFormulas（F2-39，与 F2-38 同） / useF2DirectLaborMatrixFormulas（F2-42） / useF2OverheadMatrixFormulas（F2-43） / useF2ImpairmentReversalFormulas（F2-49） / useF2RelatedPurchaseFormulas（F2-52） | calcPriceVariance/calcQuantityVariance/calcStandardCost/calcWeightedAvgPrice/calcVarianceRate/isVarianceExceeding/calcSubtotal/calcAllocationRatio/calcChangeAmount/calcChangeRate/calcNRV/calcImpairmentProvision |
| Special | F2-55/56/57/58/61 | useF2ContractCostFormulas / useF2ContractCostCheckFormulas / useF2ContractCostImpairmentFormulas / useF2LossContractFormulas / useF2PurchasePriceFormulas | calcAuditedAmount/calcSubtotal/calcSubtotalByCategory/calcEndBalance/isLossContract |
| 附注 | 附注上市/附注国企 | useF2DisclosureListed / useF2DisclosureSoe（经 f2DataResourceInventory 组织数据） | parseNum/calcSubtotal/calcNetValue/calcAuditedEnd |

### 已搬条目的标签形态（唯一参照）

- 载体：各计算函数所在的 composable/引擎文件 `/** ... */` 块，字段 = `@formula`（中文算式）/ `@name` /
  `@category`（计算|取数|logic_check）/ `@sheet` / `@id`（`f2-{表}.{短名}`）/ `@owner` / `@symbol` /
  `@order`（表内序号，按 10 递增）/ `@source`（中文说明，结尾括号组放驼峰标识符）。
- 参照实现：`useF2InvMaiFormulaEngine.ts`（f2-1.* / f2-14.*）、`useF2UnitConsumptionFormulas.ts`（f2-64.*）。

## 设计决策

### D1 标签加在哪一层

照 D1~N 全科目惯例：**加在计算函数定义处**（composable/引擎文件），不在 .vue。同一函数服务多表时
（F2DetailSheet 四表共用、F2CutoffSheet 四表共用）两条路线择一，**按组决策**：

- **多 sheet 共条目**（`@sheet` 写多值——gen 是否支持多 sheet 需实施首日核实；不支持则拆条目）：
  适用算法完全同构、仅列标题/科目码不同的组（通用明细 4 表、截止 4 表）。
- **逐表拆条目**（各自 id，`@sheet` 单值）：适用算法有表特化参数的组（估值/分析/检查/Special）。
- 实施首日任务 0：读 `gen_formula_meta.py` 的标签解析器确认多 sheet 语法（现有条目 `sheets` 字段
  已见多值形态——f2-3 条目 sheets 含 F2-3 单值，但骨架 load_meta 的 covered 集合来自
  `e["sheets"]` 列表 ⇒ 生成器已支持多 sheet；以代码为准）。

### D2 id 命名与 order

- 新条目 id 照现有惯例 `f2-{表}.{短名}`（如 f2-4.subtotal / f2-29.cutoff-correct）。
- 同表多条目 order 按 10 递增；跨表共用条目（若走多 sheet）order 取主表序。
- F2-39 与 F2-38 算法同构：**不复制 7 条**，把现有 f2-38.* 的 7 条 `@sheet` 扩为 `F2-38 F2-39`
  （前提 D1 核实多 sheet 语法）或最少改动复制（二选一在任务 0 定）。

### D3 附注两版与披露同步链路

`useF2DisclosureListed/Soe` 的产出经 `f2NoteSectionMap.isF2DisclosureApplicable` 挂披露同步。搬标签只
登记「页面显示的计算」条目（小计/净值/审定数），不动披露同步数据链；`@sheet` 用页签清单键
「附注上市」「附注国企」（清单已在册）。

### D4 F2-64 专项核实（R2.1）

现有 4 条 f2-64.* 在册但守卫判据 1（cited_symbol）此前未跑过 F2——补跑后核实：
@owner/@symbol 指向 `useF2UnitConsumptionFormulas.ts` 的 enrich* 函数是否完整；
若有断链照 D3 试点 C7 先例修（`backend_owned` 或补 @owner）。

### D5 守卫联动机制（防滞留）

- 每组搬完：条目进 f2.json → F2 守卫 `PENDING_TAG_MIGRATION` 删该组键 → 跑 F2 守卫。
- 若条目生成但键忘删：骨架 `sheet_coverage_problems` 点名「登记待搬标签的表已有元数据条目」⇒ 天然卡点。
- 若搬的标签 gen 扫不到（文件不在 scan_globs）：`--check` 会 drift 报错 ⇒ 天然卡点。

## 风险

| 风险 | 缓解 |
|------|------|
| gen 多 sheet 语法不存在，同构组被迫拆条目致条目数翻倍 | 任务 0 先核实；拆条目也可接受（id 多但每条单表，语义更清晰） |
| 矩阵型表（F2-41/42/43/44）列组合多，@formula 算式写得笼统 | 照 f2-41 现有条目粒度（calcSubtotal/calcAllocationRatio 级），不逐列展开 |
| 附注条目与披露同步链路语义重叠 | 只登记显示层计算，条目 source 注明「披露同步链路另管数据」 |
| 四宿主宿主组件后续重构（sync managed sheet 变化） | F2 守卫 `_EXTRA_HOST_KEYS` 已钉 config 间接分发键，宿主改动守卫会红 |
