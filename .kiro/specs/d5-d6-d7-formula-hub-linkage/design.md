# D5 / D6 / D7 接入公式管理 —— 设计

范式同 `d3-d4-formula-hub-linkage`（读快照 → 跟随四表 → 已审批调整带入 → CAS 写 → 模型 → 来源 → 清旧来源；页面 `useChecklistPersistence` + `useLinkagePushNotice`）。本文只写与 D3 不同的地方。

## 1. 现状核对（2026-12-11 现读）

| # | 现状 | 证据 |
| --- | --- | --- |
| C1 | 关联注册表 / `HANDLERS` / `ADJUSTMENT_LINKED` 没有 D5 / D6 / D7 | `wp_table_linkage.json`、`table_linkage.py` |
| C2 | 三个 FormData 自建直连保存，无 CAS、无 `reloadItems`；宿主无更新提示 | `useD5/6/7FormData.ts` |
| C3 | D5-1 期末未审 = Σ D5-2 期末审定（O），再加 D5-3 调整合计 ⇒ 双计；同一笔 D5-3 调整同时加到「应收票据」「应收账款」两行；另有会话级 `adjustment:created` 累加；期初只能手工。模板 `B7 = SUMIF(C)`、`C7 = SUMIF(D)`、`D7 = SUMIF(E)`、`F7 = SUMIF(J)`、`G7 = SUMIF(M)`、`H7 = SUMIF(N)` | `useD5Adjudication.rows`、`useD5CrossSheet`、模板 审定表D5 |
| C4 | D6-1 原值 / 坏账区派生行未审 = Σ D6-2 / D6-3 审定，再加 D6-1 行手工调整 ⇒ 双计；打开页面时把试算表 1141 叶子科目写进原值区手工格（`adjudication_prefill`）；宿主监听 `adjustment:created` | `useD6Adjudication._applyDerivedCells / _maybeSeedFromPrefill`、`_d6_contract_assets.py` |
| C5 | D7-1 按性质未审 = Σ D7-2 审定，调整取 D7-3 汇总表（`debitAmount > 0` 记 AJE、否则 RJE）⇒ 双计且借贷当类型；账龄区未审 = Σ 审定账龄、调整取 D7-3 账龄段 | `useD7CrossSheet.adjustmentTotals`、`useD7Adjudication` |
| C6 | 三个「从余额表导入」只写期初，不写借 / 贷发生 ⇒ 导入行与四表不一致、刷新永远按手工 | `_d5/_d6/_d7_import_export.*_import_aux_balance`、`detail_aggregation.build_d6_detail_rows_from_aux` |
| C7 | D7-4「从序时账导入」调 `/api/auto-data/d7_ledger_analysis`（不存在，真路由 `/api/projects/{pid}/auto-data/{source}`）；年度取 `D7-4-audit-year`（无写入方 ⇒ 恒提示未设年度）；`D7-4-debit-total / credit-total` 只有这个按钮写 | `useD7Analysis.importFromLedger`、`routers/auto_data.py` |
| C8 | D6 附注表是六列（账面余额 / 减值准备 / 账面价值 × 期末 / 期初，列键 `end_book_balance / end_impairment / end_book_value / prior_*`），规则只声明 `end_amount / prior_amount` | `formula_push_rules.json D6.note.main`、`note_template_listed.json` |
| C9 | D7 附注主表推送现取试算表写「合计」行（安徽 dry-run：合计 unchanged） | 推送 dry-run 探针 |
| C10 | D5 推送 binding 是 `note_direct`，登记为「没有可取数的科目」不推附注主表；附注由披露表离屏同步写 | `note_direct._NO_ACCOUNT_REASONS` |
| C11 | 活项目没有 1124 / 1141 / 2205 业务数据；只有已删项目（首汽、甲乙测试 2098）有 2205 | 真库现查 |

## 2. 共用件

- 后端 `formula_hub/class_model.py`：按分类 SUMIF 的审定表行（`ClassSpec`：明细条目、审定表格前缀、分类字段、明细列映射）；明细有行 ⇒ 期初未审 / 调整 / 重分类、期末调整 / 重分类取明细 SUMIF，期末未审派生值 = SUMIF(期末未审) 走逐格四态（`d3_adjudication.per_cell_state`）；明细没有行 ⇒ 全取审定表手工格。分类可固定（D5 / D7）或按明细出现顺序（D6，并入已存行键 `rowKeys`）。
- 前端 `composables/shared/classAdjudicationModel.ts`：同一套（D3 `d3AdjudicationModel` 不动）。
- 每个科目一份夹具 `backend/tests/fixtures/d{5,6,7}_adjudication_parity.json`，前端生成、后端逐值比。
- 跟随四表 / 调整带入用 D3 同款通用件 `detail_seed` / `detail_bringin`；附注主表沿用 `_HUB_NOTE_MAIN`。

## 3. D7（与 D3 同构）

- 模型 `d7AdjudicationModel.ts` / `d7_adjudication.py`：按性质四类（预收货款 / 开发项目预收款 / 预收工程款 / 其他，分类字段 `natureType`；明细列 E `priorUnadjusted`、F `priorAje`、G `priorRje`、Q `endUnadjusted`、R `endAje`、S `endRje`）+ 「减：计入其他非流动负债」手工行 + 合计；按账龄同 D3（审定派生 = Σ `agingAudited[段]`，调整手工拆分，期初审定 = Σ `agingPrior[段]`）；试算锚点 `D7-1-adj-aging-trial-balance-currentAudited`（推送）/ `-priorAudited`（手工）。
- 跟随四表：`aggregate_d_cycle_aux(…, "D7")`；行名 `companyName`（新行同时写 `contractName`）；四表列 `priorUnadjusted / debitAmount / creditAmount`；新行性质与导入一致取「预收货款」；种子 `D7-seed-meta`；重算 = `useD7Detail.recalcRow`。
- 调整带入：前缀 `2205`、`sign = -1`、`aje → endAje / rje → endRje`、账龄段 ⇒ `agingAudited`、分类 `natureType` 取分录「款项性质」维度；台账 `D7-adj-central-applied`。
- D7-4：试算表借 / 贷合计（`D7-4-debit-total / credit-total`）由刷新按余额表 2205 叶子发生额写（D3-4 同款，`d3_analysis_totals` 参数化）；「从序时账导入」改真路由 + 项目审计年度。
- 附注主表 `d7_note_main`（D3 同款：模型完整且性质合计 = 试算表 ⇒ 合计写 D7-1，否则写试算表 2205 并点名）。
- 页面：`useD7Adjudication` 改读模型；`useD7CrossSheet.adjustmentTotals` 删除，`natureAggregation / agingByKey` 改由模型派生（披露同口径）。

## 4. D5

- 模型：分类固定「应收票据 / 应收账款」（分类字段 `category`；明细列 C `priorUnadjusted`、D `priorAje`、E `priorRje`、L `endUnadjusted`、M `endAje`、N `endRje`；期末未审取 L 期末未审余额，含被审计单位重分类，与 D3 同；模板写 J 是模板漏 K，见 R1 同款裁决）。
- 「减：OCI 公允价值变动」：期末派生 = 小计期末审定 − D5-4 公允价值合计（四态保留），其余格手工；公允价值合计 = 小计 − OCI；试算锚点 `D5-1-tb-amount`（手工）/ render 种子回退。
- 跟随四表：行名 `itemName`；四表列 `priorUnadjusted / periodIncrease / periodDecrease` ← 期初 / 借 / 贷；新行类别与导入一致「应收账款」；种子 `D5-seed-meta`。
- 调整带入：前缀 `1124`、`sign = 1`、`aje → endAje / rje → endRje`、分类 `category`（分录维度「类别」）；台账 `D5-adj-central-applied`。
- 附注：不改（C10）；离屏披露读的 `adjudicationForDisclosure`（明细审定之和）改由模型派生，数值不变。

## 5. D6

- 模型：原值区分类 = D6-2 `contractType`（空记「其他」，顺序 = 已存 `D6-1-adj-block1-rowKeys` 后接明细新出现的）；坏账区分类 = D6-3 `category`（`single` / `group`，显示「按单项计提 / 按组合计提」）；两区派生行明细列 `priorUnadjusted / priorAje / priorRje / endUnadjusted / endAje / endRje`；扣减行手工；净值区 = 原值 − 坏账（逐行按行键对齐，小计 / 合计按区相减）；试算锚点 `D6-1-tb-amount`（推送）。
- 删 `_maybeSeedFromPrefill` 与 render `adjudication_prefill`（原值区改由 D6-2 汇总；D6-2 由刷新跟随四表）。
- 跟随四表：行名 `customerName`（新行同写 `contractName`）；四表列 `priorUnadjusted / debitAmount / creditAmount`；种子 `D6-seed-meta`；重算 = `useD6Detail.recalcRow`（借方科目 期末未审 = 期初未审 + 借 − 贷）。
- 调整带入：1141 ⇒ D6-2（`sign = 1`，分类 `contractType` 取「类别」维度）；1142 / 1231-05 ⇒ D6-3（`sign = -1`，行名 `itemName`，分类取「计提方式」维度：含「组合」⇒ `group`，否则 `single`）；台账 `D6-adj-central-applied` / `D6-bd-adj-central-applied`。
- 附注主表 `d6_note_main`：规则字段改六列；合计行 账面余额 = 原值区合计审定、减值准备 = 坏账区合计审定、账面价值 = 二者之差（模型完整且与试算表 1141 / 1142 + 1231-05 一致）；否则取试算表并点名。

## 6. 不做（登记）

- D5 附注主表推送（C10）：「没有可取数科目」的判定与 `d_account_resolver` 的 1124 兜底口径不一致，另议。
- D6 净值区逐行：原值区按合同类型、坏账区按计提方式，两者行键不对齐（模板假设同分类），逐行净值只在同名时有意义；小计 / 合计正确。
- D5-3 / D6-4 / D7-3 调整汇总表、D5-4 / D6-5~D6-9 / D7-5~D7-7 检查测算表：人工程序记录。

## 7. 验证计划

1. 后端：三份模型夹具对拍、seed / bringin 纯函数、`link_d5/6/7`、note main、D3 既有测试零改动全绿。
2. 前端：模型夹具 spec；`useD5/6/7Adjudication` 既有 spec 按新口径改断言；宿主提示接线；D7-4 导入 URL。
3. 每处生产修复磁盘变异 RED。
4. HEAD 基线 worktree 比失败集合，单区域 vue-tsc 比新增。
5. 真库回滚事务：给安徽插【测试】1124 / 1141 / 1142 / 2205 余额、辅助余额与已审批调整，跑 `run_linkage` + 推送 dry-run，核对后回滚。

## 8. 实施记录（2026-12-09）

**共用件**：后端 `class_model.py` / `class_value_sources.py` / `linkage_common.py`，`detail_seed.seed_from_aux`，`d3_analysis_totals` 参数化出 `D3` / `D7`（D3 默认值不变）；前端 `shared/classAdjudicationModel.ts`、`shared/useLinkedFormData.ts`（D5 / D6 / D7 FormData 改成它的薄包装，CAS 保存 + 只重载点名条目）、`LinkagePushNoticeAlert.vue`。

**D7**：`d7_adjudication` / `d7_detail_seed` / `d7_adjustment_bringin` / `d7_value_sources` / `d7_note_main` / `linkage_d7`；D7-4 借贷合计由后端从 tb_balance 叶子写入；`_d7_contract_liabilities` resolver 改 `get_active_filter` + `LIKE '2205%'` + 年度过滤；页面 `useD7Adjudication` / `useD7CrossSheet` 读模型（删 D7-3 调整来源），D7-4 导入走真路由 + 项目审计年度，宿主接更新提示。

**D5**：`d5_adjudication` / `d5_linkage_parts` / `linkage_d5`；导入端点补本期增加 / 减少；页面 `useD5Adjudication` 读模型（删 D5-3 调整、会话累加、publish 回写试算平衡表数），`useD5CrossSheet` 的按类别聚合 / OCI / 审定合计 / 附注来源全部从模型派生；明细驱动的类别行期初不再给录入框（录了不生效）。

**D6**：`d6_adjudication` / `d6_linkage_parts`（D6-2 跟随四表、1141 → D6-2 与坏账 → D6-3 两路调整带入）/ `d6_note_main`（六列合计行）/ `linkage_d6`；`tier_a` 加 D6 分支、`_NOTE_EXTRA_CODES["D6"] = 1142 / 1231-05`；`formula_push_rules.json` D6 主表字段改六列；render 删 `adjudication_prefill`（`_block1_has_user_data` 一并删，Tier B 溯源描述改为「D6-2 由公式管理从 tb_aux_balance 1141 种入」）；页面 `useD6Adjudication` 重写为读模型（删 prefill 种数、`onAdjustmentCreated`；期初不走四态），`useD6CrossSheet` 原值 / 坏账 / 三区小计 / 净值 / 附注来源从模型派生，补附注 (1) 合同资产情况所需的 `classificationRows`（原先读不存在的键 ⇒ 恒空），删 `adjustmentTotals`；宿主删 `adjustment:created` 整页重载、接更新提示；Tab 上明细驱动行的期初三列 / 期末调整两列只读、不能删，带入调整只给手工行。

**注册与数据**：`HANDLERS` d5 / d6 / d7，`ADJUSTMENT_LINKED` D5 1124 / D6 1141 · 1142 · 1231-05 / D7 2205，`wp_table_linkage.json`、`_HUB_NOTE_MAIN` D7，`adjustment_detail_dims.json`（1124 / 1141 / 1142 / 1231-05 / 2205），重生成 `wp_table_linkage_inventory.json`、`note_write_ownership_matrix.json`；离屏披露执行器已重建。

**测试改动**：新增 `test_d5_d6_adjudication` / `test_d7_adjudication` / `test_d5_d6_d7_linkage`、三份对拍夹具、前端三份 parity spec、`d6CellOverrideRender` 重写、`useD6CrossSheet` 补真实 composable 用例、`d7LedgerAnalysisUrl` 跨语言路由用例；删 `useD6AdjudicationPrefill.spec.ts`（功能已删，后端 `test_d6_render_prefill_integration` 改为钉住不再下发）；`test_formula_push_batch_e_note` 两例按六列改断言；`d567AdjCellOverrideUi` 徽标数 D6 2 → 1、D7 4 → 2（期初不再是派生格，D7 Tab 两个永不显示的期初徽标删掉）。

**验证**：
- 前端 `src/components/workpaper` + `src/composables` + `src/utils` 全量：候选 36380 / 基线 36418，两侧失败均 0；新增用例另跑全绿。
- 后端 formula_hub + d_cycle_extraction + 114 个相关文件：与 HEAD 基线 worktree 比，新增失败 0（基线 31 条预存失败原样）；`test_d567_property15_managed_sheet_channel` 的生成物摘要不一致是 G 循环受管 sheet 差异，两树同红，与本 spec 无关。
- 单区域 vue-tsc（30 个改动 / 相关文件）：候选 22 = 基线 22，新增 0；注入 `number = 'x'` 报 TS2322，判据有效。
- 磁盘变异 16 组（后端 9、前端 7）在提交 worktree 里做，全部 RED，逐字节恢复并核对 sha256。
- 真库回滚事务（重药安徽）：插【测试】1124 / 1141 / 2205 余额、辅助余额、试算表与 3 笔已审批 AJE，临时恢复已软删的 D5 / D6 底稿；`link_workpaper` 三科目均跟随四表建行、调整按明细维度带入（D5 甲 +50、D6 甲 +30、D7 甲 −40），再跑一次 `unchanged`；推送 dry-run：D6-1 试算平衡表数 1130、附注八、11 合计 账面余额 1130 / 减值 0 / 账面价值 1130（期初 1000），D7 附注八、39 合计 1160 / 800，D7-4 借贷合计 500 / 900。事务回滚后核对【测试】行、调整、底稿软删状态、推送运行记录均无残留。探针里把跟随四表的旁路会话换成同一会话（旁路连接看不到未提交的行）。

**登记（未做）**：
- D5 附注主表仍走 `note_direct`、D5-1 试算平衡表数没有推送规则（C10）。
- D6 净值区逐行：原值按合同类型、坏账按计提方式，行键对不上时各自成行；附注 (1) 合同资产情况同此口径。
- 调整带入到已有行时不改该行的类别 / 性质（只在插新行时用分录的明细维度）。
- D5-3 / D6-4 / D7-3 调整汇总表、各检查测算表仍是人工程序记录。
