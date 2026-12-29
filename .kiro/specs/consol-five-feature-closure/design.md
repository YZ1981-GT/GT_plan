# 合并五项功能闭环 · 设计

## 0. 总体

五项共用同一条正式结果链：`consol_operation`（一次合并运行）→ `report_generation_run`（每节点一个报表运行，存 `rows_json`）→ 正式视图 / 导出。改动按这条链从下往上做：先让运行能按节点产出（R2），再让读取能接受过期运行（R1），现金流抵销进入求值内核后自然进入所有运行（R3），最后补底稿和右键（R4、R5）。

不需要建表：`report_generation_run` 唯一索引是 (operation_id, revision, project_id, node_key)，`consol_artifact` 唯一索引是 (report_run_id, kind, node_key)，都已能放节点级行。唯一的迁移是给抵销分录类型枚举加一个值（§3.2）。

## 1. R1 过期结果可查看

### 1.1 后端

`resolve_published_operation_run` 增加关键字参数 `allow_stale: bool = False` 与 `node_key: str | None = None`：

- `allow_stale=False`（默认）：行为完全不变，最近一次全量操作非 `succeeded` 或运行非 `succeeded` 都返回 None。
- `allow_stale=True`：操作状态接受 `succeeded | stale`，运行状态接受 `succeeded | stale`；其他状态（running / failed / superseded）仍返回 None。
- `node_key` 给定时运行查询加 `ReportGenerationRun.node_key == node_key`，不给时取根节点运行（`operation.result_refs` 里的根运行，与现状一致）。

`published_report_payload` 是唯一传 `allow_stale=True` 的调用方。返回体在现有 `run` / `rows` 外加：

```
stale: bool                 # 运行或操作状态为 stale
stale_reason: str | None    # 运行 error / 操作 errors 中最近一条 INPUT_VERSION_CHANGED 等原因的中文说明，取不到用 STALE_RUN_MESSAGE
stale_at: str | None        # 运行 updated_at
download_allowed: bool      # = not stale
```

其余调用方保持严格（不传参数）：`reserve_artifact` / `generate_reserved_artifact`、合并底稿创建（`routers/consol_report.py`）、就绪度（`consol_readiness_service`）、快照 `_capture_lifecycle`、签字封存 `seal_operation_for_signoff`、归档 `consol_archive_provider`、交付件 `deliverable_readiness_sources`。新增 AST 守卫：全仓 `allow_stale=True` 只允许出现在 `published_report_payload` 一处（变异：任一严格调用方加上该参数即红）。

`latest_run_is_stale` 加 `node_key` 过滤，用于「从未有成功运行」与「有过期运行」的提示区分。

### 1.2 前端

`useConsolContentLoaders.ts` 正式视图加载：响应带 `stale: true` 时照常渲染行，另存 `publishedStale = { reason, at }`。`ConsolidationIndex.vue` 报表区：

- 标题旁 `el-tag type="warning"`「已过期」；表格上方 `el-alert`（不可关闭）显示原因与「更新合并结果」按钮（只读身份不显示按钮）。
- 导出 Excel / 合并底稿 / 附注 Word 按钮 `disabled` 且 tooltip「结果已过期，更新合并结果后才能导出」。
- 409 仍按「暂无正式结果」处理（只剩从未成功的情况）。

## 2. R2 中间层合并户发布与导出

### 2.1 节点报表结果

新增伴生模块 `consol_node_report_run.py`（`consol_report_run_service.py` 已 750 行，不再往里加）：

```
async def node_report_results(db, project_id, year, *, basis, node_key, standard) -> dict[str, list[dict]]
```

返回与 `ConsolReportService.generate_consol_reports` 相同形状的 `results`（每行 row_code / row_name / row_number / indent_level / is_total_row / current_period_amount / prior_period_amount / formula_used / blank_reason）。本期数 = 该节点 `MEASURE_CONSOLIDATED` 度量经 `node_report` 求值；上年数 = `consol_report_view_service.prior_node_values`。

口径一致性（R2.7，实施时核实后定）：本期数两者同一求值（`report_values` + 该节点合并度量，全部报表行一起算）。上期数无法与根节点同源：根节点取上年合并项目 `financial_report` 当前槽位（只存根节点），中间层在上年没有落库值，只能按上年企业树同一节点重算 —— 这与节点「预览」上期列是同一实现（`prior_node_values` 拆出 `load_prior_view_context` + `prior_values_from_context`，一次运行只装载一次上年上下文），即中间层正式与预览一致。上年无合并项目 / 树上无该节点 / 口径不同 ⇒ 留空并写原因。

`materialize_consol_node_report_run(db, project_id, year, *, operation_id, operation_revision, node_key, basis, ...)`：流程同根节点物化（行锁取已有运行 → building → 计算 → canonical → digest → succeeded），但：

- 不读写 `financial_report`，不写 `write_consol_formula_audit`（公式审计是项目级当前槽位语义）。
- `account_amounts` 用该节点的合并度量。
- `node_key` 必须是树上非根、有下级的合并节点，否则 `ReportRunError("NODE_NOT_PUBLISHABLE")`。

### 2.2 运行编排

中间层节点集合 = `iter_nodes(basis.tree)` 中 `node.children` 非空、`node.kind` 为汇总、且不是根的节点（树序）。

- 全量刷新步骤 5（`consol_cascade_refresh_service` 报表步骤）与审批推送（`consol_push_service` 报表段）在根节点物化之后，逐个物化中间层节点，同一事务、同一 operation revision。任一节点失败按现有报表步骤失败处理（整步回滚）。
- `result_refs` 新增 `node_report_run_ids: {"<project_id>": {"<node_key>": "<run_id>"}}`；`consol_operation_runner` 组装 refs 的两处（push、refresh）一起改。
- `_operation_references_run` 认 `report_run_id` / `report_run_ids[project_id]` / `node_report_run_ids[project_id][node_key]` 三处之一。
- `compensate`（`consol_operation_stale_service`）标过期时覆盖本操作全部节点运行（按 operation_id + revision 批量更新，不只根运行）。
- 单层树中间层集合为空，不产生任何新运行（R2.8）。

### 2.3 读取与导出

- 路由 `routers/consol_report.py` 正式视图删掉 `NON_ROOT_PUBLISHED_UNSUPPORTED`，把 `node_key` 传给 `published_report_payload`；无该节点运行时 409「该节点还没有正式结果，请更新合并结果」。
- `reserve_artifact`：`report_excel` 接受节点运行（`rows_json` 已是节点数据）；`consol_workpaper` 仍要求根节点，报 `NON_ROOT_ARTIFACT_UNSUPPORTED`，文案改为「合并工作底稿只针对集团整体导出」。
- 附注 Word：`consol_note_export_adapter.load_root_consol_records` 拆出 `load_node_consol_records(node_key)`，范围走 `resolve_node_scope`；根节点调用保持原入口。中间层导出前同样要求该节点运行未过期。
- 前端：`ConsolidationIndex.vue` 去掉非根节点禁用「正式」与强制预览；`useConsolContentLoaders.ts` 正式视图请求带 `node_key`；中间层节点隐藏「导出合并底稿」「签字封存」或置灰说明。

## 3. R3 现金流抵销

### 3.1 求值方式（方案 B）

现金流量表没有科目，不进 `CalcBasis` 的科目度量。新增平行的「行度量」：

```
CalcBasis.cf_leaf: dict[node_key, dict[row_code, Decimal]]   # 数据节点：单体项目现金流量表本期数
CalcBasis.cf_elims: dict[node_key, dict[row_code, Decimal]]  # 差额节点：已审批内部现金流抵销对各行的影响（已带符号）
```

`node_cf_measures(basis)` 与 `node_measures` 同样后序遍历：数据节点 `individual = consolidated = cf_leaf`；差额节点 `elim_trade = consolidated = cf_elims`；汇总节点各度量 = Σ 子节点。其余度量（adjustment / elim_equity）为空。

报表求值入口 `node_report` / `report_values` 增加可选 `row_seeds: dict[str, dict[row_code, Decimal]]`（按度量），只对 `cash_flow_statement` 且**行本身没有公式**的行注入种子值；有公式的小计行照常按 `ROW()` 汇总种子行。`report_values` 已有 seed 注入机制，扩展而不是另写。

所有求值调用方（`trial_view`、`breakdown_view`、正式物化根节点与节点、`entry_drill_rows`）统一由一个 helper `measures_with_cf(basis, node_key)` 取科目度量 + 行种子，避免有的地方带现金流、有的地方不带。

### 3.2 分录

- 迁移 `V299__elimination_entry_type_internal_cashflow.sql`：`ALTER TYPE eliminationentrytype ADD VALUE IF NOT EXISTS 'internal_cashflow';`，同文件不使用新值；`R299` 说明枚举值不可删除、回滚只能停用。ORM 枚举同步加成员。
- 新来源 `ORIGIN_INTERNAL_CASHFLOW = "ws_internal_cashflow"`（标签「内部现金流量」），`ORIGIN_ENTRY_TYPES[...] = ("internal_cashflow",)`，`ENTRY_TYPE_LABELS["internal_cashflow"] = "内部现金流量抵销"`；前端 `elimSourceGroups.ts`、`consolidationApi.ts` 的 `WorksheetOrigin` 同步。
- 分录行 `lines`：`account_code` 写现金流行次编码（如 `CFS-002`），`account_name` 写行名，另加 `"domain": "cash_flow"`。借贷约定：流入行记借、流出行记贷，金额相等 ⇒ 分录借贷平衡（满足现有校验）。行影响 = `(借 − 贷) × 行方向`，流入行方向 −1、流出行方向 +1 ⇒ 两行都减少该笔金额（R3.4）。
- 行方向由模板顺序推出：「现金流入小计」之前的明细行为流入、「流入小计」与「流出小计」之间为流出（每个活动段重复）；推导函数单测对国企 / 上市两版模板全部明细行给出方向，推不出的行不出现在下拉里。
- `CalcBasis` 装载分录时，`entry_type == internal_cashflow` 的分录**不进** `elim_totals`（科目口径），只进 `cf_elims`（R3.7）；守卫：含此类分录时科目差额表、科目平衡检查结果与不含时完全相同。
- 草稿 / 待审批分录只进 `draft_basis`，与其他类型一致（R3.3）。

### 3.3 内部现金流抵消表

- 前端 `InternalCashFlowSheet.vue`：项目下拉改为从后端取本项目合并现金流量表明细行（按方向分「付款方项目 = 流出行」「收款方项目 = 流入行」），行存 `payerItemCode / receiverItemCode`，显示行名；旧数据只有名称时按行名精确匹配补编码，匹配不到标红「请重新选择项目」。企业列沿用内部往来 / 内部交易页签的存法（企业名称，「母公司」= 根企业），后端用同一个 `_code_of` 按名称对到企业代码（实施时定：与另外两张表保持一致，不单独改存代码）。
- 删除本地 `generatedEntries` 预览与 `entries-changed` 事件；生成走与其他三类同一套预览 → 生成（`worksheet-preview` / `worksheet-generate`，preview_token）。
- 后端 `consol_worksheet_group_builder` 新增 `internal_cashflow` 分支：每行一笔分录；付款金额 ≠ 收款金额时按较小金额生成，预览行带 `diff = {payer, receiver, difference, used}`，预览汇总 `diff_rows` 列表；生成端点在存在差异行时要求请求体 `confirm_diffs: true`，否则 428「有 N 行付款与收款金额不一致，请确认按较小金额抵销」；前端预览后若 `diff_rows` 非空先弹 `ElMessageBox.confirm` 列出各行差异，确认后带 `confirm_diffs` 生成。企业不在树上、项目编码失效、任一方金额为空列为跳过。分录归属节点用现有 `suggest_branch_entity`（两家企业的最低公共合并节点的差额节点）。`origin_key` 用行序号 + 企业 + 项目编码，重复生成按来源替换草稿。
- 原去重缺陷随本地预览删除而消失；后端以 `origin_key` 唯一，不会把不同企业的同项目合并（R3.8，测试覆盖）。

### 3.4 个别数来源

`cf_leaf` 从每个数据节点对应单体项目的 `financial_report`（`report_type = cash_flow_statement`，未删除，本年度）读 `current_period_amount`。单体项目的现金流行次编码与合并模板同属一套 `CFS-xxx`（国企 / 上市各自一套）；合并项目准则与单体准则口径不一致（国企合并 vs 上市单体）时按行名映射，映射不到的行计入就绪度提示「某企业现金流量表行次与合并模板对不上，未计入」，不静默丢。

真实集团单体现金流量表目前全 0 ⇒ 真库验收时给参与抵销的子企业单体现金流量表明细行写【测试】数（先备份这些 `financial_report` 行，验完按备份还原），才能看到个别数、抵销、合并三列都有数。

## 4. R4 合并工作底稿

- **底稿壳自动建立**：`consol_worksheet` 生成端点（`worksheet-generate`）与工作底稿页首次加载数据的写入口（保存页签）在 edit 权限下调用 `ensure_consol_workpaper_shell`（已幂等）。只读读取不调用。前端无业务调用方的 `ensureConsolShell` 删除或改为调用新入口（二选一，以 grep 结果定）。
- **编制表导出**：`collect_workpaper_payload` 的「编制表」按页签输出：每个页签一个 sheet，列头取页签列定义的中文表头（后端维护一份与前端 `CF_COLS` 等同源的列清单，放 `consol_worksheet_columns.py`，前端导入导出模板改读该清单的 JSON 接口，避免两份），金额两位小数，空页签不出 sheet。
- **自动生成去重**：`auto-generate` 端点按 (origin, origin_key) 替换未审批草稿；已审批分录不动，冲突时在预览里列出。
- **端到端用例**（一次性 PG 库，`GT_REQUIRE_PG=1`，跑完 DROP）：两层树（根 → 中间层 → 叶子 ×2 + 根直属叶子 ×1），四类页签各一行 → 预览 → 生成 → 提交 → 审批 → 推送 → `post-elimination` → 正式报表（根 + 中间层）→ 报表 Excel、附注 Word（中间层）、合并底稿（根）导出 → 改一家叶子审定数 → 正式视图过期可看、导出被拒 → 更新合并结果 → 恢复。
- **16 页签浏览器验收**：无头脚本（前端 node_modules 的 playwright），逐页签保存 → 刷新回显 → 模板导出 / 数据导出 → 可生成的页签预览；证据写 `tmp_consol_five/ws_e2e.json`。
- **真实集团验收**：只读备份 `consol_worksheet_data`、`elimination_entries`、`consol_operation`、`report_generation_run`、`consol_artifact`、`working_paper`（A3-CONSOL）、`financial_report`（76fecd78）到 jsonl；填写【测试】行 → 全链路 → 核对 → 按备份逐表还原 → 指纹比对 0 差异。抵销分录软删后要连审计链以外的行一起还原；运行与操作行是新增行，还原 = 删除本轮新增行后再跑一次「更新合并结果」回到原状态。

## 5. R5 右键对齐

### 5.1 对照表

| 单体报表右键 | 合并报表 | 做法 |
|---|---|---|
| 复制 / 求和 / 比较 / 查看公式 / 数字信任度 | 已有 | 不动 |
| 查看穿透 | 已有（汇总穿透） | 不动 |
| 数字溯源 | 已有 | 不动 |
| 查看调整明细 | 本次补「查看抵销分录」 | `GET /consolidation/worksheet/drill/entries?measure=consolidated&row_code&node_key` |
| 查看合并明细 | 本次补「查看各企业构成」 | `child_contributions`；前端 `toRow` 保留 `project_id` / `node_key`，行上「打开单体报表」跳 `ReportView ?tab=&highlight=` |
| 跳转附注 | 本次补「跳转合并附注」 | `noteSequenceMap` 取章节，反查 `consolNoteTree`，切到合并附注页签并定位 |
| 附注引用我 | 不适用 | 合并附注不按报表行反查引用；在跳转合并附注里给出章节即可 |
| 打开对应底稿 | 本次补「打开合并底稿页签」 | 用该行该节点抵销分录的 `origin` 决定页签（权益→模拟权益法、往来→内部往来、交易→内部交易、现金流→内部现金流）；多来源弹选择，无来源提示「该行没有来自底稿页签的抵销分录」；`ConsolWorksheetTabs` 暴露 `requestSheetChange` |
| 查看公式来源 | 本次补 | `CellFormulaDetail`（module REPORT）+ `navigateCellDetailUri` |
| 高级查询（试算行） | 本次补「高级查询（按企业）」 | `QueryDetailEntry` / `buildQueryEntry` 加 `target.project_id` 覆盖，从「各企业构成」里点某企业后进入 |

| 单体试算右键 | 合并试算 | 做法 |
|---|---|---|
| 单元格级选中 / 求和 / 比较 | 本次改为单元格级 | `@cell-contextmenu`，列 key → 度量 |
| 查看明细 | 按列分派 | individual → 各企业构成；elim_equity / elim_trade / adjustment → 分录穿透（对应度量）；consolidated → 汇总穿透；consolidated_with_drafts → 含草稿分录穿透 |
| 数据溯源 / 打开底稿 | 走上表同名项 | 同报表 |
| 切换借贷方向 | 不适用 | 合并试算按报表行，无科目方向切换 |

| 单体附注 | 合并附注 | 做法 |
|---|---|---|
| — | 本次补「查看各企业单体附注」 | 取该节点数据企业列表，选企业后跳 `standaloneNoteRoute`（`?section=&table_index=`） |

### 5.2 单体定位参数

单体试算 `TrialBalance.vue` 读 `?account_code=`：加载后滚动到该科目行并高亮（`highlight_row` 同义参数一并认）。补一个路由参数守卫用例。

### 5.3 前端结构

`ConsolidationIndex.vue` 已 2664 行（白名单 2644 上下）。新增菜单动作放伴生 composable `useConsolCellActions.ts`（报表与试算共用：分录穿透、各企业构成、跳附注、跳底稿页签、公式来源、高级查询），`ConsolidationIndex.vue` 只加菜单项与调用；`ConsolTrialBalanceTab.vue` 改 `@cell-contextmenu` 并 emit `(event, row, measureKey)`。

## 6. 测试与验证

| 层 | 内容 |
|---|---|
| 后端单测 | allow_stale 两向；节点物化（两层树）；refs 三处认运行；compensate 覆盖节点运行；行方向推导两版模板；cf 求值（个别 / 抵销 / 合并 / 小计）；科目口径不受现金流分录影响；生成器差异行跳过与去重 |
| 守卫 | `allow_stale=True` 只一处；根节点 `node_report_results` 与 `generate_consol_reports` 对拍；中间层集合为空时运行数不变 |
| PG 端到端 | §4 两层树全链路（一次性库） |
| 前端 vitest | 过期横幅与导出置灰；节点正式视图请求带 node_key；试算列分派；跳转参数；现金流项目下拉按方向 |
| 浏览器 | 76fecd78：过期可看、右键各项、16 页签、现金流抵销进试算；两层树只在 PG 用例验证 |
| 回归 | 对 HEAD worktree 同条件差集新增红 0；变异每个需求至少一条 |

## 7. 风险

- 节点运行数随树规模增长：每个中间层节点一次 `node_report` 求值（毫秒级，复用同一 basis），不额外读库；上年数若需逐节点读库，按批取一次。
- `report_values` 种子扩展影响所有报表求值：只在 `cash_flow_statement` 且无公式行生效，其他报表类型种子为空时代码路径与现状一致，用对拍测试守住。
- 枚举加值不可回退：迁移只加值，代码不引用前该值无害。
- 真库验收写共享库：严格备份 + 还原 + 指纹比对；运行 / 操作行只增不改，还原后再跑一次刷新。
