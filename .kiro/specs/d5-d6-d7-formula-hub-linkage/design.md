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

## 9. 逐科目实测记录（2026-12-11，【测试】安徽页面链路有限公司_2025）

**环境**：恢复回收站里的【测试】项目（pid `64a7549f…`），直接 SQL 种【测试】四表（tb_balance 7 行、tb_aux_balance 6 行「客户」维度、account_mapping 7 行；1124 / 1124.01、1141 / 1141.01、1231.09 → 1231-05、2205 / 2205.01）；临时编制人账号按 auditor 加入项目，编 AJE、admin 在页面复核通过。全程走页面：公式管理「🔗 数据链路 → 开始刷新」、各底稿 Tab 录入、调整分录大厅。

**逐科目结果**（刷新后页面与库内一致）：
- D5：D5-2 按 1124 辅助余额建行；在 D5-2 把甲改成「应收票据」后 D5-1 分两行；AJE 1124 借 50 / 1121 贷 50 审批后 D5-2 甲 期末AJE 50，D5-1 合计 550 = 试算表 1124 550「核对一致」；附注 八、6 应收票据 350 / 200、应收账款 200 / 100、合计 550 / 300。
- D6：D6-2 按 1141 辅助余额建行、选合同类型「工程施工」后 D6-1 原值按类型分行；D6-3 新增单项计提 50 + 20，AJE（1141 借 30、1231-05 贷 10）审批后 D6-2 甲 期末AJE 30、D6-3 期末AJE 10；D6-1 净值合计 1050 = 试算表净额 1050「核对一致」；附注 八、11 合同资产情况 账面余额 1130 / 减值 80，合同资产减值准备 期初 50、计提 30、期末 80。
- D7：D7-2 按 2205 辅助余额建行、账龄录入后 D7-1 账龄区 800 / 400；AJE 2205 借 40 审批后 D7-2 甲 期末AJE −40；D7-1 期末 1160 / 期初 800 与试算表一致、差异数两期均为 0；D7-4 借贷合计 500 / 900；附注 八、39 预收货款 1160 / 800。
- 已录的用户字段（类别、合同类型、账龄、D6-3 手工行）经多次统一刷新保持不变。

**实测发现并已修**：
- **G1 期初试算平衡表数没有推送**：D7-1 / D5-1 期初「试算平衡表数」只有手工格，页面期初恒显示整额差异。补规则 `D7.1_adj_aging_trial_balance_priorAudited` = `TB('2205','年初余额')`、`D5.1_tb_amount_prior` = `TB('1124','年初余额')`（同 D1 / D2 `_prior`），预设、锚点登记、推送独占键生成物同步。
- **G2 D6 试算平衡表数是原值**：D6-1 比的是「三、合同资产净值」，推送锚点 `TB('1141')` 显示恰好等于减值准备的假差异（1130 vs 1050，差 80）。规则 / 预设改 `TB('1141') − TB('1142') − TB('1231-05')`（D1 / D2 同款）；render `project_context.tb_amount` 改净额（`net_of_provision=True`）；`tier_a.binding_for` 把锚点公式里的备抵码排除出主科目（主科目个数决定附注合计行兜底口径，否则 D6 附注合计行不写）；页面核对行文案改「1141 − 1142 − 1231-05 净额」。
- **G4 D5 调整录不进**：录 1124 报「科目编码不存在于标准科目表中」。① 录入校验、科目下拉、批准时补建试算表行三处统一认「本项目标准科目 ∪ 平台静态标准科目表」（项目建账后标准表新增的科目不必回填 `account_chart`；真库另有 3 个项目缺 1416 存货跌价准备，同样受益）；② **重新裁决 1124**：标准科目表收入 `1124 应收款项融资`（CAS 码、BS-007 四准则同码），`d_cycle_specs` D5 兜底码 1124，`wp_account_mapping` D5 族 [] → [1124]（修正脚本第五批），D5 binding 由「附注直推族、无科目」改 Tier A 锚点，恢复 D5-1 期末 / 期初试算平衡表数预设与推送规则。推翻的是 2026-08-01（d-cycle-extraction-chain-completion Req 4）与 formula-fetch-followup-defect-closure R6.2 两次「1124 不存在 ⇒ 不取数」的判定：没有该科目的项目由取数四态 found=False 表达，不靠删预设表达；而不收 1124 时 BS-007 恒 0、审计重分类（借 应收款项融资 / 贷 应收票据）录不进。相关守卫按新裁决改写并钉住三处同码。
- **G6 D6 披露表减值准备 / 计提情况恒空**：`useD6Disclosure` 读 `impairmentChangesForDisclosure.changes`、`eclForDisclosure.categories / singleItems / totalBalance`，`useD6CrossSheet` 实际给 `rows` / `singleRows` / `agingGroups` —— 国企 (2) 与上市 (2)(3)(5) 四节从未有数。改读真实字段；减值准备变动按审定口径（期初审定、期末审定，期末审计调整并入本期计提，逐行勾稽）；上市 (2) 按单项 / 按组合两类汇总。新增 `d6DisclosureCrossSheetWiring.spec.ts` 用真实 crossSheet 产出喂披露（原用例只喂 `ref({})`）。

**待用户拍板（未改）**：
- **G5 账龄预设两处不一致**：项目未配置 `wizard_state.aging_config` 时 `aging_config_service.get_config` 返五年 6 段（页面列），`get_effective_segments` 对 D3 / D7 / F1 / G2 / F4 返三年 4 段（后端联动、调整明细维度可选项）。9 个活项目里 8 个未配置。方案 A：未配置时 `get_config` 把 `DEFAULT_SUBJECT_PRESETS` 作为科目覆盖返回（F / G 页面列 6 → 4）；方案 B：后端改五年。
- **G3 IMP-004「三、合同资产减值准备」公式写 `TB('1412')`**（应为 1142 / 1231-05；1412 在 F2 预设里是商品进销差价）：`report_formula_service._IMP_SPECIAL`、report_config 三套行、`consol_report_config_snapshot.json` 夹具；`_IMP_SPECIAL` 另有 1241 / 1321 / 1322 / 1522 / 1604 / 1623 / 1632 / 1704 可疑码。全局报表配置改动要走同步内核或迁移（V138 先例）。
- BS-011 合同资产 = `TB('1141')` 未扣减值；`account_to_report_line_seed.json` 把 1142 / 1231-05 映到 BS-021 / BS-014；项目报表行映射缺 2205 / 6001（调整预览显示「未映射科目」）；D3-1 也没有期初试算平衡表数推送。
- 统一刷新每次都重写约 48 个附注合计格（D1 / F2 / G / I / J / K / L / M / N 的 `*.note.main` 与离屏披露同步来回改写，D5~D7 不在其中）：两个写入方对同一合计格口径不一致，属附注单写入方治理，另议。

## 10. §9 待拍板项续修（2026-12-11，用户：「每个科目的账龄段会不同的，没必要统一。公式要分全局和项目自身…其他的继续修复」）

**G5 账龄（方案 A）**：未配置账龄的项目 `get_config` 返回全局五年 + `default_subject_overrides`（D3 / D7 / F1 / F4 / G2 → 三年），页面与 `get_effective_segments` 同口径；`AgingConfigDialog` 科目列表补 D7 / F4 / G2、改正 K1「其他应收款」/ K3「其他应付款」/ D3「预收款项」名称。新用例钉住前后端 / 弹窗三处科目预设一致（和平药房接口实测 overrides 5 个科目）。

**G3 报表公式（全局层经同步内核）**：`scripts/fix/fix_report_impairment_and_net_receivables.py` 以 `publish_global(source="seed")` 发布到共享库（留底 `backend/backups/report_imp_net_receivables_20261211.json`，请求号 `d567-imp-net-receivables-<准则>`）：
- 减值准备表 IMP（国企单体 / 合并）：001 = 1231 − 1231-05；002 = 1231-02；003 = 1416 + 1461；004 = 1142 + 1231-05；007 = 1482；008 = 1505；010 = 1527；012 / 013 / 014 = NULL（标准科目表没有备抵科目，宁缺勿造）；015 = 1643 + 1653；019 = 各行 ROW 求和；
- 资产负债表四准则 BS-005 / 006 / 008 / 011 改净额（只扣本科目坏账细分码，合同资产再扣 1142）；
- filler `_IMP_SPECIAL` / `_BS_SPECIAL` / `_CFS_INDIRECT_SPECIAL`、`report_config_account_names` 登记同步改；跟随全局的项目行随发布更新，项目自有 / 固定行进待确认；`project:` 层（已删项目 f064）未动。
- 🔴 **事故（已恢复）**：发布传播把 重庆医药（集团）股份有限公司_2025（合并项目，试算表 0 行）8 个报表行重算成 0。已按留底恢复原值并标 `is_stale`；根因是传播对空试算表照常重算（既有行为，未改）。其余金额变化只有正确的 IMP-002（和平药房 406,014.85、安徽 26,401,719.77）。

**报表行映射编码漂移**：`account_to_report_line_seed.json` 的行编码按 `report_config_seed.json` 版式生成，而运行时 `report_config` 自 2026-04-29 起是另一套版式（全部报表类型都不同；国企资产负债表 129 行里前一套主表 + 后一套权益段混排，主表合计只引用前一套，不重复计）⇒ 真实项目已确认映射约六成「行名对、编码指到别的行」（1122 应收账款 → BS-008 预付款项），穿透 / 过期标记 / 调整预览按编码查到别的科目。
- 新 `report_line_code_resolver`：以行名为准在项目有效配置里现解析编码（同名多行取进合计的、再去空白同名、再行号小；合计行不作目标；找不到不造映射），`ai_suggest_mappings` 接入；
- seed 自洽：1531 / 1532 → 长期应收款（原误指其他非流动金融资产）、1132 → 其他应收款（准则列报），上市 1141 / 1142 / 1527 / 1704 / 2102 / 1409 编码改到同名行；新守卫「seed 行名 = 版式同编码行名」；
- `scripts/fix/fix_report_line_mapping_codes.py --apply` 改共享库 294 行（备份 `backend/backups/report_line_mapping_codes_20261211_171331.json`，`--restore` 可回退；manual 只补正编码已不存在的旧格式 BS009），重跑 0 行。
- **待用户定**：运行时 report_config 与 `report_config_seed.json` 版式不一致、国企资产负债表两套版式混排，哪一套是正式版式（影响报表展示与后续种子重建）。

**调整预览「未映射科目」**：映射只在「生成建议」时建，之后入试算表的科目（2205 / 6001；和平物流整户无映射）一直显示未映射。`adjustment_impact_service` 对没有已确认映射的科目按项目有效报表公式找行（只 BS / IS，`source='formula'`，读取包保存点），和平物流接口实测 2205 → BS-047、6001 → IS-001，未映射清单为空。

**D3-1 期初试算平衡表数**：源模板 `审定表D3-1` 差异数 E23 = E21 − E22 两期都核对。补预设 / 规则 `D3.adj_trial_balance_amount_prior` = `TB('2203','年初余额')`、锚点登记、推送独占键生成物；页面期初 / 期末两行核对（未推送时显示「未取数」不显示假差异）。

**统一刷新每次重写约 48 个附注合计格**（回放实证，`formula_push_run` 每次离屏刷新的 push 阶段都写 48 格、current 多为 0）：
- 真因 1：离屏同步后 `reapply_pushed_cells` 按规则字段名（`end_amount`）读写，子表列是中文键（「期末余额」）时读到 None、推送值写进编辑器不显示的 `end_amount`，看得见的合计仍是底稿披露表的 0。改用与推送同一张表视图（`note_writer.locate_table` + `read_table_cell` / `write_table_cell`）。
- 真因 2：治理域内按子表键查归属矩阵，矩阵按规则表名登记（国企 八、27「无形资产」vs 子表「无形资产情况」）恒查不到、从不恢复。改按推送地址里的规则表名查。
- 真因 3：几张底稿共用一张附注表（八、9：G2 应收利息 / G3 应收股利 / K1 其他应收款；八、42 M1）时，取数为 0 的规则把 0 兜底写进合计、随后别的规则又按本表重算。`note_total_push.fallback_target`：取数为 0 且表里已有别的明细 ⇒ 不兜底。
- 回滚会话回放 八、30：恢复到「期初余额 / 期末余额」列、无残留键；八、27 / 37 / 40 / 65 / 70 均恢复。【测试】项目已软删（审计年度清空），未做真实刷新复跑。
- 残留未改：D1 八、4 主表六字段规则（地址只带期间、无法还原字段，按设计不恢复；底稿披露 Tab 坏账准备为 0 与推送 1,162,288.03 不一致）、N2 差 30,000、N5 合计 None↔0。

**验证**：后端 225 个测试文件对 HEAD 干净树 92 = 92 失败、新增 0（候选多 42 例）；前端 workpaper / composables / utils / views/ledger / generated 36,429 例失败 0（基线 1 例 PBT 偶发）；单区域 vue-tsc 两树同为 2 条既有错误；磁盘变异 12 / 12 全红（后端 10、前端 2）。浏览器未打开真实项目底稿页（D3 页挂载会写派生格），以接口实测代替。

## 11. 用户追问复盘（2026-12-11：「报表版式都要归一…附注是否已按底稿披露表动态出行…D 类公式管理是否满意」）

**报表两套版式的来源（已查清，未改库，待拍板）**：唯一按种子写行结构的是 `ReportConfigService.load_seed_data`，按 `(报表, row_code, 准则)` 判重、**只补缺不覆盖**。2026-04-29 用第一版种子（精简版，国企 / 上市共用一套行）建库；`report_config_seed.json` 05-02 换成致同国企版 129 行 / 上市版 88 行；2026-06-16 有人在已有库上再跑一次种子加载 ⇒ 撞码的致同行被跳过、不撞码的追加到尾部，并集正好是现库的 129 / 91 / 53 行。同码不同名、同名两行（存货、短期借款、实收资本、所有者权益合计等）都由此而来，利润表 / 现金流量表 / 权益变动表同样混排。
- 平台此前已定「报表编号以库为准」（`remap_note_report_row_codes.py` / `report_row_code_index.json`），各循环取数规格、附注模板、公式预设按库编码写（后端 264 个文件引用）；导出模板、`account_to_report_line_seed.json` 是种子编码，只能按行名绑定；报表读取有十余处按 `row_code` 排序。
- 归一方案二选一（影响全部真实项目 1222 行全局配置、6823 行报表数、920 条行映射）：**A** 库改用种子编码（行号即编码，模板与种子天然一致；要改数百处库编码引用）；**C** 保留库编码，行 / 顺序 / 行名按致同版逐表归一，缺的行给新编码、同名重复行并入一行（报表数与映射改指），合计按新结构重写，读取方改按 `row_number` 排序，种子与模板改写为库编码。配对探针（规范化行名 + △▲# 标记，权益表「其他」按段、上市版 所有者 / 股东 同义）已跑通 16 张表。

**附注与底稿披露表**：附注行 = 离屏同步带来的底稿披露表行，去掉金额全为 0 的行（按实际内容出行）；安徽 2025 D1~D7 逐表对比，行与数一致，差异全部是全 0 行被去掉（D2 单项计提 71 → 47、D7 四个性质全 0）。D3 / D7 底稿账龄 / 款项性质没填（D3-2 654 行性质为空、账龄全 0）⇒ 披露表全 0，附注合计按试算表列示并在推送回报里提示。

**本轮修的 D 类缺陷：一个期间写多列的附注规则共用一个推送状态地址**。D1 / D6（账面余额 / 坏账准备 / 账面价值）、D4（收入 / 成本）、F2 的附注规则每格只有一个地址（`…/合计.end`），推送状态只剩最后一列的值（安徽 D4 主营业务「收入」状态存的是成本 810,247,087.22），同步后按地址还原不出列 ⇒ 不恢复、下一次推送再写 ⇒ 统一刷新来回改写。改为逐列地址 `…/合计.end#end_provision`（单列规则地址不变），解析 / 归属判定 / 单元格来源 / 来源追溯 / 来源展示同步；`scripts/fix/fix_note_push_state_multi_field_addr.py --apply` 删共享库旧地址状态 28 行（留底 `backend/backups/note_push_state_multi_field_20261211_192424.json`）。回滚会话回放：F2 八、10 六列逐列恢复为推送值，紧接着再推送 0 写入。
## 12. 报表版式归一（2026-12-11，用户：「报表是按致同的两个版本来，国企和上市各一套，通过转换规则来实现两个版本的统一」）
**做法（§11 方案 C）**：转换规则写成数据文件 `backend/data/report_layout_conversion.json`，计算在 `services/report_layout_conversion.py`，执行脚本 `scripts/fix/unify_report_layout.py`（默认预览、`--apply` 留底后同一事务执行、`--restore` 回退）。
- 对行：库内每张表按致同版（种子）逐行对上。行名规范化后再做同义替换（股东 / 所有者、实收资本 / 股本、去「（元/股）」）；权益变动表 / 利润表里几处「其他」按所在段落区分（先看致同版同编码行，再看库内前一个能对上的行在致同版的位置）；国企库内「（五）专项储备」对「（三）专项储备提取和使用」；国企库内「（六）其他」致同版没有，软删（无公式、无数）。
- 库内编码全部保留。致同版有、库内没有的行新建（编码取同族另一准则同位置的编码，否则接最大编码往后排，新增 BS-130~155 / IS-079~096 / CFS-064~084 / EQ-034~037 等）。库内同名重复行（两次加载种子留下的那一份）改为**版式别名行**：公式 `ROW(留下的行)`、`formula_source=layout_alias`、行次 900+；展示、导出、公式管理列表不显示它，按编码取数的地方（各循环取数规格、附注模板、公式预设里的旧编码）照旧取到同一个数。四个准则共 215 个别名（国企合并 BS 26 / IS 18 / CFS 21 / EQ 3，国企单体 BS 25，其余同合并；上市合并 BS 15 / IS 7 / CFS 15 / EQ 4，上市单体 BS 16 / IS 4 / CFS 15 / EQ 4）。
- 合计行公式按规则重建（区间按致同版顺序取起止之间的行，排除「其中」/「#」明细、标题行和显式排除行，「减：」行取负）。利润表不按规则：公式与来源以种子为准（spec income-statement-lower-section-formulas 设计：减值损失行取负号、营业利润加总；营业总成本含「其他」与金融类输入行；输入行 `formula_source=input`），种子编码按版式位置换成库内编码，`SUM_ROW` 展开为逐行 `ROW`（库内编码不连续，按编码比的区间会错）。§11 记的「种子营业总成本多加了 IS-029 其他」是误判：国企版「其他」与财务费用同级，属营业总成本。
- 顺带统一四个准则写法不一致的三个明细行：其他应收款 = 1221 + 1131 + 1132 − 1231-03、其他应付款 = 2241 + 2231 + 2232、其他综合收益 = 4003 + 3102（库内两个码都叫其他综合收益，和平物流上年数在 3102）；上市版「其中：应收利息 / 应收股利 / 应付利息」补取数。
- 公式一律经 `publish_global(domain="report", source="seed")` 发布（版本、项目层、过期标记走同步内核）；项目层行：别名编码上的行移到留下的行（已有则软删）共 36 行（已删项目和平药房 2024 34 行、已删【测试】安徽页面链路 1 行、医疗器械 BS-115 → BS-085）；`report_line_mapping` 225 行改指留下的行。soe_standalone 三次发布共 3 处项目层冲突（医疗器械自定义的归母 / 其他综合收益行），按同步内核留给项目确认，未代决。
- 读取方：新增 `services/report_layout_order.py`，报表查看、多年对比、单表 / 全套导出、三式结构、趋势分析、附注列、权益变动表推导改按行次排、去别名行（快照与缓存保留别名行在最后，供按编码查值）；`report_engine` 权益段起点原按编码数字比，改按行的先后；上市版「股东（或所有者）权益合计」补进权益列关键字。
- 防再混排：`load_seed_data` 只给还没有行的（准则, 报表）建表，已有行的表一律跳过；版式调整只走归一脚本。种子仍是致同版设计（种子编码，新建库用），不改写成库编码 —— 种子编码被利润链 / 归属行的金标准与工具测试大量引用，转换规则负责两套编码之间的换算。
**共享库执行**：四次 `--apply`（留底 `backend/backups/report_layout_unify_20261211_203023 / 204408 / 210650.json`），再跑预览 0 改动。有试算表数据的 3 个真实项目重新生成报表（不重算试算表，前后逐行比，留底 `financial_report_before_layout_regen_*.json`）：
- 重药安徽：资产负债平衡；变化只有别名行跟随留下的行、新行「营业总收入 / 营业总成本」、减值损失两行改为负数列示（营业利润不变）、实收资本净额补数。
- 和平物流：平衡；上年其他综合收益 −619,000 因合并公式（4003 + 3102）保住；别名行「其他非流动负债」原取 2901（实为递延所得税负债，与递延所得税负债行重复）改为跟随留下的行。
- 和平药房 2025：资产 501,882,167.90 ≠ 负债和所有者权益 460,658,439.54（差 41,223,728.36）。归一前差 28,234,728.36，多出的 12,989,000 是其他综合收益（4003 借方余额）这次进了所有者权益；原差额来自试算表（未分配利润期末比期初多 45,757,168.54，而本年为亏损），不是版式问题，未改。
**验证**：新增 `tests/test_report_layout_conversion.py` 33 例（规则在 22 张致同版表上全部可解析、区间不含明细、对行 / 别名 / 段落、换码展开、展示排序、种子加载跳过已有表）；利润表真 PG 金标准对拍（`is_lower_section/test_income_statement_pg.py`，种子编码按转换规则换成库内编码）4 / 4 通过，含完整 ReportEngine 生成；归属行真库守卫改为按行名、排除别名行核对，通过。136 个报表相关测试文件对 HEAD 干净树：23 = 23 失败、新增 0。磁盘变异 7 / 7 红（段落定位、区间排除明细、种子加载跳过已有表、展示去别名行、SUM_ROW 展开、同义替换、权益段按位置；最后一条既有用例全绿存活，补用例后红）。
## 13. D3 款项性质预填 + 预计账龄（2026-12-11，用户：「D3 明细表 654 行没有填款项性质，账龄也没拆，你需要预填充和预计账龄，来测试公式管理功能」）
**做法**：新增 `services/formula_hub/d3_detail_estimate.py` + 端点 `POST /api/workpapers/{wp_id}/d3/estimate-nature-aging`（底稿编辑权）+ D3-2 工具栏「预填性质 / 预计账龄」（先落完本页未保存修改，完成后重载）。平台「账龄与性质不推断」仍是默认：导入、统一刷新都不调它，只有用户点按钮才执行，且只填空白（款项性质为空、期末 / 期初账龄全为 0 的行），已填的不动。
- 款项性质：单位名称 + 序时账摘要按关键字归入致同四类（固定资产 / 土地使用权 / 合同不成立对价），都不命中归「其他」。
- 期末审定账龄：预收账款是贷方科目，期初余额与本年每笔贷方形成余额层，借方先冲最早的层，余下各层按「审计截止日 − 发生日」天数落到项目账龄段（序时账科目前缀与辅助维度同 D3 辅助余额导入）；期初层本期末满 1 年（期初账龄有数时每段顺延一年）。序时账余额与本行期末审定（含重分类、调整）不等时按比例缩放、尾差归最大段，保证各段之和 = 期末审定；对不上（无此单位、方向相反）整额归第一段。
- 期初审定账龄：库里没有上年序时账，期初账龄全为 0 时整额按「1 年以内」假设。每行估了什么、按什么假设记在独立条目 `D3-estimate-meta`（页面保存明细时会丢掉行内未知键，标记不放行内）。
**【测试】安徽页面链路实测**（真实安徽未动；项目原为软删、无审计截止日，恢复后保留，留底 `tmp_unify/d3_test_backup.json`）：654 行性质全部归「其他」；189 行有余额的估了账龄（序时账先进先出 108 行、单位不在序时账按期初顺延 81 行），157 行期初按 1 年以内假设。D3-1 模型：未分类 0、账龄差额 0（−7.45e-9 浮点尾差），`gap_reason` 由「654 行款项性质不在四类之内」变为无；期末 1 年以内 20,437,700.49、1~2 年 745,544.65，合计 21,183,245.14 与试算表一致。随后统一刷新五步全部完成；离屏同步的附注 八、38「预收款项」与底稿披露表一致（3 行），「账龄超过 1 年的重要预收账款」87 行一致。浏览器实测：按钮可见，已填时提示「款项性质与账龄都已填写」，还原后再点返回 estimated、页面重载后库内明细未被旧内存覆盖。
**顺带修**：D3-1 / F1-1「性质分类合计 ≠ 账龄分类合计」原按 `diff === 0` 判，浮点尾差 −7.45e-9 也报不一致并原样显示；改为差额达 1 分才提示、按金额格式显示（抽出 `natureAgingDiff.ts` 共用）。
**验证**：后端新增 5 例（`tests/formula_hub/test_d3_detail_estimate.py`），D3 / 路由 / 鉴权相关 44 个测试文件对 HEAD：43 = 43 失败、新增 0；前端新增 2 个用例文件 4 例，相关 D3 / F1 用例通过；改动文件单区域 vue-tsc 0 错（传递依赖既有 764 条不在改动文件）。
**补**：舍入尾差变异（`_round_to` 尾差不补）原先存活，补「三段各 1/3」用例后 5 / 5 红（v1.0.485）。
## 14. D 类公式管理续修（2026-12-11，用户：「之后继续修复 D 类的公式管理功能，直到你满意」）
在【测试】安徽页面链路上把能补的测试数据补齐后逐条走通：AJE-003 两行补明细维度（6001 收入类别 / 1122 客户）、AJE-001 坏账准备补「账龄组合 / 1 年以内」、D1-4 按组合计提行选「商业承兑汇票」、D2 明细与坏账三张表从真实安徽复制（真实安徽只读，测试项目留底 `tmp_unify/d2_test_backup.json`，脚本 `d2_copy.py undo` 可还原）。统一刷新后 D1 / D2 / D3 / D4 推送告警全部消失。过程中修了三处缺陷：
- **D3 附注「账龄超过 1 年的重要预收账款」按模板取 D3-5**（v1.0.486）：源模板两版披露表这一节逐格指向 D3-5 检查表（引用列整体错一列、原因列 `#REF!`，按 D3-5 表头取单位 / 期末余额 / 未结转原因）。原实现把 D3-2 全部超 1 年客户列进来（测试项目 86 户，含 0.02 元的），原因列填账龄段名。改为 D3-5 有行只列 D3-5，没填才回退 D3-2 派生（同 F1），回退行原因留空、不足 1 分的超 1 年账龄不列。共用纯函数 `d3LongTermDisclosure.ts`，国企 / 上市两个 composable 同读；离屏执行器已重建。变异 6 / 6 红。顺带修上市披露页同步后校对取了不存在的 `current` 字段（vue-tsc 报出；该校对结果全仓都没人用，只修字段）。
- **调整带入的目标行不在明细里时台账作废重新带入**（v1.0.487）：D2 明细整表换成真实安徽数据后（rowId 变了），台账 `D2-adj-central-applied` 仍记着 AJE-003 已带入，调整静默丢失，D2-1 与试算表差 1,000,000。`detail_bringin`（D2 / D3 / D4 / D7）、`d2_provision_bringin`、`adjustment_push`（D5 / D6 及 H / I 等通用底稿）三处台账判断加「目标行都还在」，不在就冲回并按当前明细重新带入，结果写明原因；D1 写审定表固定行（缺行即补），不受影响。变异 4 / 4 红。
- **D2 附注坏账准备变动表按审定口径**（v1.0.487）：原实现只取 D2-3 未审变动，有坏账准备审计调整时上市表期末少了调整、国企表行内不平（测试项目账龄组合 期初 8,436,474.52 + 计提 10,290,429.33 − 核销 245,700.02 ≠ 期末 18,981,203.83）。改为同 D1 变动表（`d1_disclosure_extract._movement`）与 D6：本期账项 / 重分类调整进「本期计提」，期初调整进「其他」；国企表只有计提 / 转回 / 核销三列，其他增减与期初调整一并入计提，期初审定 + 变动 = 期末审定（模板 F = B + C − D − E）。实测附注 八、5 四行行内差全部为 0。变异 5 / 5 红。
**验证**：后端 `tests/formula_hub` 1626 passed（基线 1618 + 本轮新增 8），0 失败；D 类 40 个后端测试文件的 67 个失败在改动前提交 `ca69fb9d5~1` 上原样复现（D 循环导出 / 迁移旧断言）。前端 D1~D7 相关 249 个用例文件 3256 例全过。浏览器：国企披露页「(2) 账龄超过 1 年」按回退口径显示、无控制台错误。
**没做 / 待定**：D5 / D6 / D7 在安徽试算表为 0、全平台没有真实明细数据，只有单测覆盖；预计账龄暂只做 D3（D2 真实安徽已填账龄，D7 无数据）；D3-5「从 D3-2 导入」仍把全部超 1 年客户导入，挑哪些算「重要」由审计员删减。
## 15. 按建议逐一修复（2026-12-11，用户：「按建议逐一修复」，承接 §14 复盘的六条建议）
**附注合计校对接通 + D6 变动表**（v1.0.489）：`noteConsistencyCheck.ts` 原只读主表 `table_data`，子表合计永远对不上也不报；改按表 / 字段读 `sub_table_data`（新增 `NoteTotalTarget`），D2「校对附注」按钮用它。D3~D7 宿主里结果没人读的静默校对调用删掉（全局 `push_kept` 拦截器已负责提示）。D6 国企减值准备变动表把其他增减与期初调整并入「本期计提」，期初 + 变动 = 期末（同 §14 D2 的平衡口径，不加模板没有的列）。D2 科目工作包补登「附注披露信息(国企)」页签（国企项目原先只看得到上市版），守卫 `test_account_package_disclosure_variants.py`。
**D6 主表合计行 + D6-3 跟随试算表**（v1.0.490）：D6 附注主表补合计行（`buildD6DetailedMainRows`）；D6-3 坏账准备按试算表 1142 / 1231-05 种一行「按组合评估计提」（`d6_linkage_parts.seed_provision`，元数据条目 `D6-bd-seed-meta`，行 id `row-seed-provision-group`），只在这行没被人改过时随试算表刷新（同 D1-4 先例；试算表不分单项 / 组合，不拆）。
**【测试】项目 D5~D7 数据**：`tmp_unify/d567_seed.py seed|undo` 造四表数据（id 记在 `d567_seed_ids.json`），统一刷新后 D 类告警清零。
**调整维度填写率**：全平台只有【测试】项目有调整分录，真实安徽 0 条，没有数据支撑做「批量补维度」入口；维度可在 `AdjustmentEntryDialog` 逐行录，已审批的要先撤回审批，或在审定表「带入调整」手工处理。不做。
**D 类长期红测试清理**（v1.0.491）：本轮前 D 相关 40 个测试文件 67 个失败在 `ca69fb9d5~1` 上原样复现，全部逐条定性后处理，其中 4 处是生产缺陷：
- **D3-1 审定表从未进 instrumentation**：`1a8f666fe`（2026-10-12）把 `d31-managed` 无条件加进契约，instrumentation 一张没挂 ⇒ 对齐守卫恒红（「契约有而 spec 缺: ['d31-managed']」），与 D1-1 整册首版发布 500 同病（D3 现为 pending、未注册 bidirectional，所以用户侧暂无表现）。`phase5_d3_expansion.instrumentation_specs` 用 `mount_adjudication_static_sheet` 把审定表静态区挂到首个扩容 spec（D1 / G 循环同一挂法），新增 `_INCLUDE_D301_ADJUDICATION`，契约 `_adjudication_sheet_payload_d31` 与 instrumentation 同读这个开关；补 `all_managed_sheet_names` / `adjudication_spec`（测试按 D7 同名 API 写，实现从未入库）。
- **D3 模板合计行漏加两行**：`fix_d3_template_footer_defects.py` 2026-09-30 入库但从未执行；执行后 D3-6 合计 C17:F17 `SUM(12:14)`→`SUM(12:16)`、D3-5 A14 补「合计」（模板 +29 B）。随改 `TEMPLATE_SHA256`、d3 契约四个模板身份字段（`sheets[]` 不变）、`prev3_prefill_locator.json`、模板快照基线、D slice 模板摘要。和平药房 D3 有 4 条 2026-09 的已发布表示，D3 当前不走双向同步，不影响；将来裁成 bidirectional 时须重发布。
- **编排工厂对 pending entry 抛错**：`phase5_entry_orchestration.assert_manifest_capability_enabled` 用 `capability_of`，pending 抛 `EntryProfileError`（不在 `manifest_capability_enabled` 认的异常里）打穿 attach；改 `effective_capability`（registry 早已同口径）。D2/D3/D5/D6/D7 共用。
- **科目工作包列表接口恒 500**：第一个包 B1 `account_code=null` 即 pydantic 校验失败；C2~C15 没有 `account_package_id` / `cycle`。注册表：G8/G9/G12/G13/G14 `mapped`→`confirmed_production`（映射已填）、G0 `active`→pending、C2~C15 补 `{码}_control_test` / `cycle=null` / `report_row` / `note_section`（**不补 cycle="C"**：会让循环目录隐藏 15 个 C{n}-2 底稿，待产品裁决）；校验表补登 `index` / `document`（`NON_AGGREGATED_SHEET_TYPES`，聚合解析有意跳过）；列表 / 详情模型 `cycle`、`account_code` 可空。前端没有页面调列表接口，属潜伏缺陷。
其余按现行设计改写断言（每处注明改动来源提交）：导出导入 / task46 迁移（slice 补登 `gt-d2-inspection`、计数现算、共用宿主副 entry 可伪证豁免）、D4 模板被 openpyxl 重存（`bffd4d57f`）后手写 XML 正则失效 → 改用生产 `_sheet_parts`、D4-9 / D4-14 表头扩列、D2 模板首页「编制说明」、D4-29 替身补 `_baseline` 并让漂移门覆盖 helper 模块、D0 dispatch 绕开新加的读授权门（并断言门确实被调用）、契约金标准 D1/D3/D4 三条过期钉、受管 sheet 前端清单重生成（`88328c5b5` 删 G 审定表插桩后未重生成）。
测试纪律：10 个连真库 checklist 用例原取 `working_paper LIMIT 1`，实测取到真实项目（和平药房 A16-5），清理按前缀删整张底稿 ⇒ 改为只取【测试】项目里一行 checklist 都没有的底稿（`tests/_test_project_wp.py`）并补 `pg_only`，真库逐文件运行全过、无残留；S20 / K1-D4 金丝雀（只读或回滚）补 `pg_only`；D4-26 live 用例（往默认的真实重药安徽写在线编辑产物）改为 `D4_E2E_LIVE=1` 显式开启。`d2-sync` 退役门：删除本身从未执行（`d2_sync_router.py` / `useD2SyncBridge.ts` 都在，`GtOnlyOfficeSheet` 默认 forcesave 仍指 `/d2-sync/forcesave`），9 条删除后断言 strict xfail，相位自洽硬断言保留。`d3_07` 区①插 2 行临界点在 HEAD 上已 XPASS(strict)，摘标记转正向断言。
**验证**：386 个测试文件（D 相关 + 兄弟循环迁移 + `tests/formula_hub`）对干净 HEAD worktree：新增失败 0、修好 132。原 D 清单只剩 4 个 `_pg` 文件在不存在的库上报连接错误（K1-D4 金丝雀已补 pg_only、真库通过；task26 / task41 / d1_full_book 会写库，未在共享库跑）。磁盘变异 9 / 9 红（D3 审定表不挂 / 契约不读开关 / 受管清单漏审定表 / 工厂退回 capability_of / 注册表回 mapped / 模型回必填 / resolver 映射 index / 模板回修复前 / render-config 不过读授权门）；D0 dispatch 关掉 onlyoffice 改写后 2 / 3 红（白名单那条按设计不受影响），原先只红 1 条，补「六个 sheet 必须都在 + 无 override 非白名单 sheet 必须改写」后转红。
**待定 / 未做**：
- D6-1 原值按合同类型、减值按计提方式分行，模板两块都按计提方式 ⇒ 附注出现「按组合评估计提 余额 0 / 账面价值 −30,000」行；改要动契约与金标准，待拍板。
- D2 检查工作簿（`gt-d2-inspection`）与 D2 主 entry 共用宿主，只有主 entry 的「两侧未互通」提示，检查页签靠工具栏「在线编辑开发中」；接第二个 bridge 时要补自己的提示（task46 豁免会逼着删）。
- D4-26 live：重药安徽 D4 materialize 500 `excel_materialize_row_set_divergence[contract_static_row_below_insertion]`（10 个行身份要插行、契约在插入点下方有静态行），是 fail-closed 拒绝不是错数据，未诊断到具体表。
- `d2-sync` 退役的七项前置（OO 里程碑 STALE、默认 forcesave 端点、缺陷 A 反向锁、负向断言清册等）。
- C2~C15 是否补 `cycle="C"`（隐藏 C{n}-2 目录项）。
- D3-5「重要」阈值、附注零行、和平药房试算表不平（§12）。
- 【测试】项目留存的测试数据与还原脚本：`d2_copy.py undo`、`d1_notetype.py undo`、`d567_seed.py undo`、`aje_dims.py` / `aje3_dims.py`（AJE 维度）、`d3_test_backup.json`。
