# 设计：C 类裁剪收口后的遗留问题修复

## 1 决策

| 编号 | 决策 | 不选的方案与原因 |
|---|---|---|
| D1 | OnlyOffice「启用」保持按服务地址判定（a60198b6a 的产品决策），两个测试按现行语义重写并钉住「有地址无密钥 ⇒ 启用」 | 改回「地址 + 密钥」才启用：会让不配密钥的开发容器不能在线编辑；回调无密钥即放行是平台通行写法，收紧要另立 spec 统一 |
| D2 | K1 附注主表照 D2 加试算表保护（模型与试算表不一致按试算表列示 + 来源 HINT + 告警）；K1-4 模块同步改为只取已审批分录组 | 后端把已审批调整写进 K1-1 AJE / RJE：K1-1 的调整列现在由 K1-4 按净额整体替换写入，再加一个后端写入方就是两个写入方互相覆盖；附注跟随试算表已满足「随调整分录变化」 |
| D3 | 回收站永久删除清理的范围按「属于这个分录组的工作流数据」划：复核任务、处理事件、客户入账、单组通知删除；试算表变更历史、值来源、审计日志保留 | 全部按 project 外键推导删除：那是整个项目永久删除的口径，单个实体永久删除平台先例（附件）只删自己的数据 |
| D4 | 多组批量通知（一条通知涉及多个分录组）保留不动 | 从 `entry_group_ids` 里摘掉这一组：会改写已发出的通知内容，收益小 |
| D5 | 子底稿冲突条目以主底稿为准，只有带抽凭批次（`_gt.b`）的抽凭行按（批次，凭证键）并入 | 按 `updated_at` 取新：华氏 D2-1 子底稿更新但只有 6 个字段、行号与主底稿 0 重合；安徽 H1-3 子底稿更新但是关联自动写入。通用按行号合并会把主底稿删过的行加回来 |
| D6 | 在线编辑内容不合并，子底稿有内容版本即算分叉、不转 | 把内容版本迁到主底稿：内容是整份文件，主底稿可能也有自己的版本，无法自动合并 |
| D7 | 依赖真实数据的 `_pg` 用例：数据前提不满足就带原因跳过；前提检查直接查原始表、不经被测函数 | 写死 UUID：项目重建或软删后无原因变红 |

## 2 R1 测试修复（按诊断报告逐项）

- 权限世界 `tests/authz_world.py`：`get_current_user_stream` 登记为与 `get_current_user` 同一个可替换点并在 `client_for_app` 里替换；`require_project_access_stream` 加入 `PRODUCTION_GATES`；同步三处钉死清单（`test_authz_world.py`、`test_permission_cache_removed.py`）。`test_authz_world.py` 同时改为七张表。
- `test_deliverable_generation_membership_auth.py`：一致性桩改打 `note_export_confirmation_api`；一键生成放行用例改测 `/deliverables/trio`，旧入口归入「已退役」组断言完整 410；两个附注下载入口按「409 待确认 → 带令牌重发」走；`_send` 加超时，门禁回归时报错而不是挂住。
- 审计日志桩污染：6 处实例级打桩改为类级；新增 AST 守卫扫 `backend/tests`，禁止对 `audit_logger` 实例 `setattr(..., "log_action", ...)` 和字符串形式 `"...audit_logger.log_action"`。
- 交付中心 6 个 SQLite 夹具补 `AuditChainHead.__table__`；Property 55 补 `STORAGE_ROOT` 指向临时目录；OnlyOffice 两例按 D1 重写；`deliverable.py` 未配置地址的提示改为「OnlyOffice 服务地址未配置……」。
- `test_deliverable_version_file_integrity_pg.py` 两例改在一次性 PG 库里自造数据（先例 `consol_operation/test_consol_five_pg_e2e.py::_throwaway`）。
- `test_route_body_project_id_consistency.py` 子进程设 `PYTHONIOENCODING=utf-8` 并按 UTF-8 解码；同型 5 处一并改。
- `test_cutoff_sampling_pbt.py` 改为表达式只建一次的断言，并补抽凭口径分流。
- `test_formula_push_k2_canary_pg.py` 库名检查挪到 DDL 之前，报错点名 `GT_PG_DISPOSABLE_DB`。
- `test_trim_subject_scope_pg.py` 按项目名找项目、拆成两例、数据前提不满足带原因跳过；`tests/_voucher_real_projects.project_by_name` 加 `include_deleted`。
- `test_voucher_sampling_batch_wiring.py` 四例改 `async def`；同型 12 个文件 80 处同步 `get_event_loop()` 一并改。

## 3 R2 K1 附注

新增伴生 `formula_hub/k1_note_main.py`（与 `d2_note_main` 同放 formula_hub，纯函数便于单测）：
- `tb_gap(entries, tb_data) -> str | None`：K1-1 原值审定合计（`k1_calc.audited_receivable`）对 1221 期末、坏账审定合计对 1231-03 期末，任一差 ≥ 0.01 返回原因；试算表没取到返回 None。
- `note_ending(entries, tb_data) -> (值, 是否取到)`：没存过 K1-1 条目 ⇒ 试算表净值（现行为）；有条目且 `tb_gap` 为空 ⇒ 模型净值；有差 ⇒ 试算表净值并 `formula_inputs.emit("HINT", "附注取试算表：…")`。
- `warnings(entries, tb_data)`：有差 ⇒ `["K1：{原因}，附注主表按试算表列示"]`。
`K1Binding.note_rows` / `entry_warnings` 改调这三个函数，`entry_warnings` 保留原 K1-2 明细告警。

前端 `useK1Adjustment.syncFromAdjustmentModule`：只取 `review_status === 'approved'` 的分录组；分录组命中条件改为有 1221 行或 1231-03 行；`readK14AdjustmentNets` 的坏账判定排除 1231-01 / 02 / 04 / 05（手工行用的 `1231` 仍计入）。

## 4 R3 回收站清理

新增 `services/adjustment_group_purge.py`：
- `purge_group_records(db, project_id, entry_group_id) -> dict[str, int]`：按顺序删处理事件（先删 `reverses_event_id` 非空的，再删其余，避免自引用 RESTRICT）、客户入账、复核任务（`adjustment_review_tasks` 全部状态含软删）、单组通知（`related_object_type='adjustment' AND related_object_id=组` 且 `metadata.entry_group_ids` 只有这一组）；返回各表行数。
- `misstatement_refs(db, project_id, entry_group_id) -> int`：引用本组调整行的未更正错报数。
`recycle_bin._purge_adjustment_group`：先查错报引用（有则 409），删明细与分录行后调 `purge_group_records`，写一条审计日志（`action="adjustment_group_purged"`，details 含分录编号与各表行数）。四个入口都经这个函数。

存量清理脚本 `scripts/fix/purge_orphan_adjustment_group_records.py`：找出分录组已无任何 `adjustments` 行的复核任务 / 处理事件 / 客户入账 / 通知，默认演练回滚，`--apply` 前整行备份到 `backend/backups/`，同样调 `purge_group_records`。

## 5 R4 子底稿归一

- 根因：`table_linkage.on_workpaper_saved` 开头把 `wp_id` 解析为科目主底稿（新函数 `wp_account_host.host_workpaper_id(db, wp_id)`：同组件子底稿返回主底稿 id，否则原样返回，不做分叉判定），后续 E1 / F / G / H / I / J-K / L / M-N 与注册表分支都用主底稿 id。
- 判定：`_blank` 认 `[]` / `{}` / `null`；`resolve_account_host` 再查子底稿是否有 `working_paper_content_version`，有则追加一项「在线编辑内容（N 个版本）」。
- 归一工具 `scripts/fix/merge_sub_workpaper_data.py`（判定规则放纯函数 `services/wp_sub_merge.py` 便于测试）：
  - 条目分类：`blank` / `same` / `missing`（复制）/ `derived`（`updated_by` 为空，或条目名以 `-seed-meta`、`-synced-tables`、`-overrides`、`note-sync` 结尾）/ `sampling_rows`（JSON 数组且行带 `_gt.b`）/ `conflict`。
  - `sampling_rows`：主底稿行 + 子底稿中（批次，凭证键）不在主底稿的行；子底稿这些批次的 `sampled_vouchers` / `sampling_records` / `workpaper_extraction_log` 改挂主底稿。
  - `derived` / `conflict`：保留主底稿，子底稿行删除（已备份）。
  - 写主底稿经 `ChecklistResponseWriter`；删子底稿行与 `formula_value_provenance` 中 `wp:{子底稿}:` 前缀的行前整行备份。
  - 执行前查主底稿当前编辑锁，有未释放的锁就跳过该底稿并报告。

## 6 R5 存量数据执行顺序

1. 备份 → 孤立复核记录清理脚本演练 → `--apply`。
2. 三个项目业务分类：经项目向导保存基本信息入口写 `business_category='C'`（服务层 `project_wizard_service` 同一路径，写审计日志）。
3. 子底稿归一演练 → 核对报告 → `--apply` → 对账脚本复查。
4. 陕西华氏统一刷新一次，核对 K1 附注期末 = 试算表净值、刷新告警含 K1 差额说明。

## 7 风险

- K1 附注值会变：6 个项目附注改按试算表净值列示（坏账准备从 0 变为试算表数），这是正确方向（附注与报表一致）。
- 子底稿归一改写真实项目数据：全部可由备份还原；抽凭批次并入后可在抽凭台账按批次撤销。

## 8 实施后更新（2026-12-31）

> 以下是实施中与上文不同或补充的地方；上文原样保留。

- **D3 清理范围补齐**：除复核任务、处理事件、客户入账、通知外，还删协作（`adjustment_collaboration`）及其事件、分录组编辑锁。`adjustment_import_group_results`（导入任务历史）保留。永久删除的审计记录写进平台审计表 `audit_log_entries`（`action_type='adjustment_group_purged'`），共享库里的 `audit_log` 是 Metabase 的表。
- **D4 改为「涉及的分录组都已不存在才删」**：通知涉及的组 = `metadata.entry_group_ids` 全部 + `related_object_id`；候选按 `related_object_id = 本组` 或 metadata 文本包含本组 id 找（批量通知的 `related_object_id` 只是第一组）。原规则「只删单组通知」在存量里留下 2 条批量通知，它们涉及的组全部已删、永远没人处理。仍有组存在的批量通知照旧保留不改写。函数 `_delete_dead_group_notifications`。
- **D5 细化**：
  - 抽凭行按批次（`_gt.b`）整批并入，不按（批次，凭证键）逐行并：同一张凭证常有多行身份相同，逐行会丢行。
  - 子底稿在抽凭三表（`sampled_vouchers` / `sampling_records` / `workpaper_extraction_log`）里的行全部改挂主底稿，不限于并入的批次；撞唯一约束的行留在子底稿并记 `kept_rows`。
  - `copy` 保留子底稿原编制人，`merge` 保留主底稿编制人；主底稿条目 `FOR UPDATE`；主底稿编辑锁心跳在 10 分钟内则跳过该子底稿。
  - `same` 也包括只差 `wp_ref` 的条目；`derived` 后缀补 `-tb-data`。
- **R5 业务分类**：经 `PUT /api/projects/{id}/wizard/basic_info` 用向导现有基本信息 + `business_category="C"` 保存。执行前核对三个项目的向导数据与项目列逐字段一致，执行后其余 17 列零变化。
- **K1 附注写入位置**：推送写 `sub_table_data["其他应收款"]`，页面与导出读这里；章节顶层 `rows` 是旧格式镜像，`sync_first_table_mirror` 对有 `sub_table_data` 的章节不动，所以顶层 `rows` 仍可能是旧数（原有行为，不在本 spec 改）。底稿披露同步覆盖后由 `reapply_pushed_cells` 恢复推送值，华氏实测同步后仍是试算表净额。
- **未改的发现**：撤回复核（revoke）不改复核任务状态，因为覆盖 `decided_by` 会丢掉批准人。

> 更正（2026-12-31 复盘）：上面「页面与导出读这里」只对附注页面和 Word 导出成立；附注校验、高级查询附注数据源、附注合计与试算表一致性检查当时直接读章节顶层旧镜像（华氏 K1 读到原值 266,734,721.92）。已由 spec `trim-review-residual-fixes` R1 改为读当前子表。
