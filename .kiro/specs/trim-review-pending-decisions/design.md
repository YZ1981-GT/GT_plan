# 设计：C 类裁剪复盘待决事项收口

## 1 R1 整册组件子底稿

### 1.1 现状

`wp_account_host._locate_host` 是子底稿判定的唯一入口，四个调用方都经它：

| 调用方 | 用途 |
|---|---|
| `routers/wp_account_host`（`resolve_account_host`） | 前端打开子底稿时问「要不要转主底稿」 |
| `formula_hub/table_linkage`（`host_workpaper_id`） | 保存联动落到主底稿 |
| `acnr/manifest._host_wp_id`（`host_workpaper_id`） | 批量导入导出的页签目标 |
| `wp_sub_merge.merge_sub` | 存量子底稿数据并入主底稿 |

判据 `same_account_component`：子编码与科目主编码映射到同一个组件、组件名以科目编码开头。B60 / B60-1 都映射 `b60-strategy`，满足判据。但 `GtB60Bundle.vue` 按 `wpIdMap[页签编码]` 给每个页签单独读写各自底稿，B60-1 的数据本就不在 B60 上。同样满足判据的 A / B / C 类子底稿只有 B60、C23、C24；C23 / C24 的子页签读写主底稿 id（数据是同一份），转过去没问题。

### 1.2 方案

`PER_SHEET_BUNDLES = frozenset({"b60-strategy"})` + `is_per_sheet_bundle(code, overrides)`，在 `_locate_host` 里与「不是同组件」一样返回 `(项目, 编码, None, None)`。四个调用方不改：打开不转、不比对分叉、写入方拿到它自己、归一跳过。

### 1.3 放弃的方案

- **照常转主底稿、只是不算分叉**（第一版实施）：浏览器实测转到 B60 后主底稿页面退回表格模式（「当前因配置未就绪暂用表格模式」），B60-1 的工时表看不到。
- **在 `ChecklistResponseWriter` 里把子底稿 id 换成主底稿**：整册写 B60-1 的条目会被写到 B60，B60-1 页签反而读不到。

## 2 R2 撤回复核

### 2.1 现状

`AdjustmentReviewCoordinator.revoke` 调 `change_review_status(allow_approved_revoke=True)` 把分录退回草稿，`adjustment_review_tasks` 不动 ⇒ 任务停在 `approved`。表的状态约束允许 `pending / approved / rejected / withdrawn / stale`，唯一索引 `uq_adjustment_review_tasks_active_group` 只覆盖 `pending`。

### 2.2 方案

`adjustment_review_task_service.revoke_task(db, project_id, entry_group_id, reason)`：锁定本组最近一条 `approved` 任务（按 `decided_at` 倒序），改 `stale`、写原因、`revision += 1`，`decided_by` / `decided_at` 不动。`revoke` 在 `change_review_status` 之后同一事务调用。导出 `_TASK_STATUS_LABELS` 把状态译成中文。

人员姓名：`build_full_projection(..., with_names=True)` 时 `_attach_review_names` 用 `adjustment_hall_notify.display_names`（与列表「编制人」同一取法）补 `assigned_reviewer_names` / `submitted_by_name` / `decided_by_name`，原 id 字段不动。只有 Excel 导出传 `True`；JSON 导出与 EQCR 快照（`build_snapshot_projection`）不传，快照内容与此前一致，不会因多出字段在快照对比里显示变化。

存量脚本 `scripts/fix/void_revoked_review_tasks.py`：选出「任务 `approved`，分录组还有行（含回收站里软删的），但没有一行是已批准」的任务，改 `stale`、原因「已撤回复核（存量修正）」、修订号加 1；分录行已不存在的组归孤立记录清理，不在这里处理。默认演练并回滚，`--apply` 先把整行写成 JSONL 备份再提交。

### 2.3 放弃的方案

- **保持已批准**：复核历史与导出显示已批准，与分录实际状态矛盾。
- **新增「已撤回复核」状态**：要改约束加迁移；`stale` 的含义（分录内容变了、原批准不再作数）与撤回一致，靠原因区分即可。
- **覆盖 `decided_by` 为撤回人**：丢掉批准人。撤回人与时间在审计日志里有。

## 3 R3 在线编辑内容

`_online_content_versions` 改为 JOIN `working_paper_content_representation`、只数 `artifact_id IS NOT NULL` 的版本。全库只有 4 个回溯版本（四川 D3-1 / D3-2），都没有表示行。

放弃「按来源列举（只数 onlyoffice）」：html 版本同样带文件产物，B60-1 的 4 个 html 版本会被漏掉。

## 4 R4 附注模块修法

问题：附注章节顶层 `name / headers / rows` 是模板生成时的首表镜像，有 `sub_table_data` 后推送只改子表，读顶层的方拿到旧值（华氏 K1）。

采用读取侧当前视图 `current_table_view` / `effective_table_data`：读的时候把底稿来源章节的顶层换成当前子表，只在内存。已实施（`trim-review-residual-fixes` R1）。

不在写入侧刷新顶层镜像，原因：
1. 读接口的投影器按设计不把 `_tables` 落库，写入侧刷新等于另造一份要同步的副本。
2. 前端保存会把读到的整份顶层带回去，旧页面保存一次就把刷新过的镜像改回旧值。
3. 每次推送都改顶层会让内容摘要与 CAS 版本变动更频繁，增加并发冲突。
4. 顶层 `_cell_meta` 跟着首表，整体替换会丢。
5. `has_obscured_data` 的判断依赖顶层与子表的关系，行为会变。
6. 写入方很多，漏一个这个缺陷就回来；读取方收口在一个函数里。

## 5 R4 OnlyOffice

有服务地址、没配 JWT 密钥时照常启用，回调不校验签名。用户 2026-12-31 定为保持现状，本 spec 不改代码。
