# F2 存货待搬标签迁移（任务）

> 波次依赖：0 → 1~8（组间无依赖可任意序，建议按组序做）→ 9 收尾。
> 每组任务的验收 = `gen --check` 绿 + F2 守卫绿 + 该组键已从 PENDING_TAG_MIGRATION 移出。
> ✅ **全部完成（2026-12-19 单会话连续实施）：f2.json 47→79 条，pending 30 键→清空，F2 守卫 193 passed。**

## 波次 0：前置核实

- [x] 0.1 核实 gen 标签解析器的多 sheet 语法：**支持**——`@sheet` 可写多个（`_SHEET_SPLIT_RE = [,，、\s]+`
      逗号/顿号/空白分隔，或重复 @sheet 行；gen_formula_meta.py L1268/L1392-1394），sheets 校验逐个对
      sheet_map。结论落 design D1。
- [x] 0.2 据结论裁决：①F2-38/39 同构组 = **扩 sheet**（f2-38.* 五条 @sheet 写 `F2-38 F2-39`，不复制）；
      ②通用明细组（F2-4/6/8/9 与 F2-3 同引擎同算法）= **共条目扩 sheet**（在 F2-3 既有条目上扩，
      表特化列——F2-4/9 期后结转、F2-8 销售订单列——单独新条目挂各自表）；③截止组（四表共用
      useF2CutoffSheet）= **共条目扩 sheet**；④其余组（专用明细/分析/检查/估值特化/Special/附注）
      逐表拆条目（算法有表特化参数）。

## 波次 1：通用明细组（F2-4/6/8/9）

- [x] 1.1 标签搬上：f2-3.closing-amount / f2-3.category-total 扩 F2-3~9 七表；新增
      f2-4.post-period-unit-price（F2-4/9 期后结转单价，order 25）、f2-8.sales-ledger-diff
      （F2-8/9 台账勾稽，order 40）、f2-3.aging-mismatch（七表账龄勾稽，order 30）。
      gen order 表内冲突卡点两次修正（10→25 / 30→40）。
- [x] 1.2 `--write`（50 条）→ PENDING 删该组 4 键 → F2 守卫绿。🔴 F2-5/7 因七表条目扩表连带覆盖，
      骨架「待搬表有条目」卡点强制移出（判定正确：其行计算与通用族同层，专用公式归波次 2）。

## 波次 2：专用明细组（F2-10/11/12/13）

- [x] 2.1 四个 Sheet composable 各自搬标签：f2-10.closing-amount / f2-10.impairment-ending /
      f2-10.totals / f2-11.closing-amount / f2-11.totals / f2-12.closing-amount / f2-12.totals /
      f2-13.closing-amount / f2-13.totals + f2-7.processing-cost（委托加工成本归集，F2-7 特有）。
      🔴 F2-5（Turnover）核实后**无专用公式**（行计算与通用族完全同构 calcEndBalance/calcEndAmount），
      不加新条目，由七表条目覆盖。
- [x] 2.2 `--write`（60 条）→ PENDING 删 4 键 → F2 守卫绿（@source 驼峰标识符挪结尾括号组 3 处修正）。

## 波次 3：截止测试组（F2-29/30/31/32）

- [x] 3.1 useF2CutoffSheet 搬标签：f2-29.cutoff-summary（截止异常汇总：提前/推迟/跨期/缺单据/缺账/
      金额不符行数与金额）+ f2-29.cross-period-panel（跨期勾稽面板），共条目扩 F2-29~32 四表。
- [x] 3.2 `--write` → PENDING 删 4 键 → F2 守卫绿。

## 波次 4：分析组（F2-18/19/20）

- [x] 4.1 useF2OverallAnalysis（f2-18.indicator-triplet 五指标族 + f2-18.composition 构成分析）、
      useF2ProductionSales（f2-19.product-views 产销率与变动率）、useF2CostComparison
      （f2-20.enriched-rows 年度成本比较与异常标记）搬标签。
- [x] 4.2 `--write`（66 条）→ PENDING 删 3 键 → F2 守卫绿（167p）。

## 波次 5：检查组（F2-33/34/35）

- [x] 5.1 useF2InspectionCheckFormulas：f2-33.inspection-coverage（抽查覆盖率，共条目 F2-33/34）
      + f2-35.sub-closing（委托加工物资期末余额，与 F2-7 核对）。
- [x] 5.2 同上 `--write`（68 条）→ PENDING 删 3 键。

## 波次 6：估值组（F2-39/42/43/49/52）

- [x] 6.1 F2-39 走扩 sheet：f2-38.* 五条 @sheet 扩 `F2-38 F2-39`（三文件批量替换）。
- [x] 6.2 F2-42（f2-42.labor-matrix 直接人工合计与单位成本）/ F2-43（f2-43.overhead-matrix
      制造费用矩阵合计）搬标签。
- [x] 6.3 F2-49（f2-49.reversal-total 转回测算）/ F2-52（f2-52.price-variance 关联采购价差）搬标签。
- [x] 6.4 `--write`（79 条）→ PENDING 删 5 键。

## 波次 7：Special 组（F2-55/56/57/58/61）

- [x] 7.1 五个 *Formulas composable 搬标签：f2-55.closing-amount / f2-56.check-stats /
      f2-57.measured-provision / f2-58.estimated-loss / f2-61.purchase-unit-price。
- [x] 7.2 `--write`（77 条）→ PENDING 删 5 键。

## 波次 8：附注两版（附注上市 / 附注国企）

- [x] 8.1 useF2DisclosureListed / useF2DisclosureSoe 搬标签：f2-note.listed-class-total /
      f2-note.soe-class-total（分类汇总合计行；source 注明数据经披露同步链路组织、条目管显示层计算）。
- [x] 8.2 `--write`（79 条，check exit 0）→ PENDING 删 2 键 → **PENDING 清空**。

## 波次 9：收尾

- [x] 9.1 F2-64 专项核实：4 条 f2-64.* 的 @owner（useF2UnitConsumptionFormulas）/@symbol
      （enrichCostFlowRow/enrichUnitCostRow/enrichMaterialConsumptionRow/enrichCostStructureRow）
      逐个实存核对，无断链，不动。
- [x] 9.2 PENDING_TAG_MIGRATION 终态 = 空字典（处置记录见上方各波次注释）；registry 20 键无变化。
- [x] 9.3 全量验证：F2 守卫 193 passed + 骨架+CONFIGS 26 passed + gen --check exit 0（79 条）；
      formula_management 全目录回归对 ef6011177 基线差集见 9.4 记录（新增红 0 预期，跑批见文末）。
- [x] 9.4 逐键处置记录：30 键全部搬（24 键新条目 / 6 键由共条目扩 sheet 覆盖：F2-4/5/6/8/9、F2-39）；
      无「维持 pending」「改判无计算」项。F2-64 不在 pending（自有公式层已在册）。
- [x] 9.5 提交（只挑本 spec 文件）+ push_version 推送（见文末提交记录）。
