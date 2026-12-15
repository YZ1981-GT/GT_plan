# 设计：检查表计算过程入值来源库

## 0. 现状锚点（2026-12-12 现读代码）

| 环节 | 位置 | 事实 |
|---|---|---|
| 记录器 API | `backend/app/services/formula_hub/value_provenance.py` | `wp_value_key(wp_id, item, row, field)` / `build_record`（失败记尝试不留假值）/ `upsert_values` / `prune_wp_values`（按前缀清旧）/ `_create_run` / `_existing` |
| 共享落库 | `d2_value_sources.save(db, …, records, triggered_by, wp_code=…)` | D3~D7 都复用它；Record = `(key, value, inputs, label, rule)` 五元组 |
| D1 样板 | `d1_value_sources.py` + `linkage_d1._save_provenance` | inputs 原子 kind ∈ WP_ROW / TB_BALANCE / ADJUSTMENT / FOUR_TABLE / HINT / manual |
| 挂钩点 | `table_linkage.HANDLERS` → `linkage_dX.link_dX()` | 统一刷新 `link_workpapers` 步骤 + `WORKPAPER_SAVED` 事件双触发；`prune_stale` 在各 linkage 里按条目清旧 |
| 检查表存储 | `checklist_responses`（`wp_id` 存 `working_paper.id`） | 行 JSON 存 `remark`；D1 检查表键见 §1 |
| 前端计算 | `useD1InterestCheck.recalcRow` 等 | **读时现算、不落库**（「不信任持久化值」是既定设计，本 spec 不动） |

## 1. 检查表键与公式口径（移植源）

> ✅ 2026-12-12 任务 1.1 已逐表**现读前端源码核实**（非快照）。路径均相对 `audit-platform/frontend/src/components/workpaper/composables/`。

### 1.1 D1 检查表

| 键（item_id） | 前端权威实现 | 公式（后端逐函数移植） |
|---|---|---|
| `D1-interest-rows`（D1-9 贴息） | `useD1InterestCheck.ts` recalcRow → `useD1FormulaEngine` | 行字段：`faceValue`/`faceRate`/`issueDate`/`maturityDate`/`maturityValue`/`discountDate`/`discountRate`/`bookedInterest`；派生：`discountDays = calcDiscountDays(maturityDate, discountDate)`、`calculatedInterest = calcDiscountInterest = faceValue×discountRate×days/365`（`useD1FormulaEngine.ts` L225，🔴 ÷365 已按 oo-writeback-template-parity R2 核实）、`difference = calcInterestDifference = calculatedInterest − bookedInterest`。合计行 `rowType='summary'`（noteType='合计'）SUM 5 列（faceValue/maturityValue/calculatedInterest/bookedInterest/difference）；序列化只存可编辑字段，派生不持久化 |
| `D1-ecl-individual-rows` / `D1-ecl-portfolio-rows`（D1-15 ECL） | `useD1EclCalc.ts`（🔴 实名，非 useD1EclCheck） | 行字段：`debtor`/`balance`/`lossRate`[0,1]/`actualProvision`/`basis`/`indexRef`（+`autoPulled?`）；计算字段**不序列化**：`shouldProvision = calculateShouldProvision = balance×lossRate`（可负）、`difference = calculateDifference(actualProvision, shouldProvision) = shouldProvision − actualProvision`（F=D−E，oo-writeback R2 后方向已按模板核实）。合计：`calculateSumRow` 逐段 + `calculateGrandTotal` 组合+单项；重要性 `checkExceedsMateriality = materiality>0 且 |totalDifference|>materiality`；`clampLossRate` 截断 [0,1]。**同页另有已持久化合计键**：`D1-ecl-total-should-provision` / `D1-ecl-total-actual-provision` / `D1-ecl-total-difference`（remark=String，只写真变值） |
| `D1-writeoff-reversal-rows` / `D1-writeoff-writeoff-rows`（D1-16 转回核销） | `useD1WriteoffCheck.ts` | ReversalRow 数值字段：`reversalAmount`(E)/`priorProvisionAmount`(F)；WriteoffRow：`writeoffAmount`(C)。合计：`sumArray`（=reduce 求和，空数组 0）；跨表核对 `readD1BadDebtChangeTotals`（d1AdjudicationModel.ts，🔴 **直接读 D1-4 行键 `D1-bd-individual-rows`/`D1-bd-portfolio-rows`**，reversal=Σ(`currentReversal`+`currentRecovery`)、writeOff=Σ`currentWriteOff`；旧键 `D1-adj-bad-debt-reversal/-writeoff` 是历史自比自缺陷已废弃）；`isReversalExceedsProvision(reversalAmount, priorProvisionAmount) = reversalAmount>0 且 >priorProvisionAmount`（逐行）；`isWriteoffExceedsProvision(writeoffTotalC, eclTotal) = eclTotal!=null 且 >0 且 writeoffTotal>eclTotal`；`reversalDiff = reversalTotalE − d14ReversalTotal`、`writeoffDiff = writeoffTotalC − d14WriteoffTotal`（对方未加载 → null）。本表合计另持久化到 `D1-writeoff-reversal-total` / `D1-writeoff-writeoff-total` |
| `D1-sampling-vouching-rows`（D1-13 抽凭） | `useD1SamplingVouching.ts` + `d1InspectionFormulas.ts`（🔴 实名，非 useD1SamplingCheck） | VouchingRow 判定字段：`existenceCheck==='未核实'` / `accuracyCheck==='金额不一致'` / `appropriatenessCheck==='不恰当'`；金额字段 `amount`（G 借方）。`checkedAmountTotal` = 三项 check 非空行的 Σamount；例外汇总 `exceptionSummary` 3 行（存在性/准确性/记录恰当性），`rate = computeExceptionRate(amount, totalChecked) = totalChecked===0 ? 0 : amount/totalChecked`；🔴 **容差非硬编码 5%**：可容忍误差率读 `D1-sampling-tolerable-rate`（默认 0.05），超标判定 `hasExceedingException = 任一 rate > tolerableErrorRate`（严格大于） |

### 1.2 D5 / D6 检查表（任务 1.1 新增行）

| 键（item_id） | 前端权威实现 | 公式（后端逐函数移植） |
|---|---|---|
| `D5-4-rows`（D5-4 公允价值测算） | `useD5FairValue.ts` recalcFairValueRow → `useD5FormulaEngine.ts` | 行字段：`category`/`itemName`/`billNo`/`faceValue`(D)/`measurementDate`(E)/`maturityDate`(F)/`discountRate`(H)/`fvHierarchy`/`remark`；派生：`remainingDays G = calcRemainingDays(measurementDate, maturityDate)`、`discountInterest I = faceValue×discountRate×G/365`（`useD5FormulaEngine.ts` L40，🔴 ÷365 核实）、`discountAmount J = calcFairValue = faceValue − I`、`fairValue K = J`。合计 `totalRow`（ΣfaceValue/ΣdiscountInterest/ΣfairValue）；跨表提示 `ociDiffMessage`：D5-4 fvTotal vs D5-2 期末审定合计（读 D5-2 行键，差异生成文案，不阻断）。同页键：`D5-4-default-rate`/`D5-4-note-explanation`/`D5-4-note-conclusion` |
| `D6-6-block1-rows` / `D6-6-block2-rows`（D6-6 检查比例） | `useD6Inspection.ts` `checkRatioSummary` computed（🔴 实名，非 useD6CrossSheet） | 🔴 **分母已按方向拆分（2026-12-12 修，快照「三方向共用期末审定合计」作废）**：本期借方分母 = `D6-2-rows` Σ`debitAmount`、本期贷方分母 = Σ`creditAmount`、期后结转分母 = Σ`endAudited`；检查金额：block1 Σ`debitAmount`（借方向）/ Σ`creditAmount`（贷方向），期后结转 = block2 Σ`creditAmount`；`ratio = 分母>0 ? check/book : 0`。前端展示阈值：0<ratio<0.5 橙色高亮（`D6TabVoucherCheck.vue` ratio-low，非数据层告警）。同页键：`D6-6-sampling-params`/`D6-6-note-explanation`/`D6-6-note-conclusion` |

### 1.3 §1 修订记录（2026-12-12 任务 1.1 现读结论）

1. **D1-15 composable 实名 `useD1EclCalc.ts`**（快照写 `useD1EclCheck` 不存在）；差异方向 `difference = shouldProvision − actualProvision` 已核实（非 E−D）。
2. **D1-13 composable 实名 `useD1SamplingVouching.ts`**（快照写 `useD1SamplingCheck` 不存在）；例外率函数在 `d1InspectionFormulas.ts`（经 `d1SharedFormulas.ts` 再导出）；**容差 5% 是默认值不是常量**，实际阈值读 `D1-sampling-tolerable-rate` 键。
3. **D1-16 跨表键更正**：D1-4 变动合计不走 `D1-adj-bad-debt-*` 键（历史自比自缺陷已修），现读 `D1-bd-individual-rows`/`D1-bd-portfolio-rows` 行数据；后端移植 CROSS_SHEET 原子应指向这两个行键。
4. **`D1-ecl-total-current` 键全仓无写入方**：`useD1WriteoffCheck` 的 `eclCurrentTotal` 读它恒 null ⇒ `isWriteoffExceedsProvision` 实际页面恒 false（同 D2-12 断链型缺陷，登记为独立观察项，不在本 spec 修复范围）；后端移植该判定时应以 `D1-ecl-total-should-provision` 为语义等价来源或如实记「不可得」。
5. **D6-6 分母口径已改**：memory/旧快照「三方向共用 D6-2 期末审定合计」已被 2026-12-12 修复取代——借/贷方向分别用 D6-2 借方/贷方发生额合计，仅期后结转用期末审定合计；后端移植必须按三分母。
6. **D5-4 ÷365 核实**：`useD5FormulaEngine.calcDiscountInterest` L40 实除 365，与 D1-9 同口径；J=D−I、K=J 恒等。
7. 各表**派生字段不持久化**（D1-9/D1-15 序列化只存可编辑字段；D5-4 反序列化后整链 recalc），后端重算口径与前端一致即天然对齐。

## 2. 后端设计

### 2.1 新模块 `formula_hub/checklist_value_sources.py`（共享，循环参数化）

不建 7 个 `dX_checklist_value_sources`——检查表来源的组记录逻辑同构（读 responses → 逐行重算 → 组
inputs），差异只在「行解析 + 公式」。结构：

```python
Record = tuple[str, float, list[dict], str, str]  # 与 d2_value_sources 同形

@dataclass(frozen=True)
class ChecklistSpec:
    wp_code: str          # "D1"
    item: str             # "D1-interest-rows"
    label: str            # "D1-9 贴息测算"
    row_label_field: str  # 行显示名字段（"label" / "bankName"…）
    compute: Callable[[Mapping[str, Any]], list[tuple[str, float, list[dict]]]]
                         # (row) -> [(field, value, inputs), …]

SPECS: dict[str, list[ChecklistSpec]] = {"D1": […], "D5": […], "D6": […]}

def records(wp_id, responses, wp_code) -> list[Record]: …
async def save(db, project_id, year, wp_id, records, triggered_by, wp_code) -> int:
    # 复用 d2_value_sources.save（identity source_id=f"wp_checklist:{wp_code}"）
```

- **inputs 原子**：`{"kind": "WP_ROW", "key": "行显示名 · 输入字段", "value": x, "source_ref": wp_value_key(wp_id, item, rowId, field)}`
  ——检查表输入全部来自本表行内字段，kind 用 `WP_ROW` 语义稍宽（同表行），label 写明「本表行内输入」；
  跨表勾稽值（如 D1-15 应计提 vs 账面）额外加 `kind: "CROSS_SHEET"` 原子指向对方键。
- **派生值 round 2 位**，与前端显示口径一致；行缺字段 / 分母 0 ⇒ 该 field 不记（宁缺勿造，不记 NaN/假值）。
- **prune**：挂进各 linkage 既有 `prune_stale` 的前缀元组（`wp:{wp_id}:{item}:`）。

### 2.2 挂钩点（只改 3 个 linkage）

| linkage | 改动 |
|---|---|
| `linkage_d1.py` | `_save_provenance` 里 `all_records` 之后追加 `checklist_value_sources.records(…,"D1")`（同一批 save + 同一 prune 前缀表追加 D1 检查表键） |
| `linkage_d5.py` | `records = parts.all_records(…) + checklist_value_sources.records(…,"D5")`；prune 前缀追加 |
| `linkage_d6.py` | 同上（"D6"） |

D2/D3/D4/D7 本轮不动（范围外 R5）。

### 2.3 失败语义

沿用 `d2_value_sources.save` 的 fail-open（来源记录失败只记日志，不影响关联写入）。

## 3. 前端

**预期零改动**：`/formula-hub/sources?wp_id=` 按 wp 域列全部键、面板按 item 分组显示（既有 `wpSourceGroups`
按 group 聚合），新键自动出现。实施时浏览器确认分组名可读（group 取键第 3 段 = 检查表条目键，如
`D1-interest-rows`；若显示不友好才加 label 映射，改动限于面板 group 显示函数）。

## 4. 测试与变异

1. **对拍夹具** `backend/tests/fixtures/checklist_value_parity_d1.json`：前端 vitest 用
   `useD1FormulaEngine` 真函数对样例行生成期望值（含 ÷365 边界：days=0 / rate=0 / 缺日期）；后端 pytest 读夹具逐值断言。
2. 单测（SQLite）：组记录（正常行 / 缺字段行 / 零分母行）+ save 落库 + prune 清旧 + 幂等。
3. **磁盘变异**（每类至少 1 组，预期打红）：改 ÷365→÷360 / 删 CROSS_SHEET 原子 / 删 prune 前缀 / 派生值不 round / 失败行记假值。
4. 回归：`tests/formula_hub/` 全目录候选 vs HEAD 基线 worktree 失败集合差集 = ∅。
5. 真库：【测试】安徽回滚事务内跑 `link_d1` + 检查键出现 + 值与页面对账，然后回滚；用户放行后正式刷新一次。

## 5. 风险

- **口径漂移**：前端改公式后端没跟 ⇒ 对拍夹具进 CI（前端 vitest 生成 + 后端消费同一份），漂移即红。
- **行结构演进**：检查表加列 ⇒ `compute` 按字段名取值天然兼容；加行 ⇒ 自动覆盖（逐行遍历）。
- **性能**：检查表行数小（几十行级），重算成本可忽略；不新增 DB 查询（responses 已在 linkage 手里）。