# 设计：一键抽凭写入安全与总体口径加固

需求见 `requirements.md`；现状证据见 `tmp_sampling_review_0101/EVIDENCE.md`。

## 1. 决策

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-1 | 「引擎原样」判据从行样式本身推导：用几组不同样本各生成一遍行，随样本变的字段是内容字段，不变的是常量字段及其缺省值；常量字段出现与缺省不同的非空值、模板外字段非空即已填写；改回空不算 | 原来合并（`_touched`）与撤销（`row_user_kept`）各维护一份手写字段清单，互相不一致，是 39 张表撤不掉、填了审计结论的行被删的根因。从 `build_sample_row` 推导，新增行样式自动覆盖 |
| ADR-2 | 内容字段写入时在 `_gt.ch` 记每字段 8 位短哈希（序号 / 行号类字段不记），之后非空且哈希不同算用户改过；没有 `ch` 的旧行不判内容字段 | 名称、摘要、D1/I2/K5 备注是内容字段，用户常改；单一整行哈希会被页面规范化（补空字段、数字格式）误判。前端 `metaOf` 白名单加 `ch`，页面保存不丢 |
| ADR-3 | 部分撤销复用台账删行的释放机制：只给本批日志追加 `released_line_fps`，按本批 `batch_id` 软删不再出现的凭证登记；全部删除才标撤销 | 日志是权威留痕；原实现不管删没删都标撤销，登记和排除先失效而行还在 |
| ADR-4 | 一次确认任务每张底稿只建一份快照：执行器记下本任务已建快照的底稿，之后同底稿的表设 `skip_sampling_snapshot`；`stage_cutoff_fill` 加 `snapshot` 参数，一键抽凭传 False | 原来每表 2 份、不去重，4 张表的底稿一批就把 5 份保留名额占满（华氏 F2/K3/K8 现状） |
| ADR-5 | 快照裁剪按类型排序：先删 auto / auto_sampling / auto_import，再按时间删其他；抽凭快照与 auto 一样同内容不新建 | 保留份数不变（存储控制不变），手工快照尽量保住 |
| ADR-6 | 结转排除默认值 = 非截止表且实际抽样科目全为 6 开头；`SamplingPlan.exclude_closing` None 表示用默认 | 由科目推导，I5/K4 这类动态科目也覆盖；截止表仍用截止参数里的开关 |
| ADR-7 | 目录加 `exclude_accounts`（备抵 / 非本表科目）；`scope_codes()` 统一给出实际抽样科目（`sub_accounts` 优先，否则映射科目减去排除项），抽样、诊断、留痕、方法学都用它 | 一处计算；原来 `sub_accounts` 只在 `run_plan` 里替换，诊断与方法学仍用映射科目 |
| ADR-8 | 统一笔数转成 `SamplingPlan(mode="uniform")` 走 `run_plan`：不读重要性、不改判全查；大额检查 key_cap = key_top_n = N | 一条抽样路径；原 `uniform_extract` 不套截止窗口、结转排除、子科目、锚点，删除 |
| ADR-9 | 抬阈值取「命中不超过上限的最小金额」：第 k 大与第 k+1 大同额时阈值取严格大于它的最小金额，同额分录整体留在代表性样本段 | 原来截取前 k 笔，被截掉的同额分录两段都进不去 |
| ADR-10 | 同稿重复只标注不互斥：执行器按底稿汇总本批各表的分录指纹，样本上标 `same_wp_tables`，行上给 `same_wp_duplicates` | 沿用上一 spec「用途不同的表可以查同一笔，只提示」的拍板 |
| ADR-11 | 编辑锁：确认写入、按批撤销前查该底稿任何人的有效编辑锁，有就跳过这张表（ok=False / skipped）；预检只提示 | 后台写入不经页面 CAS，打开着的页面下次保存会 409、未保存修改要重做；跳过后用户关页面再「重试未完成表」 |
| ADR-12 | 任务级缓存 ContextVar `batch_job_cache`：执行器为整个任务设一个 dict；`voucher_extract` 的总体探针按（账套、查询条件、探针参数）缓存，`reconcile_once` 按（项目、年度、科目、账套）缓存 | 同科目同条件的兄弟表（K8-5/K8-8、G7 四张、I2 多张、截止表与细节表的总体核对）不重复扫描 |
| ADR-13 | 执行器按底稿分组并发（`GT_SAMPLING_JOB_CONCURRENCY`，默认 2）：组内串行；「追加结果 + 进度 + 提交」由 asyncio 锁串行；结果行按目标顺序写回；任一组失败或租约失效，其余组停在下一张表前 | 预检从逐表串行改为两路并行；同底稿串行保证快照、排除顺序不变 |
| ADR-14 | 下线 `POST /batch-run`、`POST /batch-preview`：`preview_batch_target` 保留为执行器调用的普通函数 | 前端无调用方；`/batch-run` 绕过预检与项目单任务限制 |

## 2. 数据

- 行元数据 `_gt` 新增 `ch: {字段: 8位哈希}`（只在有内容字段时写）。后端 `_meta` 不变，`build_sample_row` 生成行后补 `ch`。
- `BatchTarget` 新增 `exclude_accounts: tuple[str, ...]`。
- `SamplingPlan.mode` 增加 `uniform`；新增 `exclude_closing: Optional[bool]`。
- `plan_resolved` 新增：`mode`、`closing`、`closing_excluded`（非截止表也给）、`random_topup`、`population_key`；总体探针返回 `tops`。
- 预检结果行新增：`same_wp_duplicates`、`lock_note`；样本新增 `same_wp_tables`；`amount_coverage_rate` 各模式都给。
- 撤销返回每表 `status: undone | partial | skipped`。
- 方法学条表级条目新增：`risk`、`kind`、`thresholdSource`、`thresholdRaisedFrom`、`keyHits`、`keyTaken`、`keyUnchecked`、`restRows`、`closingExcluded`、`randomTopup`、`notes`、`populationKey`。
- 列表接口新增：每表 `rule.closing_default` 与 `defaults.exclude_closing`；顶层 `can_edit`、`latest_job_undoable`。

## 3. 模块

| 模块 | 新 / 改 | 内容 |
|---|---|---|
| `services/voucher_sampling_row_state.py` | 新 | 样式画像、规范化、`engine_pristine`、`stamp_content_digest`、`style_for_container` |
| `services/voucher_sampling_rows.py` | 改 | `build_sample_row` 改为生成后补 `ch`（原函数体改名 `_build_row`） |
| `services/voucher_sampling_batch.py` | 改 | `_replaceable` 用新判据；`scope_codes`、`closing_default`；`extract_filters` 用实际科目 |
| `services/voucher_sampling_batch_targets.py` | 改 | `exclude_accounts` 字段；增减表方向 / 子科目；F2 排除项 |
| `services/voucher_sampling_batch_undo.py` | 改 | 用新判据；部分撤销；失败任务可撤；编辑锁；重排版 |
| `services/voucher_sampling_ledger_rows.py` | 改 | `is_checked` 认列表 / 字典内的勾选，跳过 K10 标签与金额键 |
| `services/voucher_sampling_plan.py` | 改 | `mode=uniform`、`exclude_closing`、抬阈值同额处理、重要性提示、随机补齐计数、`population_key`、任务级缓存 |
| `services/voucher_sampling_batch_plan.py` | 改 | 删 `uniform_extract`；`uniform_plan`；覆盖率；同稿重复标注 |
| `services/voucher_sampling_batch_methodology.py` | 改 | 表级留痕字段；按总体键去重汇总 |
| `services/voucher_sampling_jobs.py` | 改 | 按底稿分组并发；快照去重；任务级缓存；同稿重复标注 |
| `services/voucher_sampling_rules.py` | 改 | `target_problems` 校验 `exclude_accounts` |
| `services/version_trail_service.py` | 改 | 裁剪顺序；抽凭快照去重 |
| `services/editing_lock_service.py` | 改 | `find_active_lock`（任何人持有的有效锁，只读） |
| `routers/voucher_sampling_batch.py` | 改 | 统一笔数走 `run_plan`；实际科目；编辑锁；快照；列表新字段；删两个旧端点 |
| `routers/voucher_sampling.py` | 改 | 探针与核对走任务级缓存 |
| `routers/cutoff_sampling.py` | 改 | `stage_cutoff_fill(snapshot=True)` |
| 前端 `voucherCheckFill.ts` | 改 | `metaOf` 透传 `ch` |
| 前端 `BatchVoucherSamplingDialog.vue`、`batchPlanModel.ts`、`BatchPlanEditor.vue`、`BatchPreviewSamples.vue`、`VoucherSamplingLedgerDialog.vue`、`ProjectDashboard.vue`、`WpSamplingMethodologyBar.vue`、`samplingFillTarget.ts` | 改 | R12 各项 |

## 4. 关键流程

### 4.1 `engine_pristine(row, style)`
1. `_gt.src` 必须正好是 `["engine"]`，且没有 `_gt.ai_adopt`；否则已填写。
2. 样式未知：按已填写（不敢删）。
3. 逐字段（跳过 `_gt`）：规范化后为空跳过；内容字段只在有 `ch` 时比哈希（序号 / 行号类不比）；常量字段与缺省规范值不同即已填写；模板外字段非空即已填写。
4. 规范化：None / False / 0 / 空串 / 全空列表与字典视为空；数字（含数字字符串）按 Decimal 规范形；列表保留位置。

### 4.2 部分撤销
`undo_table` 拆出本批行 → 引擎原样的删、其余保留 → 有保留：写回、本批日志追加删掉行的指纹到 `released_line_fps`、按 `batch_id` 软删删掉行独有的凭证登记、方法学条扣减笔数与金额（金额取分录指纹里的金额）；无保留：原流程（标撤销、软删整批登记、移除方法学表）。

### 4.3 抬阈值
探针取前 `max(k)+1` 笔金额 `tops`；命中 > 上限时：`a = tops[k-1]`，若 `tops[k] == a`，阈值取 `tops[:k]` 中大于 `a` 的最小值，没有则取 `a + 0.01`；否则阈值 = `a`。

### 4.4 执行器并发
分组键 = 目标的 `wp_id`；组内顺序 = 目标顺序。每表：进度报告（锁内）→ 独立会话处理 → 锁内追加结果、重算同稿重复、按目标顺序写 `result_ref`、提交。任一组抛 `BatchFailed` 或租约失效，置停止标志，其余组不再开始新表。

## 5. 待业务确认的默认值

| 表 | 改动 |
|---|---|
| H1-7 增加检查 / H1-8 减少检查 | 借方 / 贷方；只取 1601（不取累计折旧 1602、减值 1603） |
| I1-5 / I1-6 | 借方 / 贷方；只取 1701（不取累计摊销 1702、减值 1703） |
| H2-8 / H2-9、H4-4 / H4-5、H5-7 / H5-8 | 借方 / 贷方 |
| H3-5 成本模式 / 公允价值模式增加检查 | 借方 |
| H8-12 减少检查 | 贷方 |
| F2-33 采购入库 / F2-34 材料领用 | 不取 1461 存货跌价准备、1471 合同取得成本、1472 合同履约成本 |
| 损益类细节测试（K8-5、K8-8、K9-8、K10-6、K12-4、K13-4、F5-8、G11、G12、H10、I6-4、D4-14 等） | 默认排除结转损益凭证 |

## 6. 验证
- 单元：100 张表写入后撤销全删；逐样式逐常量字段模拟填写后保留；内容字段改动保留 / 无 `ch` 不判；页面规范化（补空字段、数字格式）仍判原样；`is_checked` 列表与 K10；部分撤销的日志 / 登记 / 方法学；失败任务可撤；编辑锁；快照一份、去重、裁剪顺序；结转默认；增减方向；统一笔数各类表；同额阈值；同稿重复；方法学去重；任务级缓存命中；并发执行器停止与顺序。
- 回归：抽凭相关测试对干净 HEAD worktree 做失败集合差集，新增红 0；前端 vitest 与全量 typecheck。
- 变异：在验证 worktree 里对判据、部分撤销、失败任务撤销、快照、裁剪、结转默认、方向、统一笔数、同额阈值、同稿重复、编辑锁、缓存各做一条，须打红。
- 真实项目：陕西华氏外层事务回滚跑预检 / 确认 / 撤销；浏览器抽测少量表，测前备份、测后还原并核对。
