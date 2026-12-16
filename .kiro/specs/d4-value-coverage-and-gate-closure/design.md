# D4 公式管理比照 D1 差距修复（设计）

## 0. 现状事实（2026-12-16 现扫）

- `d4_value_bindings.py`：BINDINGS 30 / CHECK_BINDINGS 4 / REALTIME 42（含并发会话未提交的 D4-4 借贷平衡批：+4 Binding、REALTIME −1）
- `d4_extra_checks.py` 192 行：4 条勾稽（tb_6001 / tb_6051 / main-cross / other-cross），全 warn=False，`subject_checks(entries, tb_rows)` 已是 check_producer
- `checklist_value_sources.py` 741 行（HEAD 808−并发删 73）/ 上限 800；`checklist_aggregates.py` 736 行
- 门禁：`_d1_checks.py`（spec d1-checks-consistency-gate 模式样板）；旧 `check_d4_revenue_reconciliation`（_impl.py:674）读 parsed_data 键 revenue_total / main_revenue / contract_liability_ending 等，全仓无写入方 ⇒ 恒 not_executed
- 仪表盘 `_infer_cycle_from_check` 已有 `d1` 前缀特判；D4 中文名按 `d4` 前缀走 CYCLES 循环需复核（"D" 不在 CYCLES 里则落 GENERAL）

## 1. 分组实施（R1，按批推进）

批 A「明细/审定链」（9 条）：
- d4-1.audited-amount / d4-2.audited-with-adj / d4-3.audited-with-adj：逐行审定值绑定 EACH_ROW（行键 D4-1-rows / D4-2-rows / D4-3-rows），后端复用 `d4_adjudication.aggregates_from_remarks` 同式；行级写入方新建伴生 `d4_row_values.py`（不进 checklist_value_sources 主文件）
- d4-1.grand-total-row / d4-1.change-rate / d4-2.change-rate / d4-3.proportion：聚合行 AGGREGATE_ROW（分母 0 → 不记，宁缺勿造）
- d4-1.difference-row、d4-1.adjustment-totals-check：勾稽伴生（见批 D）

批 B「分析表」（10 条）：
- d4-7.margin-months / d4-8.gross-margin / d4-9.customer-proportion / d4-10.total-amount / d4-10.amount-ratio / d4-33.gross-margin-rate：读 D4-7-monthly / D4-8-products / D4-9-data / D4-10-data / D4-33-data 落库 JSON 复算（权威函数名与字段以 d4.json @source 标签为准，实施时逐个核对）
- d4-10.total-amount 有 totalAmountManualOverride 门：override=true 取存值，false 按 D4-2-rows 复算（与前端 resolvePresetOrOverride 同口径）
- d4-9.concentration-warning、d4-10.price-abnormal、d4-11.price-abnormal：阈值型 ⇒ 勾稽伴生（批 D）
- d4-11.import-products：B 档保留

批 C「检查表 + 附注」（19 条）：
- 检查表：d4-12.coverage-rate（分母复用 `_d4_revenue_audited`）/ d4-15.consistency-rate / d4-16.change-amount / d4-21.price-diff-rate / d4-21.related-proportion / d4-23.revenue-invoice-diff / d4-29.related-count / d4-29.completion-rate / d4-30.interview-count / d4-31.risk-findings / d4-32.anomaly-count / d4-34.change-amount / d4-35.anomaly-rate / d4-35.coverage-rate / d4-36.is-cross-period-forward
- 附注：note.revenue-disclosure / note.cost-from-tb（读 D4-disc-*-tb-balances 分项键，分项缺失不记）/ note.report-reconcile（勾稽伴生）
- d4-17/18.is-cross-period-*：读 D4-17/18-rows 的 isCutoff 已落字段直接绑定（不再重算跨期，isCutoff 随行落库即权威）
- d4-23.parse-num：B 档保留

批 D「勾稽伴生扩展」：`d4_extra_checks.py` 新增 6 条（threshold/勾稽型）：
- d4-1.diff-tb（difference-row：审定合计 − TB 6001+6051）
- d4-1.aje-rje-vs-entries（adjustment-totals-check：D4-1 行上 AJE/RJE vs D4-4 分拆分录）
- d4-9.top5-concentration（前 5 客户集中度 >50% 提示）
- d4-10.customer-price-abnormal（|unitPrice−avgPrice|/avgPrice >20% 按客户归并）
- d4-11.product-price-abnormal（与定价/市价差异 >10% 按产品归并）
- note.report-reconcile（明细审定合计 − 缓存收入合计）
均 warn=False（留痕级），CHECK_BINDINGS 登记、对应 REALTIME 删条。

## 2. 门禁接入（R2）

照 `_d1_checks.py` 样板：
- 新建 `_d4_checks.py`：`_load_d4_entries`（同构）+ `_load_tb_rows`（6001/6051）+ `build_d4_check`；`D4_BLOCKING_CHECK_IDS` 白名单 = {d4.tb_6001, d4.tb_6051, d4.main-cross, d4.other-cross}（4 条全是金额硬勾稽、左−右同向，全入白名单）
- `_impl.py` 尾部新方法 `check_d4_receivable…`→ 实名 `check_d4_revenue_hub_checks`（与旧方法区分），分支 id 用 `d4_hub_reconciliation.nodata` / `.exception`
- `_branches.py` 登记 2 分支；旧 `d4_revenue_reconciliation.1~8` 8 分支 + 旧方法 + `_d4_checks.py` 旧 mixin 引用一并删（僵尸退役）
- 仪表盘 `_infer_cycle_from_check`：`d4` 开头中文检查名（「D4 营业收入勾稽:…」）补前缀特判归 D（照 d1 先例）

## 3. 宁缺勿造例外点（守卫点名）

| 键 | 行为 |
|---|---|
| D4-17/18-cutoff-date | 缺键 ⇒ crossPeriodDays 整表不记（d4-formula-second-tier 已定，不回退） |
| D4-21-revenue-audited | 缺键 ⇒ related-proportion 不记（不复制前端记 0） |
| D4-disc-*-tb-balances | 快照带 _refreshTime；revenue_6001/6051 或 cost_6401/6402 分项缺失 ⇒ 对应 note.* 不记 |
| CUSTOMER_FIELDS 31 字段 | 后端常量与前端逐名守卫；漂移即红 |

## 4. 风险与并发注意

- `d4_value_bindings.py` / `checklist_aggregates.py` / `d4.txt` 夹具已有并发未提交改动（D4-4 批）：本 spec 直接在其上叠加，提交时整文件挑入（内容已含并发批，属同域演进）；若提交前并发批被其会话先行提交则自然消解
- `checklist_value_sources.py` 行数：写入方一律走新伴生 `d4_row_values.py`（批 A/C 的行级与检查表聚合），主文件只留 import 接线，预算不动
- 前端不动 ⇒ 无 vitest 基线影响；parity 守卫（d4.json ↔ 前端标签）不新增条目则不需重生成

## 5. 提交清单（预估）

后端：d4_value_bindings.py / d4_extra_checks.py / 新增 d4_row_values.py / checklist_value_sources.py（接线）/ checklist_aggregates.py（复用工具如需）/ consistency_gate：_d4_checks.py / _impl.py / _branches.py / dashboard_aggregator_service.py；formula_subjects.py（如需）；守卫：test_d4_extra_checks.py 扩 + 新 test_d4_row_values.py + parity/rollout 同步；夹具 d4.txt 重扫；spec 三件套 + INDEX。
## 6. 实施修正（2026-12-16 实读前端权威后，实施时按本节为准）

逐条实读 D4 页签 persistAll 与计算权威后，对 §1 草稿做以下修正：

1. **D4-1 系列不做行级绑定**：审定表行主体是 computed 派生行（`xsheet-*`，从不落 D4-1-rows；落库的只有手工行 + per-field AJE/RJE）。改为：
   - `d4-1.grand-total-row`：勾稽伴生 `d4-1-grand-total`（grandTotalRow.currentAudited vs main-total + other-total + D4-1 手工行 RJE 合计，D4-4 借贷平衡时差额应为 0）
   - `d4-1.difference-row`：勾稽伴生 `d4-1-diff-tb`（同上审定合计 − TB 6001+6051，同 tb_6001 判例）
   - `d4-1.adjustment-totals-check`：勾稽伴生 `d4-1-adj-vs-entries`（D4-1 手工行 Aje/Rje 逐行合计 vs D4-4 按 6001/6051 分拆的 贷−借，判据抄前端 adjustmentTotals：category/entryType==='AJE' 否则 RJE）
   - `d4-1.audited-amount` / `d4-1.change-rate`：保留 REALTIME，理由改为「审定表行是页面按明细聚合派生的，落库的只有手工行与调整列；合计核对见勾稽 d4-1-grand-total」——**这是硬理由不是缺口**（行不落库、派生逻辑页面权威）
2. **D4-17/18.is-cross-period-***：不重算跨期判定，逐行直读已落库的 `isCutoff` 布尔绑定（EACH_ROW）；截止日缺失不影响（isCutoff 随行落库即权威）。
3. **D4-10.total-amount**：不做值绑定（页面 persist 的 totalAmount 是「值本身」不是派生值，记值来源属重复登记）⇒ 保留 REALTIME，理由改为「本表保存的就是取数结果本身（手工覆盖或从 D4-2 带入），见 D4-10-data」。
4. **D4-9/10/11 分析表与检查表全部走聚合行**（`_aggregate`），键形如 `D4-9-data:_aggregate:amountRatio:{rowId}` 不现实 ⇒ 统一形态：逐行占比类记 `{item}:_aggregate:{field}:{rowId}`（rowId 用行内稳定键：customer/product/month/rowId 字段，缺行键时按序号）——实施时以「键可重建、可 prune」为准。
5. **D4-31.risk-findings**：红旗是文字清单不是数值 ⇒ 不做值绑定，保留 REALTIME，理由改平实（人工认定后推 A13 的留痕，数值化无意义）。**d4-31 从 A 档改 B 档**。
6. **D4-35 覆盖率分母**是页面自填 periodAmount（已落库）⇒ 可转正，无 TB 依赖（与 ROI 表判断一致）。
7. **D4-12 覆盖率**分母复用 `checklist_aggregates._d4_revenue_audited`，分子 ΣcontractAmount 读 D4-12-contracts-v2；coverageRate = min(分子/分母×100,100)，分母 ≤0 记 0（页面口径）——**注意页面分母 ≤0 记 0 而非不记，从页面口径**。
8. 行数预算：全部聚合器进新伴生 `d4_row_values.py`；`checklist_value_sources.records()` D4 分支一行接线 + prune 前缀补条目。