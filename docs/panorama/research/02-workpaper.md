# 02 — 底稿域研究简报（生成/公式/附注/合并/导出全链路）

> 研究方法：实证源码阅读。所有数字/参数标注来源文件与行号；基线已核实项注明"实测"。
> 研究范围：底稿生成 → 公式引擎 → 渲染 → 附注联动 → 合并报表 → 导出全链路。未读 `.env`。

---

## 0. 域规模（实测核对）

| 资产 | 基线 | 实测 | 差异说明 |
|------|------|------|---------|
| `backend/wp_templates/` | 473 模板 | 484 文件（xlsx/xlsm 368 + docx 111 + 其他） | A:97 B:137 C:36 D:18 E:5 F:18 G:15 H:11 I:6 J:3 K:17 L:9 M:10 N:5 S:90 + `_reference`:6 |
| `backend/data/wp_fine_rules/` | 347 JSON | 344 JSON | 微调 3 个；字段：`wp_code/name/version/cycle/sheet_rules/cross_references/audit_checks` |
| `gt_template_library.json` | 363 条 | **331 条**（文件内 `total_count=331`，v2025-R1，`scan_source: wp_templates`，自动扫描生成） | 基线口径为旧版 |
| `wp_account_mapping.json` | 206 条 | **1025 条** mappings（1025 个唯一 wp_code，v2025-R5，五级映射 `wp_code→account_codes→report_row→note_section_soe/listed`） | 基线为早期子集口径 |
| `formula_presets_seed.json` | 876+ 条 | **1433 条** presets（v2025-R1） | 增长 |
| 公式引擎类型 | 10 种 | 10 种全数注册（另有 ROW/SUM_ROW/REPORT/COUNT_LEDGER/PLACEHOLDER + 数学逻辑函数） | 见 §2 |
| `RENDERER_DISPATCH` | — | **171 个键**（`routers/wp_render_strategies/__init__.py:170-343`） | 实测 |
| `VALID_COMPONENT_TYPES` | — | **226 个**（`services/wp_classification_service.py:24`） | 实测 |
| 附注模板 | soe 14章170节 / listed 17章185节 | **soe 190 sections / listed 206 sections**（顶层 `sections[]`，字段含 `section_id/section_number/section_title/account_name/tables/text_sections/check_presets/wide_table_presets/auto_numbering/lock_number`） | 平铺结构非 chapters 嵌套 |

---

## 1. 底稿完整生命周期

```
模板注册 → 指派 → 生成 → 预填 → 编制 → 提交复核 → 复核 → EQCR → 签名 → 归档
```

| 步 | 环节 | 服务/函数 + 路径 | 机制要点 |
|----|------|-----------------|---------|
| 1 | 模板注册 | `backend/wp_templates/`（A–S 循环分目录 xlsx+docx）+ `data/gt_template_library.json`（自动扫描索引，v2025-R1）+ `wp_template_metadata` 表（179 主持码+24 子表=203 条，architecture.md 实测） | 三层模板体系：事务所默认→集团定制→项目级应用；`wp_template_registry` 表（V113，184 主底稿，cycle CHECK A~N+S，account_codes GIN） |
| 2 | 指派 | `services/procedure_service.py::init_from_templates`（每 wp_code 一条 `ProcedureInstance`）、`routers/assignments.py`、`batch_assign_strategy.py` | 可见性 fail-closed：`wp_visibility/visibility_query.py::visible_wp_index_ids`（lead/assignee/reviewer grants ∩ scope_cycles），未委派统一 404 |
| 3 | 生成 | `services/workpaper_generation_service.py:24::ensure_working_paper`（先查后建幂等，`uq_working_paper_project_index`）；入口 `POST /api/workpapers/generate-from-index`（`routers/wp_render_config.py:528`）+ 程序指派触发（architecture.md 实测）；openpyxl 建占位 xlsx 至 `storage/projects/{pid}/workpapers/{cycle}/{wp_code}.xlsx`；事务内原子绑定程序行任务（`PROCEDURE_ROW_TASKS_ENABLED` 默认 False） | 编制状态机 `WpFileStatus`（`models/workpaper_models.py:62`）：draft → edit_complete → under_review → revision_required → review_passed → archived |
| 4 | 预填（双路径） | 生成时：`services/wp_template_init_service.py::init_workpaper_from_template / prefill_workpaper_xlsx`（:556 读 `data/prefill_formula_mapping.json`，实测 306 条 mappings）+ `wp_generate_file.py::materialize_workpaper_file`；编辑时：扫 xlsx 内嵌 `=TB()/=WP()` 公式执行 | 公式位 `{wp_code}|{sheet}|{cell}`（`formula_settings/domain_stores.py::wp_slot`）；Tier B 预填范式 `_build_adjudication_prefill`（各 render 策略文件，如 `_f2_inventory_main.py:225`）+ 灰度开关 `{X}_FOUR_TABLE_EXTRACTION_ENABLED`（`core/config.py:426` 起，D_CYCLE/F2 默认 False，H1=True） |
| 5 | 编制 | 结构化数据存 **`checklist_responses` 表（裸 SQL 无 ORM，`core/schema_drift_detector.py:230` 确认）**：`wp_id + item_id` 一行，`conclusion/remark` 双列；`routers/checklist_responses.py` 批量 UPSERT + CAS（`checklist_response_cas.py`） | 前端数据流：TB → `useXFormData.loadAll()` → allResponses Map → computed 链（不走 API）→ `EventBus('substantive:adjudicated')` → TB 回写（architecture.md）；Excel/Word 结构↔docx 双向 sync（`a171/a176/a177_docx_sync.py`） |
| 6 | 提交复核 | `POST /working-papers/{wp_id}/submit-review`（`routers/wp_review_router.py:193`，5 项门禁）；批量 `wp_batch_ops.py:140` | 复核任务状态 `WpReviewStatus` 4 级（`workpaper_models.py:75`：pending_level1~4 各 in_progress/passed/rejected） |
| 7 | 复核 | `services/wp_review_service.py`（批注状态机 open→replied→resolved；`is_reject=True` 自动建 `IssueTicket`，工单失败不阻断）；`review_conversation_service.py`；单元格级 `cell_annotations annotation_type='review_mark'` 聚合（`routers/wp_review_status.py`） | 复核对话宿主挂 `GtWpReviewDialogHost`（Runtime Boundary，architecture.md） |
| 8 | EQCR | `services/eqcr_service.py`（= `EqcrWorkbenchService` + `EqcrDomainService` 组合）；影子计算 `eqcr_shadow_compute_service.py`（Redis 限流 `eqcr:shadow:{pid}:{date}` + `consistency_replay_engine(caller_context='eqcr')` 独立取数对 diff）；判定端点 `routers/wp_eqcr_evaluation.py`：`EqcrVerdict ∈ {sufficient, needs_supplement, major_concern}` | QC 自检：`qc_engine.py` 14 条规则（5 阻断+8 警告+1 提示）；`workers/qc_rating_worker.py` 每月 1 日凌晨算上月快照存 `project_quality_ratings` |
| 9 | 签名 | `services/sign_service.py`：三级电子签名（用户名+密码/手写/CA）；R5 状态机联动 **order=4 EQCR 签字 → `eqcr_approved`，order=5 归档签字 → `final`**；签发一致性清单 `signoff_checklist_service.py`（每项独立 SAVEPOINT，失败即 blocking fail-closed） | 独立性声明走 `independence_signing_service.py` + `a1-11-signing-form` 组件 |
| 10 | 归档 | `services/archive_orchestrator.py` 5 步串行：**gate（`archive_gate` 就绪+完整性）→ package（`archive_package_builder`，manifest_hash+sha256）→ push_to_cloud（可选）→ lock（项目+未删底稿改已归档）→ purge_local（可选软删）** | 断点续传：从 `section_progress` 第一个未成功步骤继续；归档包数据含 `parsed_data + checklist_responses`（`archive_package_builder.py:163`） |

**Lifecycle flowchart 见 §8.1。**

### 1.1 生命周期支撑子系统（实测）

- **精细化规则**：`data/wp_fine_rules/` 344 个 JSON（A级 77 有 layout+key_rows+detail_discovery+cross_references+audit_checks；C 级 270 仅 audit_checks——architecture.md 数字）；API `/api/wp-fine-rules`（cycle/quality 过滤）+ `/summary` + `/system-map`；key_rows 只定义结构性行（合计/小计/差异数），明细行由 `detail_discovery`（mode=auto, start_row→before_first_total）按企业数据动态识别。
- **四式联动**：Excel + HTML + Word + structure.json（权威数据源）；EventBus（debounce 500ms）串联 调整→试算表→报表→附注→底稿；全局联动 Unified Linkage Bus + 统一依赖图 46K 节点/36K 边 + Stale Propagation Engine BFS（`linkage_graph_builder.py` 解析 prefill_formula_mapping → TB/ADJ/WP/PREV 边；`formula_reverse_index.py` 反向索引）。
- **可见性/委派**：`wp_visibility/` 43 文件——`visibility_query.py`（grants ∩ scope_cycles）、`delegation_transaction.py`（撤权与 policy epoch 同事务）、`invalidation_dispatcher.py` + `workers/invalidation_dispatcher_worker.py`、`wp_bound_gate.py`（`enforce_wp_gate` 读侧授权，render-config :615 实测调用）、`epoch_cache.py`、`action_matrix.py`；历史授权真源 append-only `workpaper_delegation_history`。
- **版本链**：`version_line_service.py` / `version_trail_service.py`（前端 GtWpVersionTrail 抽屉 + 自动快照 `scheduleAutoSnapshot`）；`wp_export/version_manager.py` 导入归档旧版；a16/b5/a17.5/a21-a25 专属版本 selector。
- **调整分录汇聚**（V124/V125/V127）：底稿级 `checklist_responses` JSON → 前端 `useAdjustmentCentralSync.syncToCentral()` 显式推送集中 `adjustments` 表；幂等 `source_ref={wp_id}:{item_id}`、`origin='workpaper'` 隔离；recalc 加 `origin != 'workpaper'` 过滤消除双计；协作状态机 `adjustment_collaboration`（pending→acknowledged→contributed→confirmed，活跃时 409 COLLABORATION_LOCKED）；错报 ≠ 调整（`a13:push-misstatement` → `unadjusted_misstatements`，`useA13MisstatementBridge` 5s 去重）。
- **程序裁剪**：`GET /api/b50/scope-accounts`（试算表非零科目 + cycle_for_account）数据驱动智能裁剪，取数失败 fail-safe 不裁；子科目精度 `procedure_trim_scope.py`（`account_package_registry` + `procedure_trim_account_map.json`）。
- **附件关联**（V133 收敛）：权威真源 `attachment_working_paper` M:N 链表 + `uq_awp_attachment_wp`；`ensure_wp_link` 幂等；反查三源去重（链表∪reference∪函证）；C3 opaque-locator 单一真源 `attachment_locator.py::project_attachment_locator`（禁泄露绝对 file_path）。

---

## 2. 公式引擎架构：单内核 + 三层（ADR-FORMULA-001/002）

### 2.1 三层分责（`docs/adr/ADR-FORMULA-001-single-kernel-three-layer-architecture.md`）

| 层 | 职责 | 实现 |
|----|------|------|
| **L1 内核** | 唯一报表 DSL 求值/解析/校验；纯函数无 DB/async | `services/formula_engine.py`（2046 行实测）：`execute(formula, ctx) -> FormulaResult(value/errors/warnings/trace)`；递归下降 AST（`_execute_ast`）+ regex 双路（`_execute_regex`）+ 并行对照（`_execute_parallel`）；`FunctionRegistry` 插件注册（:938 起）；`validate_formula` |
| **L2 编排** | async 批量取数 → 构建 `FormulaContext` → 调 L1 | `services/report_engine.py`（`ReportEngine.evaluate_formula`）；新增统一执行链 `formula_runtime/coordinator.py::FormulaRuntimeCoordinator`（收集定义→ACNR 批量 resolve→`FormulaValueLoader.load_many`→`engine.execute_batch`→产出 mutation plan 不提交） |
| **L3 取数适配** | `AmountResolver` Protocol（`resolve_tb/resolve_sum`），新增数据源=实现一个 Resolver | `TrialBalanceResolver`/`ConsolTrialResolver`（ADR-CONSOL-101 首建） |

**迁移执行手册**在 ADR-FORMULA-002：4 引擎对照基线 `tests/test_formula_engine_baseline.py`；收敛排除项：`cell_formula_evaluator.py`（Excel `=A1+B2` 语法域，永不并入）、`note_formula_engine.py`（8 类 Validator 非 evaluator）。**唯一函数目录** = `services/formula_function_catalog.py`（ADR-FGR-01：`FunctionSpec.engines ∈ {l1, note, cell}`，前端 `formulaFunctionCatalog.ts` 由生成器产出）。

### 2.2 基线 10 种公式类型（`formula_engine.py` `_REGISTRY` :941-959, :1016-1017 实测）

| 类型 | 语法 | 取数源 | 执行器/handler |
|------|------|--------|---------------|
| TB | `TB('科目','列名')` | `trial_balance` 指定科目指定列 | `_handle_tb`（:941）+ `TBExecutor` |
| SUM_TB | `SUM_TB('起~止','列')` | 前缀/区间科目求和（`TB('父码')` 走 `LIKE 'code%'` 含子科目，architecture.md） | `_handle_sum_tb` + `SumTBExecutor` |
| WP | `WP('底稿','列') / WP('底稿','表','锚点')` | 底稿 `parsed_data`；两参中文列名映射 `WP_COLUMN_KEYS`（:1803：审定数→audited_amount 等）；三参 D2-3 走 `NestedTableService`（bad_debt_detail_rows，:1826 `_resolve_d23`）；三参 A1 委托 ACNR `read_formula_cell`（:1917） | **`WPExecutor`**（:1811）+ `NOTEExecutor` |
| AUX | `AUX('科目','维度'[,'项'],'列')` | `tb_aux_balance` 按维度冗余存储（GROUP BY 校验铁律） | `_handle_aux`（:944） |
| PREV | `PREV('科目','列') / PREV('底稿','表','字段')` | 上年同期；三参形式 URI 归一为 `wp://…#语义名` | `_handle_prev` + `PREVExecutor` |
| ADJ | `ADJ('科目','aje_net\|rje_net')` | 调整分录净额实时汇总（调整类型必填，禁止静默省略） | `_handle_adj`（:947） |
| LEDGER | `LEDGER('科目','方向'[,'范围'])` | `tb_ledger` 序时账发生额（方向只认 debit/credit/借/贷；未取数报错不代 0） | `_handle_ledger`（:967） |
| NOTE | `NOTE('章节','行'[,'列'])` | 附注 `table_data` | `_handle_note`（:945）+ `NOTEExecutor` |
| TB_AUX | `TB_AUX('科目','维度','列')` | 辅助维度汇总 | `_handle_tb_aux`（:992） |
| LEDGER_DETAIL | `LEDGER_DETAIL('科目'[,'期间'][,'金额条件'])` | 序时账明细筛选（明细超上限报错） | `_handle_ledger_detail`（:980） |

另有：引用类 ROW/SUM_ROW/REPORT（跨报表）、COUNT_LEDGER/PLACEHOLDER（底稿取数）、数学逻辑 ABS/ROUND/MAX/MIN/IF。**引擎三套**（catalog 实测）：`l1` 内核（报表/试算明细/表间审核/中央执行/底稿公式/推送共用）、`note` 附注执行器（专属 PRIOR/AGING/REGION）、`cell` 底稿单元格求值器（Excel 语法独立域）。

### 2.3 自定义公式 `wp_formula` 表与 `wp://` URI

- **表结构**（`models/workpaper_models.py:845` `WpFormula`，V052 建、V100/V104/V163/V178/V199 列演进）：`project_id + wp_id + sheet_name + target_cell + expression` 唯一键 `uq_wp_formula_wp_sheet_cell`；`formula_type ∈ {auto_calc, logic_check, reasonability}`；生命周期 `lifecycle_state ∈ {saved, validated, executing, succeeded, failed, stale, rolled_back}`；`definition_version/definition_hash/last_computed_at`；`refs JSONB` 规范化引用禁裸字符串；稳定键 `(wp_id, stable_sheet_key, row_key, field_key)` 双写过渡；`formula_source ∈ {preset, custom, reference}`。
- **服务**：`services/wp_formula_service.py::WpFormulaService`（定义 hash + 所有权 + 版本冲突 `FormulaVersionConflict`）；写侧守卫 `formula_settings/domain_stores.py::checked_wp_definition`（ DAMAGED/BLOCKED 状态分类，known = `_REGISTRY ∪ PREFILL_FUNCTIONS` 13 函数）。
- **`wp://` URI 语法域**（`services/acnr/grammar.py:173-230` 实测）：**standard** `wp://{parent}/{sheet_name}#{cell|语义锚点}`（3 参 `WP('D2','明细表D2-2','E100')`）、**custom_flat** `wp://{wp_code}/{cell}`（2 参 `WP('CUST-01','B7')`，编码在目录内唯一才成立 `acnr/catalog.py:631`）；legacy `wp://source#cell` 仍解析；`address_registry.py` 登记 WP 域坐标，失效经 `touch_wp_registry`。
- **公式来源三层**（wp 域，architecture.md + `formula_settings/wp_effective.py` 优先级）：① `wp_formula` 用户行 ② **surfaced 只读条目**（`routers/wp_surfaced_*.py` 实测 11 个家族文件，从真实 composable 反查、分类取数/计算/logic_check、打 `sheet_codes` 归属）③ **extraction Tier A/B**。
- **预设库**：通用基线 `formula_presets_seed.json`（实测 1433 条）；自定义隔离 `formula_custom_presets.json`，`preset_library.build_preset_library` 把 custom 置于 seed 之前去重首胜；读时收敛 seed ∪ prefill ∪ check_presets ∪ wide_table 无 DB 表。
- **公式推送引擎**：`formula_push/engine.py`——一次运行=(项目,年度,触发来源)：规则过滤→读叠加层 overlay→源值/派生阶段三态判定→**CAS 写回底稿**（并发冲突整张回滚到保存点、附注本次不推）→写附注→`SSE formula.pushed`；写侧禁发 `WORKPAPER_SAVED` 防回环。
- **Tier A/B 四表取数**（architecture.md + `core/config.py:418-452`）：Tier A=固定类别审定表 `{cycle}_extraction_presets.json`（`data/d_cycle_extraction/d_cycle_extraction_presets.json`、`data/f2_extraction/f2_extraction_presets.json`）可编辑公式；Tier B=`_build_adjudication_prefill` render SQL 直查 + `_is_leaf` 叶子过滤防双算，只读溯源；铁律「宁缺勿造/手工优先 Persist_First/灰度默认关/口径统一 get_active_filter」。

### 2.4 公式管理三子系统（formula_management / formula_settings / formula_push）

| 子系统 | 文件数（实测） | 职责与关键模块 |
|--------|--------------|---------------|
| `formula_management/` | 48 | `engine.py`（公式管理引擎）、`preset_library.py`（seed∪prefill∪check∪wide_table 收敛）、`four_table_source.py`（Tier A/B 来源）、`adjudication_writeback.py`（审定表回写）、`cross_check_run.py`/`logic_check.py`（勾稽校验运行）、`refresh_scope_discovery.py`/`refresh_idempotency*.py`（刷新范围与幂等）、`reference_resolver.py`、`stable_key.py`、`function_support_matrix.py`（函数支持矩阵）、`reporting_instructions.py`、`gate_exemptions.py`、`delivery_export.py`（xlsx 交付导出） |
| `formula_settings/` | 72 | 双域存储 `domain_stores.py`（底稿域=全局 `formula_setting` + 系统预设 JSON + 项目层 `wp_formula`；合并附注域=`consol_note_formula` 模板级表 + `formula_setting`）、`effective.py`/`wp_effective.py`（生效解析，优先级：项目层>全局>系统预设）、`publish.py`/`propagation.py`/`propagation_status.py`（发布与传播）、`outbox.py`/`outbox_registration.py`（失效 outbox）、`stale_marks.py`/`wp_changes.py`、`validator.py`、`rollback.py` |
| `formula_push/` | 58 | `engine.py`（读值→三态判定→CAS 写底稿→写附注→SSE `formula.pushed`）、`rules.py`/`triggers.py`/`sources.py`、`owned_keys.py`（推送归属）、`note_writer.py`/`note_total_push.py`/`note_events.py`/`note_followup.py`（附注推送四件）、`state_store.py`/`results.py`/`persistence.py`、`durable_job_executor.py`（耐久任务）、`js_compat.py` |

**formula_runtime/**（18 文件，实测）：`coordinator.py`（FormulaRuntimeCoordinator 六步：收集定义→ACNR 批量 resolve+ownership 校验→`FormulaValueLoader.load_many` 构建 FormulaContext→`engine.execute_batch`→MutationIntents→adapters `prepare_many`→返回 mutation plan 不提交）、`contracts.py`、`typed_eval.py`、`source_scope.py`、`value_loader.py`、`outbox.py`。由 `formula_management/draft_refresh_orchestrator.py` 调用（Task 13）。

### 2.5 wp_scripts 与 surfaced

- **`wp_scripts/registry.py`**（实测仅 2 文件）：`run_extract(db, project_id, year, wp_code)` / `run_generate_explanation(...)` / `get_review_checklist(wp_code)` —— wp_code→脚本注册表，供 AI 生成解释与复核清单。
- **surfaced 公式**（`routers/wp_surfaced_*.py` 实测 11 个家族文件）：专属组件的取数/计算/勾稽公式只读呈现。铁律（architecture.md）：公式必从真实 composable 反查禁臆造；分类严格三种（取数/计算/logic_check）；每条打 `sheet_codes` 归属 ACNR 真实编码节点（`X-1`/`X-2`），非编码语义名归审定表 `{base}-1`；只读行必给非 null 稳定 id。

**底稿节点公式来源三层**（wp 域）：① `wp_formula` 用户行 ② surfaced 只读条目 ③ extraction Tier A/B；生效优先级 `formula_settings/wp_effective.py`：本项目 `wp_formula` > 全局 `formula_setting` > 系统预设 `prefill_formula_mapping.json`。

---

## 3. 底稿渲染管线

### 3.1 后端管线（`routers/wp_render_config.py:642::_get_render_config_impl`）

```
enforce_wp_gate（读授权）→ working_paper + wp_index（固化 audit_cycle/user_id 防 MissingGreenlet）
→ 模板版本 → WpClassificationService.get_classification（componentType 分类）
→ _maybe_custom_classifications（custom 底稿）→ 科目工作包聚合 resolve_package_sheets（account_package_registry）
→ scope 重定向（consolidated/parent_only → consolidation_hub；redirect-materiality）
→ per-sheet 循环：derive componentType → RENDERER_DISPATCH[component_type] 策略函数 → RenderContext(ctx) → sheet payload
```

- **componentType 分类**：`VALID_COMPONENT_TYPES` 226 个（实测）；`wp_code_overrides.json` 逐字表驱动 + `componentTypeContract.spec.ts` 前后端契约测试。白名单外的多 sheet sheet → 兜底 `onlyoffice-sheet`（:955-958）；G 前缀走 `apply_g_prefix_onlyoffice`；`force_component_type` 查询参强制指定渲染策略（:912）。
- **RENDERER_DISPATCH**（`routers/wp_render_strategies/__init__.py:170`，实测 171 键）：策略签名 `async def render(ctx: RenderContext) -> dict | None`；381 个策略文件按循环命名（`_d4_operating_revenue.py`、`_h1_fixed_assets.py`、`_s_checklist_sheets.py` 共享 S1/S8~S17 checklist 等）。工作簿级 renderer 单请求 memo（`_WORKBOOK_SCOPED_RENDERERS`，:915-942）；单 sheet 失败 rollback 不影响其他 sheet（:945-954）；`share_html_data` 去重同内容页签；`wp_metrics.observe_render_config` 计时。
- **auto_data_resolvers**（46 文件）：`_x_revenue.py` 等按循环注册 TB 取数 resolver，供策略取数（`_adjustments/_completion/_consol/_control_b/_misstatement_aggregation/_s_linkage` 等横切）。

### 3.2 前端管线（`components/workpaper/`）

- **四件套注册**（新循环必做，architecture.md）：① 后端 `VALID_COMPONENT_TYPES` ② 前端 `htmlRendererRegistry`（componentType→Vue 组件，`htmlRendererRegistry.ts` + `registry/entries/{core,forms,programs,confirmations,reports,specialized}` 六域分模块、`defineAsyncComponent` 懒加载、重复声明即抛错）③ 后端 `RENDERER_DISPATCH` ④ `account_package_registry.json`（sheet 清单=目录行顺序）。
- **GtWpRenderer.vue**（61KB）：顶层 componentType 分发容器（overlay 模式，loading/error 蒙层覆盖不 v-if 守卫）；**Runtime Boundary**：setup 中 `useWorkpaperScaffold` 一次 + provide 8 项能力（displayPrefs/agingConfig/version/review/ai/jumpToSection/reload/persistence），子组件 inject（architecture.md）；防回归 Coverage Ledger v2 + CI `check_coverage_ledger.py --strict`。
- **专属组件 10 循环**（architecture.md 实测表）：d1(21 sheet)/d2(20)/d4(42)/d5/d6/e1(27)/c/b22a/b22b/b50；目录结构 `GtX.vue + x/{core,policy,analysis,inspection,...} + composables/useXFormulaEngine·FormData·CrossSheet·Adjudication·ImportExport·DualMode`。
- **双模式 useWpDualMode**（`composables/useWpDualMode.ts` 71 行实测）：核心="拉取成功才切"——`GET /api/workpapers/onlyoffice/health` 双层信封兼容 `res?.data?.healthy ?? res?.healthy`；不健康摘掉「在线编辑」选项；切换前 watch flush 未保存编辑；各循环派生 `useXEntryDualMode`（实测 90+ 个派生文件）；机对机端点（`/onlyoffice/health`、`wopi/contents`、`onlyoffice-callback`）必须 public_router 防连坐 gate（V113 教训）。
- **`workpaper_sync/`（501 文件，实测最大服务域）**：底稿 HTML ↔ OnlyOffice Excel/Word 双向回写域——`SyncContract` per-entry 语义契约强校验、`materialize_coordinator` 唯一编排入口（签名 pending-mutation token、authorization-before-idempotency）、`artifacts` 内容寻址不可变发布、`ooxml_security` ZIP/宏/嵌入对象有序安全门。

### 3.3 ACNR 地址坐标注册表（services/acnr/，71 文件实测）

全平台「地址坐标 URI」跨模块取数的底座（5 域：wp/report/note/adj/tb）：

| 模块 | 职责（实测文件名→语义） |
|------|----------------------|
| `grammar.py` | WP 函数参 ↔ `wp://` URI 双向归一（standard/custom_flat 两 profile，:173-230） |
| `canonical.py` / `v2_canonical.py` | URI 解析为 `domain/parent/sheet/coordinate` 四元组 |
| `catalog*.py`（catalog_build/integrity/names/release/report_buckets/snapshot_gc） | 地址目录构建、完整性校验、发布、快照 GC |
| `resolver.py` / `runtime.py` / `wp_cell_target.py` | 五域 URI→取数执行（`read_formula_cell`）；WPExecutor 三参 A1 委托点（formula_engine.py:1917） |
| `manifest.py` / `overlay.py` / `overlay_repository.py` | manifest 索引（item_id ↔ checklist_responses 关联）+ overlay 覆盖层 |
| `invalidation_outbox.py` / `cache_epoch.py` / `snapshot_lifecycle_lock.py` / `project_registry_lock.py` | 失效 outbox、缓存 epoch、快照生命周期锁 |
| `immutability.py` / `exact_identity.py` / `formula_validation.py` / `limits.py` | 不可变约束、精确身份、公式校验、容量预算 |

**高级查询模块的 SheetCellRangePicker → Module_Cell_Resolver**（architecture.md）五域分派（workpaper/report/note/adj/tb）统一输出 `{cell_ref, value, formula, sheet_name, module}`；SnapshotWriter 写回路由按域落库（parsed_data.univer_snapshot / report_snapshot.data / consol_note_data.data / adjustments UPDATE / trial_balance 仅 G 列），乐观锁 `X-File-Opened-At` vs `updated_at` → 409 WritebackConflict。

---

## 4. 附注三链（J / R / S）与模板双版本

### 4.1 三链（缺一即"改了披露表附注不动"，architecture.md 权威表述）

| 链 | 名称 | 实现 | 机制 |
|----|------|------|------|
| **J** | 跳转（附注→披露表） | `views/composables/noteDisclosureJump.ts`（实测 68KB）::`resolveNoteDisclosureJumpTarget` | 按 note_section 章节号推 listed/soe 披露 sheet；**披露 sheet 名必须逐字等于 `workpaper_sheet_classification` 真实 tab 名**（全角/半角括号各科目不一，如 E1 半角 `附注披露信息(上市公司)`、D1 全角）；反向跳转 `noteDisclosureReverseJump.ts::DISCLOSURE_NOTE_SECTION_MAP`（互为镜像单一真源，仅导航不写数据） |
| **R** | 定向刷新 | `views/composables/useNoteRefresh.ts`（实测 23KB）::`onDisclosureNoteTextUpdated` | 按 `accountCode / sectionIds` 匹配当前节；**emit 载荷必带 `accountCode + projectId + sectionIds`**（对齐 G10 范式），否则 R 链命不中只靠全量刷新兜底；含 `formula_differs` 差异计数保留底稿值 |
| **S** | 结构化同步（披露表→附注） | 后端 `services/wp_disclosure_sync_service.py:795::sync_from_workpaper` + `:1247::sync_batch_from_workpaper` + `note_sub_table_projector` | **按 section_id 驱动（后端科目无关）**，缺口全在前端逐循环注册：约 40+ 个 `composables/*NoteSectionMap.ts::buildXSyncPayload`（d1~d7/e1/f~n 实测 grep 250+ 文件引用）；canonical 端点唯一 `POST /api/projects/{pid}/disclosure-notes/sync-from-workpaper`（CI `disclosureSyncUrlContract.spec.ts` 卡 15 个旧路径写法） |

S 链 payload 契约（architecture.md + 源码印证）：`sub_table_data` 各子表键 ↔ `columns` 键同名（投影器按名匹配）；`_note_texts` 混在 sub_table_data 服务端自动 pop 成 `text_content`；空载荷=no-op 不清空、`{key:[]}` 才是有效空态；软删章节"先查软删行复活"（唯一索引不含 is_deleted）；跨主体类型 listed/soe 推送 409（`disclosureSyncError.ts`）；写入年度以 `projects.audit_year` 为权威（`_resolve_project_audit_year` :619）。

### 4.2 note_template 两种版本与章节号权威源

- **两种版本**：`data/note_template_soe.json`（实测 190 sections，"从 md 模板自动提取"）与 `note_template_listed.json`（实测 206 sections）；顶层字段 `description/template_type/sections[]`，每节含 `section_id/section_number/section_title/account_name/content_type/scope/level/parent_section_id/tables/text_sections/check_presets/wide_table_presets/auto_numbering/lock_number/legacy_titles`。自定义模板另走 `note_template_service.py`（`~/.gt_audit_helper/note_templates/custom/`，版本号+历史+回滚，ADR-010）；国企↔上市丝滑切换 `note_conversion_service.py`（ADR-021，保用户编辑）。
- **章节号权威源** = `data/note_template_variant_matrix.json`（v2026-1，`scripts/build_variant_matrix.py` 从 `audit_report_templates/section_code_index.json` 生成；`accounts[]` 每账户四变体 `{soe_standalone, soe_consolidated, listed_standalone, listed_consolidated}` + `legacy_aliases`，实测样例 货币资金=soe`八、1`/listed`五、1`）。纯编号判定必须 `===`（`五、7 ≠ 八、70`）；损益类关键词标题才前缀双向模糊。
- **section↔wp 映射真源** = `data/note_workpaper_sync_registry.json`（实测 78 entries；由 `scripts/gen_note_wp_sync_registry.py` 从前端 `*NoteSectionMap.ts` 生成，禁手工维护第二份）。
- **附注真源与写路径**（ADR-007）：`DisclosureNote.table_data`（JSONB）唯一真源；三镜像（structure.json 中间态用完即弃 / xlsx 导出 / HTML 渲染）禁止反向直写，一律经 `triple_format_adapter.update_note_from_structure` 单入口且保留 `_cell_modes(auto/manual/locked) / _cell_meta` sidecar——CI grep 卡点 `note.table_data =` 零散写。生成引擎 `disclosure_engine.py`（generate_notes/populate_table_data/update_note_values/refill_sections/on_reports_updated EventBus）。

### 4.3 附注公式、校验与推送链

- **附注执行器**（`note` 引擎，`formula_function_catalog.py` 实测专属函数）：`PRIOR`（上年附注取数，L1 对应 PREV）、`AGING`（账龄分桶）、`REGION`（表内动态区域，agg='sum'）；生成器 `note_formula_generator.py`（正则解析）+ `execute_note_formulas` 仅在 `_cell_modes[col]=='auto'` 时写值（ADR-007 决策 3）。
- **公式推送进附注**：`formula_push/note_writer.py` + `note_total_push.py`——F2/F3 主表逐单元格三态判定、合计按附注实际行重算；`consol_note_formula_refresh_handler.py` 处理合并附注侧公式刷新。
- **勾稽校验**：`note_formula_engine.py` 8 类 Validator（BalanceCheck/WideTableHorizontal/VerticalReconcile/CrossCheck/SubItemCheck/AgingTransition/CompletenessCheck/LLMReview；输入数据→findings，非 evaluator，ADR-FORMULA-002 §1.5 收敛排除项）；预设校验规则 soe 760 / listed 187 条（`core/config.py:410-411` 注释实测）；`note_validation_engine.py` / `note_validation_executors.py` / `note_check_rules.py` / `note_quality_scanner.py`；严格度开关 `DISCLOSURE_NOTE_VALIDATION_STRICT`（默认 False 宽松缓冲，config.py:416）。
- **数据锁定与门禁**：`note_data_lock_service.py` / `note_section_lock_service.py` / `note_edit_gate.py` / `note_push_ownership.py` / `note_write_ownership.py` / `note_pushed_row_guard.py`（推送行保护）/ `disclosure_mutation_coordinator.py` / `disclosure_stale_marker.py` / `note_lock_integration.py`（ADR-016 协作锁集成）。
- **取数兜底链**（ADR-012 + architecture.md）：`note_wp_data_resolver.py` / `note_auto_pull_service.py` / `note_workpaper_pull_service.py` / `note_workpaper_disclosure.py`；缓存链 `extract_with_fine_rule → parsed_data.fine_summary → _wp_fine_cache → _build_table_data`；优先级 底稿 fine_summary 明细行 > audited_amount > 试算表 > 模板预设行。
- **正文/排版引擎**：`note_text_template_engine.py` / `note_text_paragraph_vars.py` / `note_paragraph_renderer.py`（Jinja 段落，ADR-014）/ `note_wide_table_engine.py`（宽表，ADR-011 动态行列）/ `note_trim_service.py`（三级自动裁剪，ADR-013）/ `note_ai_assistant_service.py` + `note_ai_fact_pack.py`（AI 正文生成，04-ai 域详述）。
- **离线与分发**：`note_offline_export_service.py` / `note_offline_import_governance.py` / `note_offline_package.py` / `note_semantic_offline_export.py`（ADR-022）。

---

## 5. 合并报表流程（ADR-CONSOL 系）

**主干**（ADR-CONSOL-001）：差额表引擎 `consol_worksheet_engine` 为计算主干，`consol_trial/consol_report` 是引擎投影，15 张致同底稿结果转分录喂引擎（禁绕过直写）。实测实现已演进为：`consol_calc_basis.py`（取数/归属/符号唯一口径：data 节点=单体 `trial_balance.audited_amount`；elim=已审批分录明细行 `sign(a)·(借−贷)`；aggregate=Σ 子节点）+ `consol_tree_service.build_tree` + `consol_worksheet_engine.recalc_full`（三类节点 data/elim/aggregate，节点键 `{企业代码}:{角色}`，同键软删行复活、旧行软删）。

**流程**（`consol_cascade_refresh_service.refresh_all` DAG，只编排不重算，ADR-201）：

```
范围确认 → 建树 → 差额表 worksheet → 合并试算 trial → 对账 reconcile → 合并报表 report → 合并附注 notes
```

1. **范围**：`consol_scope_service`（ConsolScope 增删子公司）→ `CONSOL_SCOPE_CHANGED` EventBus 自动建树 + 手动刷新兜底（ADR-303）；范围确认 `consol_scope_confirmation_service`；层级链校验 `consol_note_aggregation_service.validate_lineage_dag`（沿 `parent_project_id` 上溯有环即拒绝，CI-16）。
2. **抵销**：`consol_auto_elimination_service` 接通 4 类规则（internal_ar / internal_revenue / internal_inventory_unrealized / internal_dividend），**只产 draft 绝不直接 APPROVED、不触发重算**（ADR-203）；审计师审批 → `ELIMINATION_APPROVED` 事件 → `consol_elimination_recalc_handler` 重算（ADR-102）；规则注册表 ADR-018。
3. **锁定**：`consol_lock` 三层一致（ORM 列 + V 迁移 + `check_consol_lock` SAVEPOINT，ADR-002；历史"裸 SQL UPDATE 静默失败仍返 200"假成功已修）。
4. **合并试算/报表**：`consol_trial_service.recalculate_trial`（individual_sum 汇总+分录）；`consol_report_service.generate_consol_reports` **复用单体 ReportEngine、数据源切 `consol_trial.consol_amount`**（ADR-101）+ `generate_consol_workpaper` xlsx + `verify_balance`。
5. **推送**：`consol_push_service` 分录审批后对合并项目及全部上层**自下而上** ① recalc_full ② recalculate_trial ③ generate_consol_reports ④ 标 stale + 真正调 `fill_note_sections` 刷附注公式；关键步①②失败跳该项目后续、上层照常推送。
6. **合并附注**：个别数按已确认映射从各子企业单体附注拉取（`consol_note_subtree_reaggregate`，原 V2 五种聚合方式已 2026-10-22 下线）；provenance 汇总时写 `disclosure_notes.consolidation_breakdown`（ADR-302，V039）；全章节集 V2 特性开关 ADR-202；统一穿透 `ConsolBreakdownDialog`（source='report'|'note' 仅决定端点，ADR-301）；页面 stale 走 SSE（ADR-304）。附注系其余：章节号重构 ADR-019、五级格式注册表 ADR-020、集团 baseline 多级 ADR-015、离线下发 ADR-022。

### 5.1 合并相关服务清单（实测 75 个 consol_* 服务 + 19 个 router）

- **范围/树**：`consol_scope_service`（ConsolScope CRUD）、`consol_scope_members`、`consol_scope_confirmation_service`、`consol_group_tree`、`consol_tree_service`（build_tree/iter_nodes）、`consol_node_naming/node_scope`、`consol_context_service.validate_context`
- **计算**：`consol_calc_basis`（唯一口径）、`consol_worksheet_engine`（recalc_full）、`consol_worksheet_generation_service`/`group_builder`、`consol_individual_sum_service`、`consol_aggregation_service`、`consol_post_elimination_projection`
- **抵销**：`consol_auto_elimination_service`、`consol_elimination_rules`、`consol_elimination_recalc_handler`、`consol_elimination_sheet_service`
- **试算/对账/报表**：`consol_trial_service`（+`trial_stale_handler`）、`consol_reconciliation_service`、`consol_report_service`、`consol_report_run_service`/`breakdown_service`/`view_service`/`values`
- **附注**：`consol_note_*` 30 个（aggregation/auto_mapping/detail_*/formula_*/gray/headers/mapping_rule/protection/reaggregate_*/section_mapping/source_projection/stale_*/standalone_reader/subtree_reaggregate/table_totals/template_*/topn/value_change/writers）
- **横切**：`consol_cascade_refresh_service`（A6/C2 唯一编排）、`consol_push_service`（自下而上推送）、`consol_operation_service`/`runner`/`worker`（workers/consol_operation_worker）、`consol_snapshot_service`/`version_vector`、`consol_lock`（三层一致）、`consol_readiness_service`、`consol_drilldown_service`、`consol_pivot_service`（自定义查询）、`consol_workpaper_shell`、`consol_archive_provider`、`consol_artifact_service`

---

## 6. 导出链路

| 形态 | 技术 | 关键实现 |
|------|------|---------|
| **xlsx 底稿** | openpyxl 复制模板填值（保留格式/边框/列宽） | `wp_export/export_engine.py::WpExportEngine`（薄封装：调 `wp_xlsx_export_service` + `metadata_codec` 嵌元数据 + snapshot_hash 存 `wp_export_snapshot`，文字底稿走 docx 路径）；批量 `batch_packager.py` ZIP 目录 `{audit_cycle}/{wp_code}_{wp_name}.{ext}` + `manifest.json`（SHA-256+失败标注+空循环报错）；`serialization.py` 确定性序列化（Decimal(20,4)/ISO-8601/空值规则）保 Round-Trip；反向 `import_engine.py`（元数据提取→格式校验→快照冲突检测→版本归档）；各循环 3 端点 `_{x}_import_export.py`（export-template / export-data / import-data）；40+ 服务直接 `openpyxl.Workbook()`（实测 grep） |
| **报表 xlsx** | 模板复制填值 | `report_excel_exporter.py`（基于 `审计报告模板/{版本}/{范围}/` xlsx 模板，4 sheets：资产负债/利润/现金流/所有者权益变动） |
| **附注 docx** | python-docx 直绘 | `note_word_exporter.py::NoteWordExporter`（致同 21 项排版规范：A4 左3cm、仿宋_GB2312 小四、Arial Narrow 数字、GTNote* 模板命名空间 + 6 个 D7 helper，ADR-009；`note_export_template.docx`）；动态样式 `note_word_dynamic_styles.py` |
| **审计报告正文 docx** | **docxtpl 占位符渲染**（主）+ python-docx（降级/水印） | `report_body_service.py`：审计报告正文 JSON 主源 + `placeholder_registry.json`/`placeholder_mapping_registry.json` 占位符渲染（17 套意见×企业类型，`_ensure_docx_template` :421 `DocxTemplate` 渲染 + `render_docx` 水印后处理；财务占位符 `_resolve_financial_placeholders` 从审定报表取数，**文字回填严禁金额倒灌**）；KAM `validate_kam/kam_required` |
| **结构化↔Word 同步** | python-docx 双向 | `a171/a176/a177_docx_sync.py`：`generate_docx`（checklist_responses 16 章→模板 docx）与 `sync_docx_to_responses`（docx 解析回写）；A21~A25 复核表 `a21_xlsx_exporter.py` 模板回填 |
| **pdf** | LibreOffice 池化转换 + 专用生成器 | 归档 `archive_pdf_generators.py`；附注基线 diff `note_baseline_diff_pdf.py`；LibreOffice `asyncio.Semaphore(2)` + Windows UserInstallation 隔离 + 4 路径 fallback + 60s 超时（architecture.md 高级查询模块） |
| **离线包** | 结构化 JSON+资源 | 附注离线导出/导入 `note_offline_export_service.py` / `note_offline_import_*`（ADR-022 下发治理）；底稿离线 `wp_offline_export_service.py` |
| **前端下载** | axios blob + Bearer | `downloadFile` 统一封装；**禁 `window.open`**（不带 token → 401，README 故障排查） |

### 6.1 wp_export 模块清单（17 文件，实测）

| 文件 | 职责 |
|------|------|
| `export_engine.py` | WpExportEngine 薄封装（xlsx 直调既有服务 + 元数据嵌入 + snapshot_hash；service 只 flush 不 commit） |
| `batch_packager.py` | ZIP 打包 + manifest.json（纯函数层，单文件失败跳过+标注） |
| `metadata_codec.py` | 元数据嵌入/读取（xlsx 自描述，导入识别依据） |
| `serialization.py` | 确定性序列化 + SHA-256 快照哈希（sheet 按名称字母序）+ 对称反序列化 |
| `conflict_detector.py` | 快照哈希冲突检测（导出→导入 Round-Trip） |
| `import_engine.py` | WpImportEngine 编排（元数据提取→FormatValidator→冲突检测→WpUploadService→WpVersionManager） |
| `format_validator.py` / `entry_payload_reader.py` / `entry_sheet_writer.py` | 格式校验 / 分录载荷读取 / 分录 sheet 写入（openpyxl） |
| `self_evidence.py` / `wp_file_resolver.py` / `template_copier.py` / `version_manager.py` | 自证信息 / 文件解析（委托 canonical_paths）/ 模板复制 / 版本管理 |

### 6.2 Word 模板与占位符体系（data/audit_report_templates/，实测）

- 目录：`report_body/`（正文模板）、`financial_statements/`（报表 xlsx 模板）、`disclosure_notes/`（附注模板）+ `placeholder_registry.json` / `cell_mapping.json` / `section_code_index.json`（附注章节号源）/ `template_manifest.json` / `report_row_note_mapping.json`。
- `report_body_service.py::ReportBodyService`：JSON 正文主源 → `fill_placeholders`（手动内容 `_is_manual_content` 不覆盖）→ `_resolve_auto_placeholders` / `_resolve_financial_placeholders`（审定报表取数，`refresh_financial_placeholders` stale 感知刷新）→ `render_html` / `render_docx`（docxtpl，watermark 时 python-docx 后处理 `_apply_draft_watermark`）；`parse_docx_to_section_ids` 支持回读。
- 正文模板占位符替换遵循"金额严禁倒灌"：文字章节回填只写文字，财务数字一律走报表取数链（README + architecture.md）。

---

## 7. 关键 ADR 索引（本域）

- **公式系**：ADR-FORMULA-001（单内核三层）、ADR-FORMULA-002（引擎盘点与迁移路线）
- **附注系 ADR-007~023**：007 三式真源 table_data；008 cell-mode 持久化；009 GT Word 样式命名空间；010 自定义模板版本化；011 动态行列引擎；012 wp_data 多源 fallback；013 自动裁剪 v2 三级；014 Jinja 段落引擎；015 集团附注 baseline 多级；016 协作锁集成；017 合并附注汇总服务；018 抵销规则注册表；019 章节号重构；020 五级格式注册表；021 国企↔上市转换；022 离线下发；023 合并附注 V2 全章节
- **合并系 ADR-CONSOL-001~304**：001 数据流主干；002 锁三层一致；101 复用报表引擎；102 抵销审批事件重算；203 自动抵销只产 draft；201 级联刷新编排者；202 V2 特性开关；301 统一穿透组件；302 provenance V2 写入；303 自动建树 EventBus；304 页面 stale SSE

---

## 8. 三图

### 8.1 底稿生命周期 flowchart

```mermaid
flowchart TD
    T["模板注册<br/>wp_templates/ 473+ xlsx·docx<br/>gt_template_library.json 索引"] --> A["指派<br/>procedure_service.init_from_templates<br/>wp_visibility fail-closed 404"]
    A --> G["生成 ensure_working_paper<br/>workpaper_generation_service.py:24 幂等<br/>storage/.../{cycle}/{wp_code}.xlsx"]
    G --> P["预填 双路径<br/>生成时 prefill_formula_mapping.json<br/>编辑时 xlsx 内嵌 =TB()/=WP()"]
    P --> E["编制<br/>checklist_responses(wp_id,item_id)<br/>GtX 专属组件 + computed 链"]
    E --> SR["提交复核<br/>POST /submit-review 5 项门禁<br/>WpReviewStatus pending_level1~4"]
    SR --> R["复核 1~4 级<br/>wp_review 批注 open→replied→resolved<br/>退回自动建 IssueTicket"]
    R -->|revision_required| E
    R -->|level4_passed| Q["EQCR<br/>eqcr_workbench + 影子计算<br/>qc_engine 14 规则"]
    Q -->|sufficient| S["签名 sign_service<br/>order=4 → eqcr_approved<br/>order=5 → final"]
    Q -->|major_concern| E
    S --> AR["归档 archive_orchestrator<br/>gate→package→cloud→lock→purge<br/>断点续传 section_progress"]
    AR --> Z["WpFileStatus.archived 只读"]
```

### 8.2 公式取数时序 sequenceDiagram

```mermaid
sequenceDiagram
    participant FE as 前端 GtX 组件
    participant RTR as render-config / 公式路由
    participant L2 as L2 编排(formula_runtime.coordinator)
    participant L1 as L1 内核(formula_engine.execute)
    participant RES as L3 Resolver / WPExecutor
    participant DB as PG(tb_balance/tb_ledger/wp parsed_data)

    FE->>RTR: 请求渲染/刷新公式
    RTR->>L2: 收集定义→ACNR 批量 resolve→ValueLoader.load_many
    L2->>DB: 批量取数(TB/LEDGER/AUX 键预载)
    DB-->>L2: FormulaContext(扩展字段)
    L2->>L1: execute(formula, ctx)
    L1->>L1: AST 递归下降解析→逐函数 handler
    L1->>RES: TB→trial_balance / WP→WPExecutor(parsed_data 或 ACNR wp://)/ ADJ→adjustments
    RES->>DB: 精确取数(活跃唯一底稿约束/叶子过滤)
    DB-->>RES: Decimal 金额(全程 Decimal 铁律)
    RES-->>L1: 值 + trace
    L1-->>L2: FormulaResult(value/errors/warnings/trace)
    L2-->>RTR: mutation plan(不提交)
    RTR-->>FE: render payload / 逐位一致结果
    Note over L1,RES: 公式推送引擎 formula_push: CAS 写回底稿→写附注→SSE formula.pushed
```

### 8.3 附注联动 flowchart

```mermaid
flowchart LR
    subgraph WP["底稿披露表(GtX 披露 Tab)"]
        W1["d~n 循环 *NoteSectionMap.ts<br/>buildXSyncPayload"]
    end
    subgraph CHAIN_J["J 链 跳转"]
        J1["noteDisclosureJump.ts<br/>resolveNoteDisclosureJumpTarget"] --> J2["按章节号推 listed/soe 披露 sheet<br/>sheet 名逐字=分类表 tab 名"]
    end
    subgraph CHAIN_R["R 链 定向刷新"]
        R1["EventBus disclosure:note-text-updated<br/>载荷必带 accountCode+projectId+sectionIds"] --> R2["useNoteRefresh.onDisclosureNoteTextUpdated<br/>匹配当前节→定向刷新"]
    end
    subgraph CHAIN_S["S 链 结构化同步"]
        S1["POST /api/projects/{pid}/disclosure-notes/<br/>sync-from-workpaper"] --> S2["wp_disclosure_sync_service:795<br/>audit_year 权威+软删复活"]
        S2 --> S3["note_sub_table_projector<br/>按 section_id 投影(科目无关)"]
        S3 --> S4["DisclosureNote.table_data 唯一真源<br/>单入口 update_note_from_structure<br/>保留 _cell_modes/_cell_meta"]
    end
    AUTH["章节号权威源<br/>note_template_variant_matrix.json 四变体"] -.-> J1
    AUTH -.-> W1
    REG["note_workpaper_sync_registry.json 78 条<br/>gen_note_wp_sync_registry.py 生成"] -.-> W1
    W1 --> S1
    S4 --> N["附注模块 DisclosureEditor<br/>xlsx/docx/html 三镜像只读"]
    N -->|J 反向 reverseJump| WP
```

---

## 9. 实测要点与风险提示

1. **数字修正**（引用时以实测为准）：`RENDERER_DISPATCH` 171 键、`VALID_COMPONENT_TYPES` 226、presets seed 1433、soe/listed 附注 190/206 节、account_mapping 1025 条、template_library 331 条、fine_rules 344。
2. **checklist_responses 无 ORM**：裸 SQL 表（schema_drift_detector 白名单），所有新聚合逻辑必须裸 SQL 或复用既有 reader（`b50_risk_reader.py` 等），`wp_id` 外键指向 `working_paper.id` 非 `wp_index.id`。
3. **多 sheet 渲染三坑**（wp_render_config.py 内注释实证）：audit_cycle/user_id 必须提前固化本地变量（rollback 后 ORM 过期 → MissingGreenlet）；单 sheet 失败需 rollback 防 aborted 级联；wp_code override 仅对单 sheet 底稿生效。
4. **S 链前端缺口模式**：后端投影器科目无关，新循环接入附注只改前端 `*NoteSectionMap.ts` + canonical URL（CI 契约测试双卡）。
5. **公式两条执行路径语义差**：`formula_engine` 全程 Decimal；`cell_formula_evaluator` 返回 float（ADR-FORMULA-002 §2.2 明示风险）；金额链路一律走 L1。
