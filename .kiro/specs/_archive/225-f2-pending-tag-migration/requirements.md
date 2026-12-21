# F2 存货待搬标签迁移（需求）

> 立项 2026-12-19。来源：F-3 守卫批（ef6011177 / v1.0.614）现扫发现——F2_NO_COMPUTATION 原 44 键里 24 键被
> 页面闭包证伪（有真实计算但 @formula 标签未搬、元数据无条目）。守卫已按事实改判第四态
> `PENDING_TAG_MIGRATION`（30 键，含附注两版），本 spec 把这批标签搬上、元数据生成条目、键移出 pending。
> 守卫批记录：`tmp_formula_audit/FIX_BATCH_DONE.md`。

## 背景

F2 存货是全科目最复杂形态：四宿主（GtF2InventoryMain/StocktakeBundle/InventoryValuation/InventorySpecial）
+ 三共享引擎（useF2InvMaiFormulaEngine / useF2InvValFormulaEngine / useF2SpecialFormulaEngine）+ 64 键页签。
现况 47 条元数据只覆盖 12 表（F2-1/2/3/14/38/40/41/44/47/48/62/64）；守卫现扫证实其余 52 表里 30 表页面闭包
有共享引擎真实计算（明细表 calcSubtotal 族 / 截止 calcSubtotal / 检查 parseNum+calcSubtotal / 分析
calcChangeRate 族 / 估值同引擎兄弟表全符号 / Special 各自 *Formulas / 附注 useF2Disclosure* 披露小计净值），
只是 @formula 标签从未搬上。另有 20 表真无计算（程序表/问卷/计划/清单/访谈登记等，registry 20 键）。

## 需求

### R1 搬标签范围（PENDING_TAG_MIGRATION 30 键逐组）

1. **通用明细组 4 键**（F2-4/6/8/9，与 F2-3 共用 F2DetailSheet + useF2DetailSheet 计算）：
   标签加在 `useF2DetailSheet.ts` 或共享计算层，`@sheet` 各挂各表；判定 F2-3 条目能否泛化
   （同引擎同算法族按表拆 id 或共用 id 多 sheet，二选一并写明理由）。
2. **专用明细组 6 键**（F2-5/7/10/11/12/13）：各自 Sheet composable（useF2DetailTurnover /
   useF2DetailOutsourced / useF2DevProductSheet / useF2DevCostSheet / useF2ContractPerfSheet /
   useF2BioAssetSheet）——标签加在各自 composable 的计算函数上。
3. **截止测试组 4 键**（F2-29/30/31/32）：`useF2CutoffSheet.ts` calcSubtotal 汇总 + isCutoffCorrect /
   isCutoffCrossPeriod（主引擎已有 e1 型截止判定，核对口径后决定登记几条）。
4. **分析组 3 键**（F2-18/19/20）：useF2OverallAnalysis / useF2ProductionSales / useF2CostComparison。
5. **检查组 3 键**（F2-33/34/35）：useF2InspectionCheckFormulas / useF2SubcontractCheck。
6. **估值组 5 键**（F2-39/42/43/49/52）：与已搬兄弟表（F2-38/40/41/44/47/48）同引擎同算法族——
   F2-39 与 F2-38 的标签同构（同 useF2ValuationTestFormulas 全符号）；F2-42/43 同 F2-41/44 矩阵型。
7. **Special 组 5 键**（F2-55/56/57/58/61）：各自 *Formulas composable。
8. **附注两版 2 键**（附注上市/附注国企）：useF2DisclosureListed / useF2DisclosureSoe——
   披露小计/净值/审定数；判定与披露同步链路（note_section_map）的关系，避免双轨。

### R2 硬约束

1. **F2-64 特例**：自有公式层 `useF2UnitConsumptionFormulas.ts` 已有 4 条标签（f2-64.*，在册）但该文件
   **不在三引擎扫描范围**（scan_globs 覆盖 `useF2[A-Za-z]*.ts` 会扫到它——守卫反证伪测不到是因为它不 import
   三引擎，而是自带 enrich* 函数）。搬标签批顺带核实这 4 条的 @owner/@symbol 指向完整性，不动其余。
2. **gen --check 单向覆盖**：搬标签后 `gen_formula_meta.py --write` 重生成 f2.json，`--check` 必绿
   （scan_globs 已含全部相关目录，无须扩）。
3. **守卫联动**：每搬一组 → f2.json 条目生成 → 该组键从 F2 守卫 `PENDING_TAG_MIGRATION` 移出
   （骨架 `sheet_coverage_problems` 会点名「待搬表已有条目」滞留，天然防漏）。
4. **PIN 豁免过渡**：新条目照 F-3 批先例 pin_min=0.0 + 逐条豁免注明理由，PIN 钉实留后续批次。
5. **宁缺勿造**：闭包命中≠全部该搬。逐条判定「计算是否真派生数值」——纯序列化/清洗（serializeRows/
   deserializeRows/parseNum）不搬；无页面聚合的登记页不搬（留在 pending 或无计算，以现扫为准）。
6. 行数上限：`wp_formula.py` / `subject_guard_registry.py` 白名单不抬（F2 守卫文件独立不进白名单）。

### R3 不做（明确排除）

- 不做 F2 值绑定/勾稽/门禁（F 循环 spec `f-cycle-formula-second-tier-closure` 已裁决 F2~F5 绑定 0
  属真库无明细行宁缺勿造、F2 勾稽无候选不做——除非搬标签过程中发现真实数据链，另行报告）。
- 不动 F2 页签清单 `f2FormulaSheets.ts`（64 键已与四宿主一致，守卫钉住）。
- 不做 E1-26（现金流交易分析，E1 守卫已注明「逐笔登记无聚合」，如后续推翻另行处理）。
- 不动其他科目的 pending（F2 是唯一第四态科目，其余 81 科三态覆盖完备）。

## 验收

1. `PENDING_TAG_MIGRATION` 逐键处置记录（搬 / 维持 pending + 理由 / 改判无计算）入库 tasks.md；
   全部搬完时 F2 守卫该字典清空或仅剩有理由的维持项。
2. f2.json 条目数 47 → 预期 ~90+（以现扫为准），`gen --check` exit 0。
3. F2 守卫全绿（含标准套件 + 本地 2 条补充用例）；骨架自测 15p 不回归。
4. formula_management 全目录回归对 ef6011177 基线差集新增红 0。
5. 提交只挑本 spec 文件（前端标签 ts + f2.json + F2 守卫 + 三件套）；推送经 push_version。
