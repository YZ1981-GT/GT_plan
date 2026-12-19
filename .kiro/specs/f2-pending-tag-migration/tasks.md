# F2 存货待搬标签迁移（任务）

> 波次依赖：0 → 1~8（组间无依赖可任意序，建议按组序做）→ 9 收尾。
> 每组任务的验收 = `gen --check` 绿 + F2 守卫绿 + 该组键已从 PENDING_TAG_MIGRATION 移出。

## 波次 0：前置核实

- [ ] 0.1 核实 gen 标签解析器的多 sheet 语法（design D1）：读 `gen_formula_meta.py` 解析段 + 现有
      多值 `sheets` 条目（若有）确认 `@sheet` 多表写法；产出结论写本 tasks.md。
- [ ] 0.2 据结论裁决 D2 的 F2-38/39 同构路线（扩 sheet vs 复制条目）与通用明细/截止组共用条目路线。

## 波次 1：通用明细组（F2-4/6/8/9）

- [ ] 1.1 标签搬上（载体按任务 0 裁决：useF2DetailSheet 或 f2DetailSheetConfigs 注入点），
      覆盖 calcSubtotal/calcUnitPrice/calcEndAmount/calcEndBalance 四算法 × 表特化（F2-4/9 有
      hasPostPeriod 期后结转、F2-8 有 hasSalesOrderCols/hasSalesLedgerRecon——特化列单独条目）。
- [ ] 1.2 `gen_formula_meta.py --write` → F2 守卫 PENDING 删该组 4 键 → F2 守卫 + `--check` 绿。

## 波次 2：专用明细组（F2-5/7/10/11/12/13）

- [ ] 2.1 六个 Sheet composable 各自计算函数搬标签（逐表拆条目）。
- [ ] 2.2 同 1.2 联动验证。

## 波次 3：截止测试组（F2-29/30/31/32）

- [ ] 3.1 useF2CutoffSheet calcSubtotal + 主引擎 isCutoffCorrect/isCutoffCrossPeriod 搬标签
      （判定登记几条：汇总 1 条 + 截止判定 1~2 条，四表共用或逐表按任务 0 裁决）。
- [ ] 3.2 同 1.2 联动验证。

## 波次 4：分析组（F2-18/19/20）

- [ ] 4.1 useF2OverallAnalysis（周转率族）/ useF2ProductionSales（变动率）/ useF2CostComparison
      （变动率 + 阈值判定）搬标签。
- [ ] 4.2 同 1.2 联动验证。

## 波次 5：检查组（F2-33/34/35）

- [ ] 5.1 useF2InspectionCheckFormulas / useF2SubcontractCheck 搬标签（金额合计 + 数量核对）。
- [ ] 5.2 同 1.2 联动验证。

## 波次 6：估值组（F2-39/42/43/49/52）

- [ ] 6.1 F2-39 按任务 0 裁决（与 F2-38 同构：扩 sheet 或复制 7 条）。
- [ ] 6.2 F2-42/43 矩阵搬标签（照 F2-41/44 现有条目粒度）。
- [ ] 6.3 F2-49 转回测算 + F2-52 关联采购价差搬标签。
- [ ] 6.4 同 1.2 联动验证。

## 波次 7：Special 组（F2-55/56/57/58/61）

- [ ] 7.1 五个 *Formulas composable 搬标签（构成明细 / 检查金额 / 减值差异 / 亏损判定 isLossContract /
      采购价合计）。
- [ ] 7.2 同 1.2 联动验证。

## 波次 8：附注两版（附注上市 / 附注国企）

- [ ] 8.1 useF2DisclosureListed / useF2DisclosureSoe 搬标签（披露小计 / 净值 / 审定数；source 注明
      披露同步链路另管数据）。
- [ ] 8.2 同 1.2 联动验证。

## 波次 9：收尾

- [ ] 9.1 F2-64 专项核实（design D4）：4 条 f2-64.* 的 @owner/@symbol 完整性，断链照 D3 试点 C7 修。
- [ ] 9.2 PENDING_TAG_MIGRATION 终态核对：全部搬完则清空（或仅剩有理由维持项）；registry 20 键无变化。
- [ ] 9.3 全量验证：F2 守卫全绿 + 骨架 15p + gen --check exit 0 + formula_management 全目录对
      ef6011177 基线差集新增红 0。
- [ ] 9.4 逐键处置记录（搬 / 维持 + 理由）汇总入库本 tasks.md 文末。
- [ ] 9.5 提交（只挑本 spec 文件）+ push_version 推送。
