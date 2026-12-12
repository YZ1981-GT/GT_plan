# D3 / D4 接入公式管理 —— 设计

上游范式：`formula-hub-data-chain-closure` design §8.2（十一步）、§8.8（D2 审定表模型 + 来源）、§8.11（D2-2 跟随四表 + 调整带入）。本文只写 D3 / D4 与 D2 不同的地方和改动清单，不复述范式。

## 1. 现状核对（2026-12-09 现读）

| # | 现状 | 证据 |
| --- | --- | --- |
| C1 | 关联注册表只有 D1 / D2 / H1 / I1；`HANDLERS` 只有 d1 / d2；`ADJUSTMENT_LINKED` 只有 D1 / D2 | `wp_table_linkage.json`、`table_linkage.py` |
| C2 | D3-1 期末未审 = Σ D3-2「期末审定」T，页面再加审定表手工 AJE / RJE ⇒ 双计；模板 `F8 = SUMIF(…, O)`、`G8 = SUMIF(…, R)`、`H8 = SUMIF(…, S)`；期初模板 `B8~D8 = SUMIF(E / F / G)`，页面只能手工 | `useD3CrossSheet.natureAggregation`、`useD3Adjudication.buildRow`、模板 审定表D3-1 |
| C3 | D3-1 账龄区「期末未审」= Σ 期末审定账龄，再加手工调整 + 会话累加 ⇒ 双计 | `useD3Adjudication`、`agingByKey` |
| C4 | `onAdjustmentCreated` 把每条 `adjustment:created` 金额加到**每个**账龄行（借方当增加、刷新就丢） | `useD3Adjudication.onAdjustmentCreated` |
| C5 | D3-2 核对行把期末试算数（`D3-adj-trial-balance-amount` = TB('2203','期末余额')）减到期初 / 期末余额 / 期末未审各列 | `useD3Detail.verificationRow` |
| C6 | D3 持久化自建直连 `api.put`，无 CAS、无 `reloadItems`、无冲突态 | `useD3FormData` |
| C7 | D3「从余额表导入」只写期初、不写借贷发生 ⇒ 导入行与四表不一致、无种子记录 ⇒ 永远按手工、刷新不跟随 | `_d3_import_export.d3_import_aux_balance` |
| C8 | D4-1 主营派生行期末未审 = Σ(月份) + 审计调整 = D4-2 P（审定），上期 = Q + R；再加 D4-1 行 AJE ⇒ 双计；模板 D4-2 `N = SUM(月)`、`P = N + O` | `useD4Adjudication.mainRevenueByProduct / buildCrossSheetRow` |
| C9 | D4-1 其他业务派生行同样取 D4-3「未审 + 调整」 | `otherRevenueByItem` |
| C10 | D4 附注主表规则 `fields = [end_amount, prior_amount]`；表头「收入 / 成本」分组表认不出唯一金额列 ⇒ 安徽 八、64 四列全空（真库现查） | `note_writer.legacy_value_keys`、`notes_64` 探针 |
| C11 | `useD4Disclosure.refreshFromTb` 读 `productName / name / priorAudited`，真实字段是 `product / item / priorUnadjusted + priorAdjustment` | `useD4Disclosure.ts` |
| C12 | D3 / D4 页面没有后台更新提示 | 宿主无 `useLinkagePushNotice` |
| C13 | 2203 辅助余额 654 户，期末合计 21,183,245.14 = 试算表未审；其中「其他」一户期初存成正数而方向为借（v2 约定应为负），Σ期初 24,203,806.12 ≠ 试算表年初 1,933,902.70（差 = 2 × 11,134,951.71） | `tb_aux_balance` 现查 |
| C14 | 6001 序时账贷方按叶子科目（产品）合计 895,804,876.83 = 试算表 6001；借方等额（结转） | `tb_ledger` 现查 |

C13 是四表导入的符号缺陷（共享归集 `aggregate_aux_by_name_ex` 不看方向列，D2 / F1 / K1 同受影响），不在本 spec 修；D3 来源记录与附注按「明细与试算表不一致」点名并改取试算表。

## 2. 共用件（D2 抽出，行为不变）

| 新模块 | 内容 | D2 处置 |
| --- | --- | --- |
| `formula_hub/detail_seed.py` | `SeedSpec(detail_item, meta_item, name_field, four_fields, entry_attrs, empty_row, recalc, subject_label)` + `plan / read_meta / report_text / seed_detail` | `d2_detail_seed` 改成薄壳（函数名 / 签名不变，D2 测试零改动） |
| `formula_hub/detail_bringin.py` | `BringinSpec(detail_item, ledger_item, name_field, field_by_type, aging_field, class_field, class_dim, class_allowed, sign, new_row, recalc, amount_fields, label, guess_hint)` + `plan` | `d2_adjustment_bringin.plan` 改成调用通用件 |
| `d2_value_sources.save(…, wp_code="D2")` | 加 `wp_code` 参数 | 默认值保持 D2 |
| `linkage_d1.read_field_with_fallback(…, prefix=ADJ_PREFIX)` | 加 `prefix` 参数 | 默认值保持 D1 |

## 3. D3

### 3.1 审定表模型（前端 `d3AdjudicationModel.ts` = 唯一实现，后端 `d3_adjudication.py` 移植，夹具 `d3_adjudication_parity.json`）

明细行字段：`nature`、E `priorUnadjusted`、F `priorAdjustment`、G `priorReclass`、Q `endUnadjusted`、R `endAje`、S `endRje`、T `endAudited`、`agingPrior{段}`、`agingAudited{段}`。

- **按性质**（四类固定行，枚举 `D3_NATURE_CATEGORIES`）：
  - 明细有行 ⇒ 期初 未审 / 调整 / 重分类 = SUMIF(E / F / G)；期末 调整 / 重分类 = SUMIF(R / S)；期末未审派生值 = SUMIF(Q)。
  - 明细没有行 ⇒ 全部取审定表手工格 `D3-adj-nature-{rowKey}-{field}`。
  - 期末未审保留逐格四态（OO 覆盖的格 S2 / S4 显示覆盖值，`resolvePerCellDerivedState`），其余格不走四态。
- **按账龄**（项目账龄配置段，旧 rowKey 映射不变）：
  - 期末审定派生值 = Σ 期末审定账龄[段]；期末调整 / 重分类 = 审定表手工格（默认 0，仅作拆分说明）；期末未审派生值 = 审定派生 − 调整 − 重分类（四态同上）。
  - 期初：明细有行 ⇒ 期初审定 = Σ 期初审定账龄[段]、期初未审 = 期初审定 − 手工期初调整 − 手工期初重分类；明细没有行 ⇒ 全手工。
  - 不再有会话级事件累加。
- **完整性**（`gap_reason`）：明细没有行；有明细行款项性质不在四类（金额不进任何性质行）。账龄段之和 ≠ 期末审定合计只作提示（附注账龄分行不可靠，合计不受影响）。
- **试算核对**：账龄合计期末审定 − 试算表锚点（模板 E23 / I23）；性质合计 − 账龄合计交叉核对。

### 3.2 后端关联 `linkage_d3.link_d3`

顺序同 `link_d2`：读快照 → 跟随四表 → 已审批调整带入 → CAS 写 → 模型 → 来源记录 → 清旧来源。

- **跟随四表** `d3_detail_seed`（`SeedSpec`）：`aggregate_d_cycle_aux(…, "D3")`；四表列 `priorUnadjusted / debit / credit` ← `opening / debit / credit`；新增行 = `useD3Detail.createEmptyRow` 形状（账龄全 0、性质空）；改了四表列按 `recalcRowFormulas` 重算 H / O / Q / T（O = E + N − M）；种子记录 `D3-seed-meta`。门控同 D2（主开关 ∧ 子开关）。
- **调整带入** `d3_adjustment_bringin`（`BringinSpec`）：前缀 `2203`；`sign = -1`（净额 = Σ贷 − Σ借）；`aje → endAje`、`rje → endRje`；账龄段 ⇒ `agingAudited.{段}`；插行的款项性质取 `category` 维度（不在四类则留空并提示）；台账 `D3-adj-central-applied`。
- **来源** `d3_value_sources`：D3-2 合计（期末未审 / 期初未审）← 试算表 2203（一致时）或明细录入并点名差额；各性质 SUMIF 列出金额最大的明细行；账龄各段；D3-1 各格（`wp:{wp}:D3-adj:{nature|aging}-{rowKey}:{prior|current}-{unadj|aje|rje|aud}`）与合计。
- `_d3_import_export.d3_import_aux_balance` 补写借 / 贷发生（与 D2 端点一致），导入行与四表一致后自动跟随。

### 3.3 附注主表 `d3_note_main`

- 规则 `D3.note.main` 不变；`tier_a.note_rows` / `entry_warnings` 加 D3 分支（与 D2 同形）。
- 模型完整且性质合计审定 = 试算表（期初 / 期末各自比）⇒ 合计行写 D3-1 性质合计审定，来源 `wp-item:D3-adj:nature-total:{prior|current}-aud`；否则写试算表 2203 并 `HINT` 原因。
- 账龄 / 性质分行不由推送写（底稿披露表同步）。

### 3.4 前端

- `useD3FormData` 改用 `useChecklistPersistence`（保留返回形状 `allResponses / saveImmediate / saveBatch / debouncedSave / flushPendingSave`，新增 `reloadItems / cancelPendingSave / conflictItems`）。
- `useD3Adjudication` 改读模型；删 `eventAje/RjeAccum`、`adjustment:created` 监听、`onAdjustmentCreated` 导出（宿主同步删）。
- `useD3CrossSheet.adjustmentTotals`（零消费方）删除；`natureAggregation / agingByKey` 改由模型派生（披露表同口径）。
- `useD3Detail.verificationRow` 只给期末审定列差额，其余列空。
- 宿主 `GtD3PrepaidAccounts.vue` 接 `useLinkagePushNotice`（前缀 `D3-`）+ `:key=epoch`。

## 4. D4

### 4.1 审定表模型（前端 `d4AdjudicationModel.ts`，后端 `d4_adjudication.py`，夹具 `d4_adjudication_parity.json`）

- 主营派生行（按 D4-2 `product` 归并）：期末未审派生 = Σ N（月份之和），期末审计调整 = Σ O（只读，来自 D4-2），上期未审派生 = Σ Q，上期审计调整 = Σ R；重分类（本期 / 上期）= D4-1 行格（手工）。
- 其他业务派生行（按 D4-3 `item` 归并）：期末未审派生 = Σ currentUnadjusted，期末审计调整 = Σ currentAdjustment，上期同理；重分类手工。
- 期末 / 上期未审保留四态（stored = 行对象优先、缺则 `D4-1-{rowId}-{field}`；snap = `derivedSnapshot` 优先、缺则 `-snap`），与现 `_readStoredAmount / _readSnapAmount` 同。
- 手工行（`source !== 'tb'` 且不与派生行同名）原样读各格。
- 完整性：两张明细都没有行；有明细行没填产品 / 项目（归并到「未命名」）。
- 页面的 `crossValidation`（D4-1 小计 vs D4-2 合计）改按同口径（N + O）。

### 4.2 后端关联 `linkage_d4.link_d4`

- **跟随序时账** `d4_detail_seed`：调用既有 resolver `_resolve_d4_ledger_monthly_by_product`（6001 贷方、按叶子科目名 × 月）；按产品名逐行合并，规则同 `SeedSpec`（四表列 = 12 个月；种子记录 `D4-2-seed-meta` = `{产品: [12 个月]}`）；新增行 = `useD4RevenueDetail.createEmptyRow` 形状。不写上期（上年序时账不在本年数据集）。
- **调整带入** `d4_adjustment_bringin`：`6001` ⇒ D4-2 `auditAdjustment`（行名字段 `product`），`6051` ⇒ D4-3 `currentAdjustment`（行名字段 `item`）；维度 `category`（收入类别）⇒ 行名，无维度按科目名 / 摘要唯一命中；`sign = -1`；只带 AJE，RJE 报「D4-2 / D4-3 没有重分类调整列，请在 D4-1 录入」并不带入；台账 `D4-2-adj-central-applied` / `D4-3-adj-central-applied`。登记表 `adjustment_detail_dims.json` 的 6001 / 6051「收入类别」补 `wp_rows` 来源（D4-2 `product` / D4-3 `item`）。
- **来源** `d4_value_sources`：D4-2 / D4-3 合计 ← 序时账 / 试算表 6001 / 6051；D4-1 派生行与小计。

### 4.3 附注主表 `d4_note_main`

- 规则 `D4.note.main` 的 `fields` 改为 `[end_revenue, end_cost, prior_revenue, prior_cost]`；`formula_text` 改成实际口径。
- `note_writer.legacy_value_keys`：表头认不出、而表的 `columns` 带了登记在 `NOTE_FIELDS` 的键（模板生成的 `end_revenue` 等）时，按 `columns` 键认列（只补认不出的列，不改已认出的）。
- Tier A D4 binding 取试算表时另带成本科目 `6401 / 6402`（`_NOTE_EXTRA_CODES`），锚点公式不变。
- 行：主营业务 = 6001 收入 / 6401 成本，其他业务 = 6051 / 6402，合计 = 两行之和；本期取本期发生额，上期取上年试算表发生额（`opening_value`）。收入列：模型完整且小计审定 = 试算表 ⇒ 写 D4-1 小计、来源指 D4-1；否则写试算表并 `HINT`。成本列恒取试算表。

### 4.4 前端

- `useD4Adjudication` 派生行金额改读模型（N / O / Q / R），派生行 AJE 只读；`crossValidation` 同口径。
- `useD4Disclosure.refreshFromTb` 改读 `product / item` 与未审 + 调整。
- 宿主 `GtD4OperatingRevenue.vue` 接 `useLinkagePushNotice`（前缀 `D4-`；`useD4FormData` 已有 CAS，补 `reloadItems / cancel / conflictItems` 出口）。

## 5. 不做（登记）

- 四表辅助余额期初方向符号（C13）：属四表导入 / 共享归集，影响 D2 / F1 / K1 等，另立 spec。
- D4-2 上期按产品：上年序时账不在本年数据集；上期保持手工，D4-1 上期缺数时附注上期取上年试算表。
- D3-3~D3-7、D4-5 起各检查 / 分析表：人工程序记录，无公式来源。

## 6. 验证计划

1. 后端：模型对拍夹具（前后端同一份）、seed / bringin 纯函数、link_d3 / link_d4（SQLite 夹具，`GT_REQUIRE_PG` 不设）、note_main、`legacy_value_keys` columns 兜底、D2 既有测试零改动全绿。
2. 前端：模型 spec、`useD3Adjudication` / `useD4Adjudication` 既有 spec 按新口径改断言、宿主提示接线。
3. 变异：每处生产修复摘掉 ⇒ RED（磁盘变异，逐字节还原）。
4. HEAD 基线 worktree 比失败集合。
5. 真库（安徽，先备份 `tmp_d3d4/snap_before.json`）：统一刷新 → D3-2 654 户 / D4-2 7 个产品、附注 八、38 合计、八、64 四列、来源可追 → 逐值复原。
6. 浏览器：D3 / D4 页面无控制台错误，后台更新提示可载入。

## 7. 实施记录（2026-12-10）

### 7.1 与设计的偏离 / 补充

- **附注子表认列**（§4.3 补）：安徽 八、64 是底稿披露表同步过的子表（`sub_table_data`，行键 `endRevenue` / `endCost`…），不是模板旧格式。规则字段 `end_revenue` 认不到子表键 ⇒ 原来写成编辑器不显示的残留键、推送报「写入」而附注仍空。`note_template_columns.sub_table_template_keys`：按模板同名表的「分组 + 列名」唯一对上子表列才认，认不出记 None（跳过并说明，不写残留键）。
- **辅助余额期初符号**（原 §5 登记为 C13 不做，改为修复）：真库 2203 有 1 户（「其他」，归集 2 行）借方期初存成正数，明细按「期初 + 贷 − 借」重算后整表期末多 22,269,903.42。`d_aux_import.reconcile_opening_sign`：原值对不上「期初 ± 发生 = 期末」两式、取反能对上才改，并在跟随报告里点名。放在 D 循环共享归集入口 `aggregate_d_cycle_aux`，D2 / D3 / D5~D7 的导入与跟随同一口径；安徽 D2 / D5~D7 现算 0 户更正。四表导入本身的存法（绝对值 + 方向）仍未改，属导入层。
- **页面提示**：只补写了四表种子记录 `*-seed-meta`（页面不显示）时不发「后台已更新」（浏览器实测：打开 D4 页自动保存触发关联、只写 `D4-2-seed-meta`，页面提示「1 项」）。
- **D4 附注告警**：明细不含重分类调整，有重分类调整时差额即重分类金额，告警里写明。
- **推送棘轮**：`test_formula_push_note_skip_pg` 类别 A 6 → 8（D4 改四字段后，6051 = 0、附注没有「其他业务」行的 4 格如实跳过）；全项目 dry-run 与 HEAD 逐项对比只有 D4 规则的项变化。

### 7.2 验证

- 后端：formula_hub + d_cycle_extraction 2120 passed；D3 / D4 / 附注写入 / 推送批次相关全绿；真库 pg 守卫（skip 棘轮、K1+D4 canary、engine、子表读者）9 passed。
- 前端：d3 / d4 / 提示相关 187 文件 1808 用例；`d4SingleSheetCanaryHost` 因宿主模板首个 `</template>` 位置变了而红 ⇒ 提示条去掉 `<template #default>` 包裹（两宿主）后绿。单区域 vue-tsc 与 HEAD 比新增 0。离屏执行器已重建。
- 变异 13 条全 RED（D3 / D4 两侧模型、带入符号、`_HUB_NOTE_MAIN`、模板列键兜底、成本科目、字段名、D4-4 方向、导入借贷、核对行、冲突提示）。
- 真库（安徽，单事务、结束回滚）：D3-2 跟随 654 户，期末审定合计 21,183,245.14 = 试算表、期初 1,933,902.70 = 试算表；款项性质全空 ⇒ 八、38 按试算表列示并告警。D4-2 7 个产品与序时账一致（unchanged），八、64 主营收入 / 成本 895,804,876.83 / 810,247,087.22 已在附注（推送 unchanged）。调整分录：AJE 2203 / 6001、AJE 6051 新项目、RJE 2203 新客户、RJE 6001→6051 四组 —— 审批后刷新 D3-2「其他」AJE −5,000 与账龄、新客户插行（性质「其他」、RJE 2,000）、D4-2 审计调整 5,000、D4-3 插行 800、RJE 6001 如实不带入并说明；再刷新 unchanged；撤回后全部冲回、插的行删掉。
- 浏览器：D4-1 审定表 7 个产品、小计 895,804,876.83；D3-1 未刷新前全 0 + 与试算表差异提示；控制台无错误。

### 7.3 已知限制

- `note_addr_id` 只按期间区分：同一行同期的收入 / 成本两格共用一个推送地址（D1 / H1 已有同类）。
- D4-2 上期按产品没有上年序时账，上期手工；本项目没有 2024 年试算表，附注上期跳过。
- D3 款项性质不推断：真库 654 户全空，D3-1 按性质表与附注 八、38 分类行要审计师在 D3-2 选性质后才有数（附注合计按试算表）。
- 试算表 `recalc_adjustments` 不带科目时，已无调整的科目调整列不清零（真库探针撤回后发现；真实撤回路径带科目，不受影响，未改）。

### 7.4 续修（2026-12-11）：分析表 / 结构表 / 导入入口

第一轮只接了审定表、明细表、附注；D3 / D4 其余子表多数只在打开页面时种一次或干脆取不到数。本轮逐表补到公式管理「刷新」里，规则统一为**逐格跟随**：格是空 / 0 且没落过种子、等于上次自动写入的值、或已经等于新值 ⇒ 跟随；否则按人工改过保留并在报告里点名（种子记录 `*-seed-meta`，页面不显示）。

- **D3-4 借贷合计**（`formula_hub/d3_analysis_totals.py`）：`D3-ana-tb-debit-total` / `-credit-total` 取试算表口径的叶子借 / 贷发生额（科目前缀走报表映射 `resolve_d_cycle_gross_prefixes`，叶子过滤防双计）；D3-2 没有行时也写（状态 skipped）。未接序时账对方科目拆分：真库 `counterpart_account` 只填了 0.2%。
- **D3 合同负债交叉核对**：SQL 原为 `LIKE '2205%'` 且不带年度（会把各年加在一起），改 `year = :year AND standard_account_code = '2205'`。`_d3_prepaid` resolver 改走 `get_active_filter`，没有上年数据返回 None（原返回 0）。
- **D4-6 指标**（`formula_hub/d4_analysis_follow.py`，渲染预填与刷新同一 `load_sources` / `compute_indicators`，删掉渲染侧自己的取数）：修 4 处取数错误 —— 坏账准备原 `LIKE '1231%'` 把其他应收款等全部坏账加进应收账款坏账率，改 1231-02；净利润原取 4103 本年利润（结账后为 0），改利润表「净利润」行；总资产原从错误模块 import `FinancialReport` 恒为 None、兜底的 BS-021 实为债权投资，改 BS-039 资产总计本期 / 上期；期初应收改本年试算表年初余额。存储只存 `{key, current, prior}`，页面按键叠到固定 12 项定义上（守卫比对后端 `INDICATOR_KEYS` 与前端 `DEFAULT_INDICATORS`）。
- **D4-7 月度**：收入 = D4-2 各月合计，成本 = 序时账 6401 借方按月，上期取上年试算表。
- **D4-9 客户结构**（`formula_hub/d4_customer_follow.py`）：前 10 客户取辅助余额 6001 `aux_type == '客户'` 的贷方（不用 `pick_aux_type`，本项目 6001 还挂着税率 / 成本中心 / 经营类往来款），合计 = 试算表 6001 收入；人工改过的行保留，人删掉的客户不补回，没人动过、跌出前 10 的行去掉；上期区默认 10 行空行。
- **D4-10 客户价格**：「从 D4-9 导入客户」原读的是 D4-2 产品名，改读 D4-9 本期客户。
- **D4-2 序时账导入**：原每次追加新行，导两次收入翻倍；改按产品名合并（`mergeLedgerMonths`，同名多行不动并点名），与后端跟随序时账同一规则。
- **D4-14 从序时账导入**：原调用不存在的 `/auto-data/?source=tb_ledger`（恒失败），改走序时账穿透 `P_ledger.entries(项目, 科目*)`，只取贷方。
- **D4-13 ERP 核对**：AI 上下文的收入原读 `D4-adj-revenue-total`（全仓没有写入方），改读审定表 `D4-1-adj-tb-6001` + `6051`。
- **D4 附注缓存**：`D4-disc-listed-tb-balances` / `D4-disc-soe-tb-balances` 由刷新写入（试算表只读数，数字变了才写）。
- **D4-28 合同负债余额**：科目常量原为 2203（预收账款），改 2205 合同负债。

验证：
- 后端相关用例与 HEAD worktree 比失败集合，新增 0（229 个文件 158 = 158；D 循环 56 个文件另跑一轮）；前端 d3 / d4 / 提示 / 离屏 190 文件 1816 用例全绿；单区域 vue-tsc 当前 6 = HEAD 6、新增 0；离屏执行器已重建。
- 真库（安徽，单事务、结束回滚）：D3-4 借 83,443,363.51 / 贷 102,692,705.95 与试算表一致；D4-6 应收占总资产 0.541663 / 0.483181、坏账率 0.042309 / 0.022855、周转天数 234.56、净利率 −0.01194；D4-7 收入 Σ 895,804,876.83、成本 Σ 810,247,087.22；D4-9 前 10 客户、合计 895,804,876.83；附注缓存正确；再刷新无写入。

仍为手工 / 未改：D4-8 / D4-11 / D3-5 / D3-6 无可取数源；D4-13 / D4-14 的被审计单位名称（页签拿不到项目上下文）；`useD4Analysis.ts` 是无调用方的旧代码；D3-3 与 D4-4 的调整分录类别词表不一致；D4-7 产品维度种子仍只在渲染时生成；D4-28 按客户名跨全部辅助维度求和、用的是客户科目原码（客户码与标准码不同的账套取不到）。
