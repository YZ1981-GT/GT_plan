# 数据域研究简报：账表导入 → 数据集版本治理 → 四表 → 试算 → 调整 → 审定数 → 报表

> 研究人：data-scout（数据域研究员）｜日期：2026-11-28
> 范围：数据全链路实证研究（账表导入 → 数据集版本治理 → 四表 → 试算表 → 调整分录 → 审定数 → 报表生成）。
> 所有 file:line 均为本次实读核实；规模数字标注「实测」（本次复核）或「基线」（任务给定已核实口径）。
> 未读取 .env；只写了本文件（docs/panorama/research/01-data.md）。

## 目录

- 0. 规模基线（引用与本次复核）
- 1. 数据闭环各阶段清单（含 1.1 pipeline 相位、1.2 mermaid 闭环图）
- 2. ledger_datasets 版本治理机制（B' 架构：状态机 / activate / rollback / 视图可见性 / 清理恢复 / attempt CAS）
- 3. 四表 + 试算 + 调整分录表结构要点（含辅助维度冗余存储模型）
- 4. 口径与校验规则清单（22 条，每条 file:line）
- 5. 数据库表盘点（33 张核心表，5 组）
- 6. 大文件导入机制（20MB 流式 / overwrite 软删 / 恢复 worker）
- 7. 报表生成取数口径（report_config / TB()/SUM_TB() / 带符号 / 最长前缀）
- 8. 与相邻域的接口（含事件驱动触发链）
- 9. 风险与观察（本次实证发现 7 条）
- 10. 数据域 API 端点清单
- 11. activate / rollback 交互时序图
- 12. ledger_import 模块文件地图
- 13. 口径术语表
- 14. 测试锚定

## 0. 规模基线（引用与本次复核）

任务给定基线（实测口径）：backend/app 共 905,948 行 Python；routers 879 文件；services 2,038 文件/36 子目录；models 117 文件/376 个 `__tablename__`；迁移 V001–V274 共 269 个 V*.sql + 214 个 R*.sql；workers 25 个；测试 1,637 个 test_*.py。

本次复核（实测）：

| 项 | 本次实测值 | 与基线对照 |
|----|-----------|-----------|
| backend/migrations V*.sql | 269 个，最高 V274__operation_log_and_last_login.sql | 一致 |
| backend/migrations R*.sql | 214 个 | 一致 |
| models `__tablename__` | 375 个（扫描 backend/app/models/*.py） | 基线 376，差 1（时点/导入差异） |
| report_config_seed.json | 22 组配置、合计 1191 行（4 准则 × 5 类报表 + 减值 2 组） | 与 architecture.md「1191 行」一致 |
| standard_account_chart.json | enterprise 标准、174 个科目 | architecture.md 记 166，以 JSON 实际条数为准 |
| wp_account_mapping.json | 结构 {description, version, mappings} | — |
| note_template_soe/listed.json | 结构 {description, template_type, sections} | 14 章 170 节 / 17 章 185 节（architecture.md） |

数据域相关的 services 子目录实测：`ledger_import/` 43 文件、`import_engine/` 3 文件（validation/parsers）、`four_table/` 78 文件（D~N 循环 specs + 叶子聚合 + tb_query/tb_fetch）、`balance_diagnostics/` 7 文件、`consistency_gate/` 13 文件、`state_machines/` 7 文件。

## 1. 数据闭环各阶段清单

闭环主线：**文件上传 → 识别/解析 → staged 数据集 → 校验门控 → 激活（版本切换）→ 科目映射 → 试算表未审数 → 调整分录 → 审定数 → 报表生成**；旁路：大文件 legacy 流式导入、导入恢复 worker、outbox 事件补发、superseded 清理、方向 overlay。

| # | 阶段 | 输入 | 处理服务（文件路径） | 落表 | 输出 |
|---|------|------|----------------------|------|------|
| 1 | 上传/探测 | xlsx/xlsm/csv | `routers/ledger_import_v2.py` `POST /detect`(:104)、`POST /submit`(:228)；`ledger_import/detector.py` `detect_file_from_path` | import_artifacts、import_jobs、ledger_datasets(staged) | FileDetection + SheetDetection |
| 2 | 表类型识别 | sheet 表头/内容 | `ledger_import/identifier.py` `identify`(:919)，三路：按 sheet 名(:275)/按表头(:600)/按内容(:782)；表头合并 `_match_merged_header`(:379)；规则真源 `ledger_recognition_rules.json`（`reload_rules` :53） | — | TableType(balance/aux_balance/ledger/aux_ledger/unknown) + 列映射 + 置信度 |
| 3 | 创建 staged 数据集 | detection 摘要 | `ledger_import/pipeline.py` `execute_pipeline`(:222) → `dataset_service.create_staged`(:107)；金额单位从 detection_evidence 提取(:427-436) | ledger_datasets(status=staged, source_type='ledger_import_v2') | dataset_id |
| 4 | 分块解析+L1 校验 | 文件 chunk | `ledger_import/parsers/excel_parser*.py`（calamine/openpyxl 双引擎按 sheet 行数动态选 :331-341，阈值 50 万行 :298；缺包静默回退 :305-314）；`writer.prepare_rows_with_raw_extra`(:152，多对一首非空 + raw_extra 用 canonical_header 键)；`validator.validate_l1`（关键列 blocking/次关键 warning 置 NULL/非关键进 raw_extra） | — | std_rows + findings + raw_extra |
| 5 | 转换 | std_rows | `ledger_import/converter.py` `convert_balance_rows_v2`(:725)/`convert_ledger_rows_v2`(:764)；方向推导 `direction_resolver.resolve_account_direction`(:47)；辅助维度 `aux_dimension.py` `parse_aux_dimension`(:65) | （内存 rows） | 四表行 dict + 符号/方向标注 + warnings |
| 6 | 写入 staged | 四表行 | `ledger_import/writer.py` `bulk_write_staged`(:704)：小批 INSERT、大批 COPY（失败降级）；余额表 sheet 内累积(:566-621)、跨 sheet 去重 `dedupe_balance_rows_across_sheets`（converter.py:384）后统一写(:690-701) | **tb_balance / tb_aux_balance / tb_ledger / tb_aux_ledger**（is_deleted=false + dataset_id） | 各表行数（进 record_summary） |
| 7 | 追加/凭证对账（可选） | staged 行 | `ledger_import/append_stage.py` `prepare_staged_append`（pipeline.py:719-729 调用；expected_base_id 与 activate 的 CAS 基座校验配套） | — | append_report、voucher_diff_report |
| 8 | 激活门控 | findings | `ledger_import/validator.py` `evaluate_activation`（pipeline.py:734）：L2 借贷平衡/年度范围、L3 余额↔序时累计（容差公式 min(1.0+magnitude*0.00001, 100.0)，validator.py:67）；`force_activate` 跳过 blocking 留审计（pipeline.py:737-744） | 失败 → ledger_datasets(failed)+cleanup_dataset_rows | ActivationGate |
| 9 | 激活 | staged dataset | `dataset_service.activate`(:136)：integrity check 行数核对(:187-212) → 旧 active→superseded(:231-238) → staged→active → ActivationRecord(:258-272) → outbox 入队(:293-300)；attempt 4 次 CAS（pipeline.py:766-860） | ledger_datasets、activation_records、import_event_outbox | active dataset（<1s，只改元数据） |
| 10 | 事件发布/下游联动 | LEDGER_DATASET_ACTIVATED | pipeline 内联发布 `publish_dataset_activated`（pipeline.py:877-889，失败保留 outbox 行由 worker 重放）；`event_handlers._auto_map_on_dataset_activated` 自动跑科目映射（best-effort 不阻断） | — | auto_match → recalc 链 |
| 11 | 辅助汇总重建 | tb_aux_balance | `smart_import_engine.rebuild_aux_balance_summary`(:3147)：纯 SQL GROUP BY (aux_type→dim_type, account_code, aux_code)，只汇总 active dataset（EXISTS ledger_datasets.status='active'，:3193-3196） | **tb_aux_balance_summary**（裸 SQL 表，V207 补建，V083 列名统一 dim_type） | 树形视图汇总 |
| 12 | 科目映射 | tb_balance 叶子 | `mapping_service.auto_match`（幂等自愈：client 空→从 tb_balance 生成 / standard 不足→从 client 补 / 匹配 / 触发 recalc，architecture.md） | account_chart、account_mapping | 客户码→标准码映射 |
| 13 | 试算表未审数 | tb_balance+account_mapping | `trial_balance_service.recalc_unadjusted`(:59)：叶子过滤(:90)+带符号求和(:100-109)+最长前缀映射(:119-131)；损益类取单边发生额(:237-256)；全量模式清零不在汇总中的残留行(:70) | **trial_balance**（unadjusted_amount/opening_balance） | 未审数 + 损益 fallback 科目清单 |
| 14 | 调整分录 | 手工录入/底稿汇聚/外部导入 | `routers/adjustments.py`（25 端点，:110-1636）；`adjustment_service.py`、`adjustment_sync_service.sync_from_workpaper`（幂等 source_ref）、协作接力 `adjustment_collaboration_service.py`；状态机 `state_machines/adjustment_sm.py`(:14 draft→pending_review→approved/rejected) | **adjustments + adjustment_entries**（+ collaboration/import_batches/client_bookings/review_tasks 系列表） | 已审批分录组 |
| 15 | 调整列/审定数重算 | adjustments | `trial_balance_service.recalc_adjustments`(:303)（approved、exclude workpaper 防双计、方向归一 :399-402）；`recalc_audited`(:409) audited=unadjusted+rje+aje+wp；审批/撤回事件 handler `adjustment_approved_recalc_handler.py`(:18，tb_recalc_committed 幂等跳过 :26-28) | trial_balance(rje/aje/audited_amount) | 审定数 |
| 16 | 报表生成 | report_config+trial_balance | `report_engine.generate_all_reports`(:1269)：先 full_recalc(:1297-1305) → `_load_report_configs`(:1246，project:{id} 覆盖准则行) → 公式依赖拓扑序逐行求值（ADR-ISL-01 :1312-1314）→ PriorPeriodResolver 上期/期初(:1332-1334) | **report_snapshot**（+Phase 16 版本戳 :1387-1388） | 四张报表 rows + coverage_stats |
| 17 | 治理旁路 | — | 回滚 `dataset_service.rollback`(:305)；清理 `workers/dataset_purge_worker.py`（每日 03:00 保留最近 3 代 superseded，:23/:26-33）+ REINDEX CONCURRENTLY；恢复 `workers/import_recover_worker.py`（30s 间隔 recover_jobs，:19/:34）；outbox 补发 `workers/outbox_replay_worker.py`(:38-55) | ledger_datasets、Tb*、import_event_outbox | 版本回退/磁盘回收/任务续跑/事件至少一次 |

### 1.1 v2 pipeline 内部相位（perf 打点链）

`pipeline.py` 的 `_mark`(:377-404) 记录相位耗时并写入 ImportJob.current_phase（崩溃后 resume_from_checkpoint 按此路由）：`start → detect_identify → create_staged → parse_write_streaming → activation_gate → activate_dataset → rebuild_aux_summary`。进度上报节流：5% 或 1 万行触发一次（ProgressState，:116-153）；取消检查每 5 chunk 一次(:660-663)，触发 `_handle_cancel` 清理链（:161-219：cleanup_dataset_rows + mark_failed + artifact consumed）。

### 1.2 数据闭环图（可直接用于正式文档）

```mermaid
flowchart LR
    subgraph 导入侧
        A[xlsx/xlsm/csv 上传] --> B["ledger_import_v2 router<br/>POST /detect · /submit"]
        B --> C["identifier 表类型识别<br/>sheet名 / 表头 / 内容 三路"]
        C --> D["create_staged<br/>ledger_datasets.status=staged"]
        D --> E["pipeline 分块解析<br/>calamine/openpyxl 按 sheet 行数动态选<br/>50k chunk · 内存>80% 降级"]
        E --> F["converter 转换<br/>方向推导 + 符号约定<br/>辅助维度拆行(冗余存储)"]
        F --> G["writer bulk_write_staged<br/>小批 INSERT / 大批 COPY"]
        G --> H[("tb_balance / tb_aux_balance<br/>tb_ledger / tb_aux_ledger<br/>dataset_id 标记 · is_deleted=false")]
        H --> I["validator L1/L2/L3<br/>evaluate_activation 门控"]
        I -- blocking --> X["mark_failed + cleanup<br/>dataset=failed"]
        I -- pass --> J["DatasetService.activate<br/>旧active→superseded · staged→active<br/>integrity check · ActivationRecord · outbox"]
    end
    subgraph 映射与试算
        J -- "LEDGER_DATASET_ACTIVATED<br/>(内联发布,失败outbox重放)" --> K["mapping_service.auto_match<br/>account_chart / account_mapping"]
        H -- "get_active_filter<br/>(dataset_id+is_deleted=false)" --> L["trial_balance_service<br/>recalc_unadjusted<br/>叶子过滤+带符号+最长前缀"]
        K --> L
        L --> M[("trial_balance<br/>unadjusted_amount / opening_balance")]
    end
    subgraph 调整与审定
        N["手工录入 / 底稿汇聚<br/>/ 外部导入 / 客户已入账"] --> O[("adjustments<br/>+ adjustment_entries")]
        O -- "approved / revoked 事件" --> P["recalc_adjustments<br/>recalc_audited<br/>(approved · exclude workpaper)"]
        M --> P
        P --> Q[("trial_balance<br/>audited = unadjusted<br/>+ rje + aje + wp_adjustment")]
    end
    subgraph 报表侧
        Q --> R["report_engine.generate_all_reports<br/>先 full_recalc 再拓扑序逐行求值"]
        S[("report_config<br/>4准则×6报表 · 1191行seed<br/>project:{id} 覆盖")] --> R
        R --> T[("report_snapshot<br/>+ 版本戳")]
        T --> U["报表/附注/底稿联动<br/>stale 传播"]
    end
    subgraph 治理
        J -. 回滚 .-> V["DatasetService.rollback<br/>active→rolled_back · previous→active<br/>(final报告绑定则409拒绝)"]
        J -. 清理 .-> W["dataset_purge_worker<br/>每日03:00 · 保留3代superseded"]
        J -. 恢复 .-> Y["import_recover_worker<br/>30s · recover_jobs<br/>resume_from_checkpoint"]
        J -. 补发 .-> Z["outbox_replay_worker<br/>import_event_outbox 重放"]
    end
```

## 2. ledger_datasets 版本治理机制（B' 架构）

### 2.1 状态机

`dataset_models.py:33-39` `DatasetStatus`：**staged**（已写入未激活）→ **active**（当前生效）→ **superseded**（被替代）/ **rolled_back**（已回滚）/ **failed**（导入失败）。同一 project_id+year 只允许一个 active——`dataset_service.py:413-417` 注释引用 partial unique index `uq_ledger_datasets_one_active`，并在 rollback 中先 flush 释放旧 active 再提升 previous，避免同事务 flush 顺序触发唯一索引竞态（SQLite 不暴露该顺序问题）。

作业侧状态机 `JobStatus`（dataset_models.py:42-54，11 态）：pending → queued → running → validating → writing → activating → completed / failed / canceled / timed_out / interrupted。attempt 状态机 `LedgerImportAttemptStatus`（:57-65，6 态）：building → sealed → activating → activated → cleanup_pending → cleanup_done（表 `ledger_import_attempts`，V273 建表）。

### 2.2 activate 路径（dataset_service.py:136-302）

1. **事务隔离**：PG 下 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ`（:154-157；ADR-004 决策 1，Snapshot Isolation，代价是 SerializationFailure 需重试）。
2. **幂等键**：已 active 直接返回成功（resume_from_checkpoint 重跑 activate / 并发 retry 场景，:169-174；ADR-004 决策 2）；非 staged 抛 ValueError。
3. **基座校验**：append 语义传 `expected_active_dataset_id` 时经 `assert_base_is_active`（FOR UPDATE 锁，:176-185）确认基座未被切换。
4. **integrity check**：staged 实际行数 vs record_summary 的四表预期行数，不一致抛 `DatasetIntegrityError` 阻断激活（:187-212，防"可能的静默数据损失"）。
5. **元数据切换**：旧 active 严格按 project+year 过滤更新为 superseded（:215-238；year 过滤防跨年误标，:216 注释 F5）；staged → active（:242-248）。**不再 UPDATE Tb* 物理行 is_deleted**（:239/:249 B' 核心注释）。
6. **留痕与事件**：ActivationRecord（ip_address/duration_ms/before_row_counts/after_row_counts/reason，:258-272）+ retention_class 写回 artifact（:274-288，失败不阻断）+ `import_event_outbox` 入队 LEDGER_DATASET_ACTIVATED（:293-300），`_activation_outbox_id` 挂在 dataset 上供 `publish_one` 内联发布。

### 2.3 rollback 路径（dataset_service.py:305-473）

- **互斥**：`ImportQueueService.try_acquire_action_lock(project_id, action='rollback')`（:322-338）——activate/import/rollback 项目级互斥（F23）。
- **合规保护**：当前 active 被绑定到 `AuditReport.status ∈ (final, eqcr_approved)` 的报表时拒绝回滚，返回 409 SIGNED_REPORTS_BOUND，列出被绑定报表（:356-396）；解绑须走 admin 双人授权 force-unbind 端点（`routers/dataset_force_unbind.py`）。
- **切换**：current → rolled_back，flush 后 previous → active（:411-423）；ActivationRecord(action=rollback，:433-447)；LEDGER_DATASET_ROLLED_BACK outbox 入队，载荷含 old_dataset_id/new_active_dataset_id 供 `_mark_downstream_stale_on_rollback` 消费（:452-468）。无 previous 返回 None 不改状态（集成测试锚定用例之一）。

### 2.4 B' 视图可见性与查询口径

**核心原则**（ADR-002）：可见性状态从行级 `is_deleted` 升级到 `ledger_datasets.status` 元数据；物理行 is_deleted 恒 false（除回收站/归档），可见性完全由 active dataset 控制。activate/rollback 从"UPDATE 200 万行（127-193s）"变为"UPDATE 2 行元数据（<1s）"，dead tuple 归零。

查询层单一入口 `dataset_query.get_active_filter`（dataset_query.py:27-115）：返回 `project_id + year + dataset_id(active) + is_deleted=false 兜底`；

- `force_dataset_id`（:82-88）：下游对象已绑定 bound_dataset_id 时强制锁定该版本——"签字时看到什么数据，之后就永远是什么数据"（F50）；
- `strict=True`（:37-43）：查询失败原样上抛不 rollback 不退化（公式推送等写入方用）；默认 fail-open 会 rollback 恢复事务；
- 权限校验（F41）：传 current_user_id 时无项目权限返回永假条件（:69-80）；
- 多项目口径 `active_rows_predicate`（:118-164）：每组按 `activated_at DESC NULLS LAST, created_at DESC` 取最新 active id，Python 端收窄（不用 DISTINCT ON，百万行表避免相关子查询）；
- 同步优化版 `get_filter_with_dataset_id`（:183-214）：caller 先查一次 active_id 批量复用，避免 N+1；
- 绑定工具 `bind_to_active_dataset`（:229-262）：Workpaper/DisclosureNote/Misstatement/AuditReport 创建或转 final 时绑定 bound_dataset_id + dataset_bound_at。

**CI guard**（architecture.md §账表导入可见性架构）：backend-lint job 扫 `Tb(Balance|Ledger|AuxBalance|AuxLedger)\.is_deleted\s*==` 命中 > baseline(6) 即 fail；6 处允许清单均为 year=None 兜底分支（wp_chat/sampling_enhanced/report_trace/ocr_v2/routers report_trace×2）。集成测试锚定 `backend/tests/integration/test_dataset_rollback_view_refactor.py` 4 用例（rollback 只切 metadata、首版无 previous 返 None、跨项目 staged/active 隔离、两项目同时 active 查询隔离）。

### 2.5 清理与恢复

- **purge**：`dataset_purge_worker.py:23` 每日 03:00 保留最近 3 代 superseded（环境变量 LEDGER_PURGE_KEEP_COUNT 可覆盖），物理 DELETE Tb* 行 + LedgerDataset + ActivationRecord；purge 后对 4 个 active_queries 索引 REINDEX CONCURRENTLY 消碎片（SQLite 跳过，:5-7）。
- **staged 孤儿清理**：`staged_orphan_cleaner` worker（architecture.md worker 清单）处理无 job 关联、created_at > 24h 的 staged dataset（ADR-003 场景 2）。
- **恢复剧本**：ADR-003 覆盖 8 场景（activate 中途 PG 重启 → resume 端点；孤儿 staged；rolled_back 误标等），每条含症状/诊断 SQL/恢复步骤/回滚预案。
- **attempt 四次 CAS**（pipeline.py:766-860）：submit 与 detect 各一次、激活前 seal（写证据 SealEvidence：unit_contract_digest/bundle_digest/row_counts）+ begin_activation、激活后 finish_activation（记新 dataset_id）；base token 由 `base_token_resolver.resolve_base_token` 现读保证与 submit 同口径；attempt 流转失败只 warning 不阻断导入（:809-814/:854-859）。

### 2.6 数据域相关 Worker 清单（本次实测 backend/app/workers/）

| Worker | 周期/触发 | 数据域职责 |
|--------|----------|-----------|
| import_worker | 常驻轮询（可 standalone 进程） | 账表导入主执行：ImportJobRunner.run_forever 取 job → pipeline |
| import_recover_worker | 每 30s | heartbeat 超时恢复：recover_jobs → retry/resume_from_checkpoint |
| dataset_purge_worker | 每日 03:00 | superseded 保留 3 代物理清理 + REINDEX active_queries |
| staged_orphan_cleaner | 定期 | 清理无 job 关联、超 24h 的 staged 孤儿（ADR-003 场景 2） |
| outbox_replay_worker | 常驻轮询（5s 起，指数退避+抖动） | import_event_outbox / formula_runtime_outbox 补发；消费记录定期清理 |
| sla_worker / qc_rating_worker / reviewer_metrics_worker 等 | 定期 | 门禁 SLA、QC 评分、复核指标（数据域只作为上游输入） |

（基线口径 workers 25 个；本次实测非下划线前缀 worker 文件 23 个，差异为 _leader_lock/worker_helpers 等辅助件计数口径。）

## 3. 四表 + 试算 + 调整分录表结构要点

### 3.1 四表（backend/app/models/audit_platform_models.py）

| 表 | 行号 | 关键字段 | 关联键/索引 |
|----|------|----------|------------|
| **tb_balance** 科目余额表 | :262-334 | account_code/account_name/level；opening_balance/(debit/credit/qty/fc)；debit_amount/credit_amount；closing_balance/(debit/credit)；**opening_direction(+source)/closing_direction(+source)**（V064）；sign_convention_version、sign_anomaly_flags(JSONB)；raw_extra(JSONB 未映射列原样保留)；currency_code 默认 CNY | idx (project_id, year, account_code)；idx (project_id, year, is_deleted)；dataset_id 索引（Phase 17）；import_batch_id FK |
| **tb_ledger** 序时账（按 year 分区，year 也是 PK 一部分） | :337-416 | voucher_date/voucher_no/voucher_type(记收付转)/entry_seq；account_code；debit/credit_amount(+qty/fc)；counterpart_account（实测填充率 ~9%）；summary/preparer；**entry_direction(+source)** | idx (project,year,voucher_date,voucher_no)；idx (project,year,account_code)；dataset_id |
| **tb_aux_balance** 辅助余额表 | :424-509 | 同 tb_balance 金额列 + **aux_type/aux_type_name/aux_code/aux_name/aux_dimensions_raw**（多维原始串"金融机构:...;银行账户:..."）；accounting_period | idx (project,year,account_code,aux_type)；**三元组 partial index `idx_tb_aux_balance_triplet` (account_code,aux_type,aux_code) WHERE is_deleted=false**（:498-503） |
| **tb_aux_ledger** 辅助明细账 | :517-601 | 同 tb_ledger + aux 维度列 + aux_dimensions_raw | 同上三元组 partial index（:590-595） |

四表共同：`tenant_id`（多租户预留恒 'default'）、`dataset_id`（B' 可见性过滤主键）、`is_deleted/deleted_at`（软删保留给回收站/归档场景）。方向修正 overlay 表 **direction_override**（:609-640）：用户确认/修正方向时不改写原始导入行，按 (project_id, dataset_id, table_name, record_id) 记录 original→override + reason + 操作者。

### 3.2 试算表 trial_balance（:755-819）

四列结构：`unadjusted_amount`（未审）、`rje_adjustment`/`aje_adjustment`（调整净额，server_default 0，方向已归一）、`audited_amount`（审定）。底稿发布第四分量 `wp_adjustment` + `wp_publish_base` + `wp_published_at`（:786-795）：重导入/调整重算时保留发布结果不被覆盖。`opening_balance` 期初。**唯一约束 `uq_trial_balance_project_year_company_account` (project_id, year, company_code, standard_account_code)**（:809-814）——按标准科目一码一行，company_code 服务层默认 "001"。配套表：`trial_balance_snapshots`（版本链快照）、`tb_publish_ack`（:822-858，V162，publish_token 唯一，审定表→TB 发布耐久幂等，accounts_updated 回填审计）、`tb_change_history`（变更历史）。

### 3.3 调整分录 adjustments + adjustment_entries

- **adjustments 头表**（:648-747）：adjustment_no；adjustment_type（AJE/RJE）；description；account_code/account_name（头表一级码）；**entry_group_id**（组锚点，一组分录多行借贷共享）；**content_revision**（V235：组内全部活跃行共享同一内容修订号，仅内容变化递增、状态变化不递增）；**audit_phase**（创建时冻结项目审计阶段，供客户已入账判定，default 'final'）；review_status（draft→pending_review→approved/rejected，`state_machines/adjustment_sm.py:14`；编辑角色 editor/auditor/qc/manager/partner/admin，复核仅 manager/partner/admin，:9-10）；passed_reason/passed_communication_date（V078 未更正错报）；**origin**（manual 默认 / workpaper 底稿汇聚，V124）+ **source_ref**（'{wp_id}:{item_id}' 溯源+幂等键）；external_reference + adjustment_import_batches FK（外部文件导入批次）。
- **adjustment_entries 明细表**（:984-1029）：adjustment_id FK、entry_group_id、line_no；**standard_account_code**（一级码：校验/recalc/报表口径唯一依据）+ **detail_account_code**（V127 二级明细码，可空，NULL=按一级处理，仅精确推送底稿明细表，"recalc 按 adjustments 头表 account_code 聚合"，:1000-1003 注释）；debit/credit_amount（server_default 0）。recalc 聚合 `adjustment_entries JOIN adjustments`（ADR-ADJ-001 统一口径）。
- **协作接力**（V125）：adjustment_collaboration（:1037-1089，状态 pending→acknowledged→contributed→confirmed/closed/rejected，round 轮次）+ adjustment_collaboration_event（append-only 仅 INSERT，:1092）。协作活跃时 `sync_from_workpaper` 返回 409 COLLABORATION_LOCKED 防底稿 re-sync 覆盖（architecture.md）。
- **错报 ≠ 调整**：a13:push-misstatement → `unadjusted_misstatements` 表（独立消费者），与 adjustments 分离。

### 3.4 辅助维度冗余存储模型（ADR-001，已实施 2026-05-10）

**决策**：含辅助维度的一行按维度数冗余存 N 条，每条记原行金额。实测样例（YG36 重庆医药集团四川物流）：

```text
原始行 A: 金融机构:YG0001,工商银行 ; 银行账户:3100035219100042014  closing=3948.93
原始行 B: 金融机构:YG0018,邮储     ; 银行账户:951004010002007700  closing=100.00
入库 4 条 tb_aux_balance：
  type=金融机构 code=YG0001 name=工行 closing=3948.93
  type=金融机构 code=YG0018 name=邮储 closing=100.00
  type=银行账户 code=NULL   name=3100...   closing=3948.93  ← 同金额冗余
  type=银行账户 code=NULL   name=951...    closing=100.00   ← 同金额冗余
```

**关键性质**：`按 aux_type GROUP BY SUM == 主表 closing`（每个维度类型各自汇总都等于主表；金融机构 sum=4048.93=银行账户 sum=4048.93=主表）。**禁止**平铺所有 aux 行求和（=8097.86=父×2，正确数据不是 bug）。

**解析层**（aux_dimension.py:29-46）：8 种单维格式按序尝试（json / colon_code_comma_name / colon_code_name / slash_separated / pipe_separated / colon_name_only / code_name / arrow），多维按 `;`（强分隔）或 `,`（仅后段以 `类型:` 开头时）分隔；辅助列关键词识别 _AUX_KEYWORDS（核算项目/辅助核算/客户/供应商/项目/部门/员工/存货/往来等，:49-62）。

**入库层**：converter `convert_balance_rows` 按原行 aux_dimensions 解析 N 个维度逐条 append，金额=原行金额；主表按 (company_code, account_code) 分组去重，仅有明细无汇总时 `_aggregate_aux_to_summary`（converter.py:328）生成虚拟汇总行（`_aggregated_from_aux` 标记，`_aux_row_count` 记录聚合基数便于溯源）。跨 sheet 场景：「科目余额表」sheet 与「辅助余额表」sheet 各自 convert，辅助 sheet 会为同一科目再聚合出虚拟汇总行——主表行先缓存 pending_balance_rows，全部 sheet 处理完 `dedupe_balance_rows_across_sheets` 后统一写，防 tb_balance 同科目两行（pipeline.py:680-701）。

**校验铁律的代码路径**（未来新增聚合必须遵守）：validate_four_tables（smart_import_engine.py:1218，第 3 项取"最接近的维度类型"比对，warning 级 :1287-1328）、/balance-tree 端点 mismatches（ledger_penetration.py，(account_code, aux_type) 对校验，差额>1 元记录）、consistency_check_service._check_tb_vs_balance、consistency_replay_engine、rebuild_aux_balance_summary（GROUP BY aux_type，smart_import_engine.py:3198）、import_intelligence DQ-05。

## 4. 口径与校验规则清单

| # | 规则 | 代码位置 |
|---|------|----------|
| 1 | **叶子过滤防父子双计**：客户科目表是多级树（1122 父/1122.01 子），父子全加会翻倍。SQL 版 `leaf_condition` = 同项目同年度同数据集下不存在 `code + '.'` 前缀子行（NOT EXISTS + LIKE 'code.%'，子级须与父级同 dataset_id）；纯函数版 `select_leaves` 按 dataset_id 分桶判定；SQL 与纯函数均与 recalc 同语义 | tb_balance_rollup.py:25-43；four_table/leaf_aggregation.py:104-123（docstring 实证 1221.11/1221.12 参差树）；tb_leaf_codes.py:82-117 |
| 2 | **带符号求和（借正贷负归一）**：tb_balance.closing_balance 可能是无符号绝对值（方向在 closing_direction），直接 SUM 会让"借方性质挂账"同号累加不冲减 → 资产≠负债+权益。SUM 前按方向 case：credit→-ABS、debit→+ABS、缺失→原值；opening 同理用 opening_direction | trial_balance_service.py:93-109（recalc_unadjusted signed_closing/signed_opening）；converter.py:206-273（_apply_sign_convention） |
| 3 | **最长前缀映射继承**：account_mapping 由 auto_match 生成常出现"父科目已映射、部分子科目漏映射"，INNER JOIN 精确匹配会静默丢弃叶子 → 丢的资产≠丢的负债。修复：叶子自身有映射用自身，否则回退最近已映射祖先（`ORDER BY LENGTH(original_account_code) DESC LIMIT 1`，1651.02→1651→1641）；无任何已映射祖先返回 NULL 不计入 | tb_balance_rollup.py:46-63（resolved_standard_code 相关子查询）；trial_balance_service.py:111-119 注释 |
| 4 | **损益类(5/6开头) vs 资产负债类(1/2/3/4)判定差异**：损益类期末结转后 opening/closing 天然为 0/NULL，试算表取单边发生额（收入取贷方、费用取借方，经 resolve_account_direction 判方向后存自然正数），opening 恒 0；无序时账发生额时 fallback 到 closing_balance abs 并记入 `_income_expense_fallback` 返回清单（C-4）；资产负债类取余额并按方向 abs 转正。活跃度判定：5/6 只看 debit/credit 任一非零，1/2/3/4 四字段任一非零（`substr(account_code,1,1)` 取首位，SQLite 不支持 left） | trial_balance_service.py:237-264；ledger_penetration.py:1479-1502；tb_balance_rollup.py:66-89（period_movement_query） |
| 5 | **调整净额方向归一**：net=SUM(debit)-SUM(credit) 是"借正贷负"，但 unadjusted_amount 已按科目自然方向存正数；贷方正常类（负债/权益/收入）一笔贷记增加应使审定数增大 → 对贷方类取反（sign=-1）使 audited=unadjusted+rje+aje 在所有类别下方向正确 | trial_balance_service.py:392-402 |
| 6 | **防双计（origin 过滤）**：recalc_adjustments 排除 origin='workpaper'（V124：底稿调整已由审定表 writeback 体现于 audited_amount，再计入 aje 会双计）；仅纳入 review_status='approved'（ADR-ADJ-003 与 adj_net DEFAULT_INCLUDE_STATUSES 同口径）；客户已入账/不予更正走 `effective_groups_clause` 单源。口径差异：TB 列传 exclude_origins={"workpaper"}，ADJ()/cross_check 传 frozenset()（ADR-ADJ-002 语义差异非缺陷） | trial_balance_service.py:316-356 |
| 7 | **审定数公式**：audited = unadjusted + rje_adjustment + aje_adjustment + wp_adjustment（v2 约定下四分量均已归一，直接相加；底稿调整是显式发布产生的第四分量，不能在未审数或调整分录重算时被清除） | trial_balance_service.py:409-441（:416 docstring） |
| 8 | **辅助维度校验铁律**：tb_aux_balance 一致性必须按 aux_type GROUP BY 求和后与 tb_balance 比对；validate_four_tables 取"记录数最接近主表的维度类型"比对（warning 级，如实报差异）；全一致时给 info"有辅助核算的 N 个科目全部一致" | smart_import_engine.py:1287-1328；ADR-001 |
| 9 | **四表勾稽五项**：①余额表内部 期初+借-贷=期末（容差 0.01，error，超 3 条折叠汇总）；②辅助余额内部同式（error）；③余额↔辅助按维度类型（warning）；④序时账按科目借贷合计=余额表（warning）；⑤辅助明细↔辅助余额按 (account_code,aux_type,aux_code) 三元组比对（>50 万行抽样前 10 万行，info 告知抽样） | smart_import_engine.py:1218-1398 |
| 10 | **L1/L2/L3 三级校验**：L1 关键列金额非数/日期非法/空=blocking、次关键=warning 且置 NULL、非关键不校验进 raw_extra；L2 借贷平衡/年度范围/科目存在性；L3 余额期末=序时累计（容差公式 min(1.0+magnitude*0.00001, 100.0)，BalanceMismatchExplanation 含 diff_breakdown 四条权重）；force_activate 跳过 blocking 且记录 force_skipped_findings | ledger_import/validator.py:1-14、:56-80；pipeline.py:731-759 |
| 11 | **激活 integrity check**：staged 实际行数 vs record_summary 四表预期，不一致抛 DatasetIntegrityError（详细 expected/actual 逐表列出） | dataset_service.py:187-212 |
| 12 | **符号约定双口径自校验**：tb_balance 存在"无符号+方向列"与"已带符号"两种约定并存（13 个项目×科目族实证，两种口径各有对错项目），resolve_leaf_totals 不猜约定：两种都算，取与父科目额勾稽成立者（容差 0.005），两者都不成立取更接近者并在 diff 暴露差额；期初必须用 opening_direction、期末用 closing_direction（实证 2202.04 期初 debit/期末 credit，用错方向期初叶子比父额多 2,116,034.22）；发生额无方向概念恒原样求和 | four_table/leaf_aggregation.py:246-250（CONVENTION_AS_STORED/DIRECTIONAL）、:293-408、:357-363 |
| 13 | **试算平衡口径识别**（ADR-FHIC-15）：五类叶子合计（asset/liability/equity/revenue/expense）→ 负债合计<0 判 debit_positive（差额=五类之和附告警）、>0 判 v2_positive（差额=asset−liability−equity−(revenue−expense)）；资不抵债按负债符号仍判 v2；两者都=0 口径无法识别 | consistency_gate/_tb_sign.py:1-100（balance_diff） |
| 14 | **TB() 前缀聚合含子科目**：单体报表路径 TB('2221') 自动含子级标准码（222102 应交消费税），客户映射到合法子级时报表父行不漏计；已验证 4 套标准 report_config 无前缀重叠、无 5+ 位子码直接引用 → 不双算。逐行叶子合计 `leaf_total`：父子不符 >0.005 告警并按下级合计取数（"本级金额未计入"） | report_engine.py:644-666；tb_leaf_codes.py:90、:120-131 |
| 15 | **SUM_TB() 区间口径**（ADR-FHIC-03）：区间按标准码字符串比较；止码自身的下级（1499 的 1499-01）字典序大于止码，另按前缀并入 → "区间内科目及其全部下级"宽集合，止码父行不计入；与 formula_preloader._load_tb 区间口径一致 | report_engine.py:697-733 |
| 16 | **报表科目映射防硬编码**：resolve_report_line_account_codes 从 report_config.formula 提取 TB()/SUM_TB() 码；解析优先级 项目级 project:{id} → 适用准则精确匹配（同一 row_code 不同准则公式语义不同，实证 BS-005 应收票据 soe_standalone 是净额口径减 1231-01，listed 无减项）→ 任取非项目级配置；本项目行存在但公式为空 = 停用该公式位不回退（R1.1/R7.4）；解析失败一律回退 fallback 绝不阻断渲染。build_trial_balance_code_filter：单码 LIKE 'code%' 前缀匹配、区间 BETWEEN lo AND hi+U+FFFF（覆盖上界下所有子科目） | report_account_mapping.py:25-40、:43-119、:122-149 |
| 17 | **发生额口径**：损益类含年末结转分录借贷两侧恒相等（four_table/pl_occurrence），借/贷是原始事实不能"贷−借"当净发生额；TB('本期借方'/'本期贷方') 走 tb_balance active 数据集（strict=True）原始码叶子 + 映射归集，映射后直接累加标准码不再剔叶子 | tb_balance_rollup.py:10-11 docstring；report_engine.py:735-779 |
| 18 | **年度/月度列语义三层修正**：识别层 年初余额.借方→year_opening_debit（非 opening_debit）、本年累计→year_debit；三处表头映射真源（identifier._MERGED_HEADER_MAPPING 双行合并点号最先命中 / ledger_recognition_rules.json column_aliases / smart_import_engine._MERGED_HEADER_MAP legacy 参照）必须同步。分类层 KEY_COLUMNS["balance"] 六列；单字段替代只识别打分不提升 tier。转换层 `_first_decimal` 显式 is None 判缺失（禁 or，Decimal(0) falsy 误判，converter.py:70-82）；期初优先 year_opening_*、发生额优先 year_debit/year_credit、月度兜底（converter.py:439-508）；v2 converter 与 legacy smart_import_engine 必须同步改 | converter.py:70-82、:439-508；architecture.md §账套导入年度/月度列语义 |
| 19 | **分录方向推导三级**：显式方向列（借/贷方/D/C/debit/credit token 集合，converter.py:36-37）→ source=explicit_direction；金额已分列时单列有值 → source=split_columns；否则按科目类别推断（direction_resolver：备抵科目借贷反向 pattern _CONTRA_CREDIT_PATTERN + 库存股、类别集合 debit={asset,expense}）→ source=类别推断来源 | converter.py:163-203；direction_resolver.py:30-47 |
| 20 | **dataset-stranding 铁律**：account_chart 唯一约束不含 dataset_id → client 科目项目全局唯一，任何按 dataset 过滤 client 科目的地方都会 re-import 后滞留 superseded → 解法是去过滤而非加过滤 | architecture.md §四表入库三段独立链路末条 |
| 21 | **余额表行数上限语义**：balance/aux_balance sheet 全量累积（跨行去重必需），超 10 万行触发内存警告但继续（真实数据 <5k 行安全）；ledger/aux_ledger 保持流式 | pipeline.py:566-621（BALANCE_FLUSH_THRESHOLD=100_000） |
| 22 | **进度/取消语义**：进度按 5% 或 1 万行节流（0-100 映射到 parse_write_streaming 的 20-85%）；取消每 5 chunk 检查，触发完整清理链（staged 行 + dataset failed + artifact consumed） | pipeline.py:116-153、:647-663、:161-219 |

## 5. 数据库表盘点（数据域核心表，按业务分组）

统计方式：扫描 `backend/app/models/*.py` 的 `__tablename__`（本次实测 375 个）+ 迁移脚本交叉核实（tb_aux_balance_summary 为裸 SQL 表无 ORM，V207 补建、V083 列名统一 dim_type、R083 回滚配对）。以下按业务分组列 33 张核心表（表名/用途/关键关联）：

**A. 数据集与导入治理（8 表）**

| 表 | 用途 | 关键关联 |
|----|------|----------|
| ledger_datasets | 业务级数据集版本（5 态），record_summary/validation_summary/source_summary JSONB，previous_dataset_id 版本链 | project_id FK、job_id FK |
| import_jobs | 导入作业状态机（11 态含 interrupted/timed_out），progress_pct/message、current_phase 检查点、心跳 heartbeat_at、乐观锁 version、force_submit 审计 | artifact_id FK、project_id |
| import_artifacts | 上传产物（active/expired/consumed），跨节点文件引用，retention_class | import_jobs.artifact_id |
| activation_records | activate/rollback/force_unbind 留痕 + ip/duration_ms/before·after_row_counts | dataset_id |
| import_batches | legacy 底层写入批次（rolled_back 状态保留兼容） | 四表 import_batch_id FK |
| import_event_outbox / import_event_consumptions | 导入事件 outbox（pending/published/failed，至少一次）+ 消费幂等记录 | outbox_replay_worker 重放 |
| ledger_import_attempts | 账套导入 attempt 持久化（building→sealed→activating→activated→cleanup_pending→cleanup_done，V273） | dataset_id、base_dataset_id |
| import_column_mapping_history | 用户确认列映射历史（复用确认契约） | attempt/文件维度 |

**B. 四表与辅助（6 表）**

| 表 | 用途 | 关键关联 |
|----|------|----------|
| tb_balance | 科目余额表（含方向列/符号约定/异常旗标） | (project,year,dataset_id,account_code) |
| tb_ledger | 序时账（year 分区键） | (project,year,voucher_date,voucher_no) |
| tb_aux_balance | 辅助余额表（按维度冗余存储） | 三元组 (account_code,aux_type,aux_code) partial index |
| tb_aux_ledger | 辅助明细账 | 同上 |
| tb_aux_balance_summary | 辅助汇总（裸 SQL 表；rebuild_aux_balance_summary 全量重建） | (project,year,dim_type,account_code,aux_code) |
| direction_override | 方向修正 overlay（不改写导入行） | (dataset_id,table_name,record_id) |

**C. 科目与映射（3 表）**

| 表 | 用途 | 关键关联 |
|----|------|----------|
| account_chart | 标准科目+客户科目（source 枚举区分），双 partial 唯一约束（dataset_id 非空按 dataset / 为空按 project legacy） | uq (project,dataset_id,code,source) / (project,code,source) |
| account_mapping | 客户码→标准码（uq project+original_code），mapping_type 枚举 | recalc/报表/四表取数共同真源 |
| account_note_mapping | 附注科目映射 | 附注生成链 |

**D. 试算与调整（13 表）**

| 表 | 用途 | 关键关联 |
|----|------|----------|
| trial_balance | 试算表四列（uq project+year+company+std_code） | recalc 三步落表 |
| trial_balance_snapshots | 试算表快照（版本链） | Phase 16 |
| tb_publish_ack | 审定表→TB 发布幂等 ack（publish_token uq，V162） | (project,year,wp_code) |
| tb_change_history | 试算表变更历史 | 审计追踪 |
| adjustments | 调整分录头（entry_group_id、origin/source_ref、content_revision） | (project,year,entry_group_id) |
| adjustment_entries | 分录明细行（standard/detail_account_code 双码） | adjustment_id FK |
| adjustment_collaboration / adjustment_collaboration_event | 协作接力状态机 + append-only 事件（V125） | entry_group_id 锚点 |
| adjustment_client_bookings | 客户已入账记录（booked_dataset_id 绑定版本，V235） | ledger_datasets FK RESTRICT |
| adjustment_import_batches / adjustment_import_group_results | 外部文件导入分录批次/组结果 | adjustments.import_batch_id FK SET NULL |
| adjustment_review_tasks | 复核任务（V235） | review 链 |
| adjustment_editing_locks / adjustment_treatment_events | 编辑锁 / 最终处理（客户已入账/不予更正）事件 | 并发治理与单源判定 |

**E. 报表与其他（5 表）**

| 表 | 用途 | 关联 |
|----|------|------|
| report_config | 报表行次+公式真源（22 组 seed × 行；project:{id} 行为项目级覆盖） | report_engine 取数 |
| report_config_baseline | 公式全局设置基线（formula-global-settings-sync） | 公式同步 diff |
| report_snapshot | 报表生成结果快照（JSONB data，advanced-query cell 提取源） | Phase 16 版本戳 |
| unadjusted_misstatements | 未更正错报（a13 push，绑定 bound_dataset_id） | adjustments.convert-to-misstatement |
| materiality | 重要性水平 | 试算表联动 |

（projects/users 为全域根表，不计入数据域专表。合计 8+6+3+13+5=35 项枚举、33 张独立物理表 + 2 组并列表。）

## 6. 大文件导入机制（20MB 流式、overwrite 软删、恢复 worker）

### 6.1 流式分流（legacy 通道）

`routers/data_import.py:24-39` `_should_use_streaming`：仅 `source_type=generic` 且后缀 ∈ {xlsx,xlsm,csv}，`file.size ≥ import_service.STREAMING_THRESHOLD_MB(20) × 1MB`（import_service.py:51）走 `start_import_streaming`（import_service.py:651），否则 `start_import`(:59)。全局上传上限 `MAX_UPLOAD_SIZE_MB=800`（超限 413，data_import.py:60-65；中间件层 MAX_REQUEST_BODY_MB=850）。README「大文件导入说明」与此一致。

### 6.2 v2 pipeline 引擎选择与写入

- **引擎按 sheet 行数切换**（pipeline.py:290-341）：<50 万行用 calamine（快 3-5×，实测 YG2101 序时账 65 万行 calamine 22s vs openpyxl 30s+），≥50 万行用 openpyxl read_only；`ledger_import_use_calamine` feature flag + python_calamine 缺包静默回退（正确但慢，:305-314）。
- **内存降级**（F51，:42-78）：psutil 内存 >80% → 强制 openpyxl + chunk 10k（默认 50k，:329）；psutil 可选依赖失败不阻断。
- **balance/aux_balance 全 sheet 累积**（:566-621）：同 account_code 跨 chunk 去重聚合语义必需（实测 YG36 1823 行分 2 chunk 曾把 1002 拆 3 条主表行）；10 万行阈值警告；ledger/aux_ledger 保持流式（百万级行内存不可控；序时账无"同科目重复"语义问题）。辅助 sheet 在主序时账 sheet 存在时只写 tb_aux_ledger 防主表双份（:629-632）。
- **写入**：`bulk_write_staged`（writer.py:704-747）小批 INSERT / 大批 COPY（copy_threshold 默认 COPY_THRESHOLD_ROWS），COPY 失败自动降级 INSERT。流水打点 parse/dict/prepare/validate/convert/insert 各步耗时（:709-717）。

### 6.3 on_duplicate=overwrite 软删

`import_service.py`：`_soft_delete_existing`(:629-645) 对同 project+year+data_type 旧四表行 `UPDATE SET is_deleted=true`（:155-156 记录软删行数日志；流式版 :697-700 同样处理）；`error` 模式检测到重复直接报错中止(:143)；`skip` 跳过。旧批次标 `ImportStatus.rolled_back`(:252-253)；`rollback_import(batch_id)`(:380-401) 按 import_batch_id 删除记录并标 rolled_back（幂等：已 rolled_back 直接返回）。智能导入清理对同 project_id+year 旧四表行执行软删（README）。v2 通道对应语义为 append/replace + attempt CAS + 基座校验（见 §2.5）。

### 6.4 恢复 worker

- `import_recover_worker.py`：每 30s（:19 INTERVAL_SECONDS）调 `ImportJobRunner.recover_jobs`（:34）——heartbeat 超时（默认 timeout_seconds=600，dataset_models.py:219-221）→ 重试/续跑；受 `LEDGER_IMPORT_IN_PROCESS_RUNNER_ENABLED` 控制；每轮写 Redis 心跳（R10 C Sprint 1.1.3）。
- **检查点续跑**：pipeline `_mark` 每 phase 完成后 fire-and-forget 写 ImportJob.current_phase（pipeline.py:395-404）；resume_from_checkpoint 按 phase 路由（activate 已 active 幂等返回）。
- **standalone worker**：`python -m app.workers.import_worker`，SIGTERM/SIGINT 协同停机——stop_event 透传给 Runner 与 pipeline 的 cancel_check，让 in-flight chunk 循环早停（import_worker.py:36-74，Windows 信号兼容回退）。
- **并发治理**：ImportJob 乐观锁 version 防并发 cancel/retry 竞态（dataset_models.py:224-227）；规模异常（EMPTY_LEDGER_WARNING/SUSPICIOUS_DATASET_SIZE）需 force_submit=true 绕过并持久化审计（:229-235）；F15 取消清理链幂等（best-effort 任一步失败不阻断其他，pipeline.py:161-219）。

## 7. 报表生成取数口径

### 7.1 配置真源

`report_config` DB 表（非 formula_presets_seed.json——后者是公式管理 UI 预设库，876+ 条，architecture.md）。seed `report_config_seed.json` 实测 22 组配置 = 4 准则（soe_consolidated ×6 / soe_standalone ×6 / listed_consolidated ×5 / listed_standalone ×5）× 报表类型（balance_sheet/income_statement/cash_flow_statement/equity_statement/cash_flow_supplement 各 ×4 + impairment_provision ×2），合计 **1191 行**；行结构：row_code（BS-001…）/row_number/row_name/indent_level/is_total_row/formula/formula_category/formula_description/formula_source/parent_row_code。

加载时 `load_effective_report_configs`（report_engine.py:1246-1264 委托 formula_settings.effective_report）：准则行逐行用项目级 `project:{id}` 适配公式覆盖（spec formula-global-settings-sync R1.2）；project 行公式为空 = 项目停用该公式位，不回退准则行。

### 7.2 生成主流程（report_engine.generate_all_reports :1269-1400）

1. 生成前自动 `full_recalc`（:1297-1305）——修复方向符号/前缀继承等 recalc 逻辑修正后存量项目数据不刷新；上游失败必须阻断（继续用旧 TB 会把过期数字重新标 fresh）；skip_recalc 供调用方同事务已重算场景（ADR-FHIC-08）。
2. 公式依赖拓扑序求值（ADR-ISL-01）：小计行排在明细行之前时按行号求值必然"引用行未就绪"，plan_for_configs 生成求值位置；跨报表共享 row_cache（权益表引用利润表 IS-019），本轮成功行随算随入、失败行删除（report_row_compute.compute_row，ADR-FHIC-05）。
3. PriorPeriodResolver 上期/期初（:1332-1334）：资产负债表取本年期初数、流量表取上年项目，全部报表类型共用一份缓存。
4. 试算表口径陈旧检测：利润表结果追加 stale_trial_balance warning（:1352-1360，只提示不改数据）。
5. 写 report_snapshot 缓存 + Phase 16 版本戳（每报表类型一个，:1387-1388）；权益 eq_matrix 由导出路径内存回填不写库，手工编辑经 PUT /cell 落库（:1370-1372）。

### 7.3 公式解析与取数

- **列名映射** `_COLUMN_MAP`（report_engine.py:64-73）：期末余额/审定数→audited_amount、年初/期初余额→opening_balance、本期发生额→_period_amount（当前值−期初）、未审数→unadjusted_amount、RJE调整/AJE调整→对应列；`_use_opening`（资产负债表取期初）/`_use_unadjusted`（未审报表）切换语义（:679-682）。列名先经 `COLUMN_ALIASES` 注册校验（formula_engine 真源，:76-82）。
- **TB('code','col')**（:644-666）：单体路径按"科目及其所有子科目"前缀聚合（`_get_tb_rows_prefix`），逐行 `leaf_total` 叶子合计 + 父子不符告警；合并路径经 ConsolTrialResolver 注入（resolver Protocol :781-787，语义不变 R1）。
- **SUM_TB('a~b','col')**（:697-733）：区间宽集合只计叶子（ADR-FHIC-03，§4 规则 15）；`_report_tb_range` 校验区间合法（:85-91）。
- **发生额列**（:735-779）：`_get_occurrence_data` 严格取 active 余额表（strict=True）→ 原始码叶子（select_leaves）→ account_mapping 归集到标准码 → aggregate_occurrence；映射后直接累加不再剔叶子。
- **其他公式**：REPORT()/NOTE()/WP()/PREV()/AUX()/ADJ() 模式同文件注册（:55-61 import）。

### 7.4 报表↔试算科目核对与诊断链

审定表 TB 核对科目走 `report_account_mapping.py`（§4 规则 16）：无配置回退 fallback 保零回归；`project_context.tb_source_codes` 供追溯。报表不平诊断链（architecture.md §2026-07-25 沉淀）：报表层总计行（BS-039/BS-099）→ 分段合计（资产/负债/权益 BS-091）→ 公式层 formula_used 是否漏减备抵 → 试算表层 audited_amount → 源数据层 tb_balance 四列+方向 → 映射层未映射叶子。三层根治（已实施）：recalc 按方向带符号求和 + 未映射叶子最长前缀继承 + TB('父码') 前缀聚合含子科目。诊断工具域：`balance_diagnostics/`（cause_builders/data_quality_adapter/report_line_jump/unmatched_preset）+ `report_line_jump.py`。

## 8. 与相邻域的接口（供全景整合）

- **导入→底稿/报表**：LEDGER_DATASET_ACTIVATED → auto_match → recalc → 报表/附注/底稿 stale 传播；下游对象 bind_to_active_dataset 绑定 bound_dataset_id（dataset_query.py:229-262）；回滚事件 `_mark_downstream_stale_on_rollback`。
- **调整→底稿**：`POST /adjustments/sync-from-workpaper`（adjustments.py:209）幂等 source_ref='{wp_id}:{item_id}'；协作活跃时 409 COLLABORATION_LOCKED；V127 detail_account_code 精确推送底稿明细（前端 effectiveCode = detail || standard）。
- **一致性门控**：`consistency_gate/`（_gate.py:17-33 ConsistencyGate 组合 Base/E1/D4/Cycle/Helpers 五个 mixin，Property 10：overall=pass iff 所有 blocking 检查通过）+ `balance_diagnostics/`（报表不平归因）。
- **状态机统一件**：`state_machines/base.py:24` StateMachine/Transition 声明式（adjustment/disclosure/misstatement/report/workpaper 五套，adjustment_sm.py:14-52 六个转移含 submit/approve/reject/withdraw/revise/revoke）。
- **事件总线**：EventBus（debounce 500ms）串联 调整→试算表→报表→附注→底稿；导入侧事件走 `import_event_outbox`（至少一次，worker 补发，pipeline 内联发布优先）。

### 8.1 数据域事件驱动触发链（本次实测）

| 事件 | 发布点 | 消费动作 |
|------|--------|----------|
| LEDGER_DATASET_ACTIVATED | dataset_service.activate（outbox 入队 :293-300）+ pipeline 内联发布（pipeline.py:877-889） | _auto_map_on_dataset_activated → auto_match → recalc_unadjusted → 报表/附注/底稿 stale |
| LEDGER_DATASET_ROLLED_BACK | dataset_service.rollback（outbox :452-468，载荷含 old/new dataset_id） | _mark_downstream_stale_on_rollback → 下游 is_stale 标记 |
| ADJUSTMENT_APPROVED / ADJUSTMENT_REVIEW_REVOKED | 复核提交/撤回 | adjustment_approved_recalc_handler（:18）→ recalc_adjustments + recalc_audited → TRIAL_BALANCE_UPDATED（extra.trigger 区分审批/撤回；tb_recalc_committed=true 时跳过兼容重算） |
| REPORT_ROW_CHANGED | 报表行变更（publish_events 可关） | affected/stale 行增量重算（report_row_compute 同套） |
| a13:push-misstatement | 底稿推送错报 | unadjusted_misstatements 入表（≠调整分录） |

## 9. 风险与观察（本次实证发现）

1. **表头映射三真源**：identifier._MERGED_HEADER_MAPPING、ledger_recognition_rules.json column_aliases、smart_import_engine._MERGED_HEADER_MAP 三处需同步（architecture.md 已警示 v2/legacy 必须同步改），是口径漂移高发区——建议收敛为单一规则文件加载。
2. **tb_aux_balance_summary 无 ORM**：裸 SQL 表仅 V207 定义 + rebuild 函数触碰；代码注释（smart_import_engine.py:3176）显示"源表列 = aux_type，写入时映射 dim_type"——新增聚合逻辑需直接查迁移确认列名，存在 ORM 盲区。
3. **models `__tablename__` 计数 375 vs 基线 376**：差 1 可能来自基线时点差异或未纳入 metadata 的模型，不影响结构结论；表盘点以本次枚举为准。
4. **standard_account_chart.json 实测 174 科目** vs architecture.md 记载 166：以文件为准，建议文档修订。
5. **force_activate 审批链完整性**：pipeline 仅把 force_skipped_findings 记入 validation_summary（pipeline.py:737-744），force_submit 持久化于 ImportJob（dataset_models.py:229-235）；独立的强制激活审批 UI/双人授权闭环是否完备，本次未核实（超出数据域范围）。
6. **company_code 默认值不一致风险**：trial_balance_service 各方法默认 company_code="001"，而 writer.bulk_write_staged 默认 default_company_code="default"（writer.py:714）——单体项目正常路径显式传参不受影响，但新增调用点漏传时会产生双 company 口径，建议统一常量。
7. **validate_four_tables 第 3 项取"最接近维度类型"**：多维度类型全部汇总均应等于主表（ADR-001 性质），实现只报"最接近的一个"的 warning——多个维度类型同时失衡时信息密度降低，但与"如实报出差异"注释一致，属已知取舍。

## 10. 数据域 API 端点清单（本次实测，路由前缀均已核实）

**导入（ledger_import_v2，prefix=/api/projects/{pid}/ledger-import，8 端点）**：`POST /detect`(:104 探测/识别)、`POST /submit`(:228 提交导入作业)、`GET /jobs/{job_id}/stream`(:405 SSE 进度流)、`GET /jobs/{job_id}/diagnostics`(:433)、`POST /jobs/{job_id}/retry`(:507)、`POST /jobs/{job_id}/takeover`(:570)、`POST /jobs/{job_id}/resume`(:661)、`GET /active-job`(:694)。常量：MAX_FILES=20、MAX_TOTAL_SIZE_BYTES=500MB（:43-44）。

**数据集版本（ledger_datasets，同前缀，10 端点）**：`GET /datasets`(:29)、`GET /datasets/active`(:55)、`GET /datasets/history`(:84)、`POST /datasets/{dataset_id}/rollback`(:162)、`GET /activation-records`(:206)、`GET /jobs`(:229)、`GET /artifacts`(:268)、`GET /jobs/{job_id}`(:293)、`POST /jobs/{job_id}/retry`(:324)、`POST /jobs/{job_id}/cancel`(:347)。

**legacy 导入（data_import，prefix=/api/projects/{pid}/import，6 端点）**：`POST ""`(:42，20MB 分流)、`GET /{batch_id}/progress`(:92)、`GET /batches`(:106)、`GET /check-duplicates`(:116)、`POST /{batch_id}/rollback`(:131)、`POST /preview`(:146)。

**试算表（trial_balance，prefix=/api/projects/{pid}/trial-balance，9 端点）**：`GET ""`(:34)、`POST /recalc`(:181)、`GET /balance-check`(:264)、`GET /trace`(:334)、`GET /summary-with-adjustments`(:396)、`GET /consistency-check`(:414)、`GET /freeze-status`(:451)、`PUT /freeze`(:478)、`GET /export`(:538)。

**调整分录（adjustments，prefix=/api/projects/{pid}/adjustments，25 端点）**：`GET ""`(:110)、`POST ""`(:190)、`POST /sync-from-workpaper`(:209)、协作五件套 `/collaboration/inbox`(:283)/`assign`(:306)/`acknowledge`(:368)/`contribute`(:384)/`confirm`(:404)/`reject`(:420)、`GET /by-source-ref`(:437)、`POST /batch-commit`(:450)、`POST /preview-impact`(:486)、`PUT|DELETE /{entry_group_id}`(:542/:561)、`POST /batch-delete`(:585)、复核 `/review`(:613)/`revoke-review`(:678)、`POST /{entry_group_id}/convert-to-misstatement`(:734)、`GET /summary`(:864)、`GET /account-dropdown`(:885)、`GET /wp-summary/{wp_code}`(:899，410 Gone)、`GET /export-summary`(:923)、`GET /export-template`(:970)、`GET /{entry_group_id}/related-workpapers`(:1636)。子路由：adjustment_import(prefix …/adjustments/import)、adjustment_client_booking、adjustment_review、adjustment_treatment。

**查账/穿透（ledger_data / ledger_penetration，7+ 端点）**：ledger-data（prefix=/api/projects/{pid}/ledger-data）：`GET /summary`(:92)、`DELETE ""`(:107)、`POST /dedup`(:160)、`GET /trash`(:202)、`POST /restore`(:217)、`POST /incremental/detect`(:256)、`POST /incremental/apply`(:307)。ledger-penetration（prefix=/api/projects/{pid}/ledger）：四表穿透 + `/balance-tree`（§3.4 校验铁律落点，only_with_activity 差异化规则 :1479-1502）+ voucher_links 同前缀挂载。

## 11. activate / rollback 交互时序（可直接用于正式文档）

```mermaid
sequenceDiagram
    participant FE as 前端
    participant API as ledger_import_v2 router
    participant W as ImportJobRunner(Worker)
    participant P as pipeline.execute_pipeline
    participant DS as DatasetService
    participant OB as import_event_outbox
    participant EH as event_handlers

    FE->>API: POST /detect → POST /submit
    API->>W: 入队 ImportJob(pending)
    W->>P: _execute_v2(job, attempt_id)
    P->>DS: create_staged(staged)
    P->>P: parse→convert→validate→bulk_write_staged(Tb*)
    P->>P: evaluate_activation 门控(L1/L2/L3)
    alt blocking 且未 force
        P->>DS: mark_failed(cleanup_rows)
        P-->>FE: 失败(阻塞项清单)
    else pass
        P->>DS: activate(staged)
        DS->>DS: integrity check(行数核对)
        DS->>DS: 旧active→superseded · staged→active
        DS->>DS: ActivationRecord + retention
        DS->>OB: enqueue LEDGER_DATASET_ACTIVATED
        P->>OB: publish_one(内联发布)
        OB-->>EH: 事件→_auto_map_on_dataset_activated→auto_match→recalc
        P->>P: rebuild_aux_balance_summary(tb_aux_balance_summary)
        P-->>W: PipelineResult(四表行数)
        W-->>FE: job completed(SSE stream)
    end
    Note over FE,DS: 回滚：POST /datasets/{id}/rollback<br/>action_lock 互斥 → final/eqcr 绑定则 409<br/>active→rolled_back · previous→active<br/>ActivationRecord(rollback) + ROLLED_BACK outbox
```

## 12. ledger_import 模块文件地图（本次实测 43 个 .py）

- **管线主干**：pipeline.py（930 行纯数据管线）、orchestrator.py、phases.py、append_stage.py（追加/凭证对账）、writer.py（写入+激活包装）、validator.py（L1/L2/L3 三级校验）、submit_gate.py、unit_confirmation_gate.py。
- **识别/解析**：detector.py、identifier.py（1130+ 行三路识别）、parsers/excel_parser.py、parsers/excel_parser_calamine.py、parsers/csv_parser.py、encoding_detector.py、adapter_selection.py、year_detector.py、duration_estimator.py。
- **转换/口径**：converter.py（795+ 行 v1/v2 双版本）、direction_resolver.py、direction_derivation.py、sign_anomaly_detector.py、sign_convention_guard.py、sign_convention_types.py、aux_dimension.py、column_mapping_service.py、confirmed_mapping_dto.py、conversion_result.py、detection_types.py、base_token_resolver.py。
- **数据集/批次治理**：dataset_service.py（模块外，同域依赖）、attempt_service.py（CAS 状态机）、mapping_history_service.py、merge_strategy.py、retention_policy.py、recovery_classifier.py、global_concurrency.py、upload_security.py。
- **观测/诊断**：profiler.py、profiler_report.py、metrics.py、scale_warnings.py、error_hints.py、errors.py、content_validators.py、validation_rules_catalog.py。

## 13. 口径术语表（读代码前的最小词汇集）

| 术语 | 含义 | 权威定义处 |
|------|------|-----------|
| 叶子（leaf） | 同数据集下不存在 `code+'.'` 前缀子科目的最明细行；叶子和==父科目额（Property 1） | tb_balance_rollup.py:25；leaf_aggregation.py:104 |
| 借正贷负（debit_positive） | 余额按借方为正/贷方为负存储的口径（v1） | consistency_gate/_tb_sign.py:7 |
| 自然正数（v2_positive / category_natural_positive） | 按科目类别自然方向存正数（资产费用借正、负债权益收入贷正） | trial_balance_service.py:233-236；_tb_sign.py:8 |
| 无符号绝对值+方向列 | closing_balance 存绝对值、性质在 closing_direction 的存储约定（V064） | audit_platform_models.py:302-308；converter.py:206 |
| 最长前缀继承 | 未映射叶子取 LENGTH(original_account_code) DESC LIMIT 1 的祖先标准码 | tb_balance_rollup.py:46 |
| 单边发生额 | 损益类取贷方（收入）/借方（费用）原始发生额，不做借贷轧差 | trial_balance_service.py:241-249 |
| entry_group_id | 调整分录组锚点：一组借贷行、协作接力、修订号共享同一 id | adjustments.py:675；:984 |
| bound_dataset_id | 下游对象冻结的数据集版本（签字合规语义） | dataset_query.py:47-52、:229 |
| staged 隔离 | 未激活数据靠 dataset.status=staged 隔离，不依赖 is_deleted | ADR-002；pipeline.py:456-461 |
| 至少一次事件 | outbox 内联发布优先、失败 worker 重放（publish_one 对 published 行幂等） | pipeline.py:863-889 |

## 14. 测试锚定（本次实测存在的关键测试文件）

- 数据集版本：`backend/tests/integration/test_dataset_rollback_view_refactor.py`（4 用例：rollback 只切 metadata/首版无 previous/跨项目隔离/双 active 查询隔离）、`test_dataset_purge_basic.py`、`backend/tests/ledger_import/test_dataset_concurrent_isolation.py`、`test_dataset_service_activate_view_refactor.py`、`test_dataset_service_rollback_view_refactor.py`、`test_dataset_unit_contract.py`、`test_dataset_bound_tables_classified_pg.py`。
- 试算表口径：`test_trial_balance.py`、`test_trial_balance_row_contract.py`、`test_trial_balance_sign_passthrough.py`（带符号透传）。
- 调整分录：`test_adjustments.py`、`test_adjustment_group_lifecycle.py`、`test_adjustment_collaboration.py`、`test_adjustment_client_booking.py`、`test_adjustment_detail_account_code.py`（V127）、`test_adjustment_sync.py`/`test_adjustment_sync_mirror.py`（V124 双写）、`test_adjustment_workpaper_publish_gate.py`、`test_adjustment_concurrency_and_rls_pg.py`、`test_adjustment_full_chain_pg.py`、`test_adjustments_preview_impact.py` 等 30+ 文件。
- 报表引擎：`test_report_engine.py`、`test_report_engine_equity_matrix.py`、`test_report_engine_mode_fallback.py`、`test_report_engine_unadjusted_equity.py`。

以上文件均在本次实测中确认存在（glob 命中），可作为回归基线入口。
