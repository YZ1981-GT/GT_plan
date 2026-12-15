# 合并与单体联动断点修复 — 设计

## 1. 现状（2026-12-14 grep 确认）

| 链路 | 代码 | 现状 |
|---|---|---|
| 子企业试算表变动 → 合并试算 | `consol_trial_stale_handler.handle_child_tb_updated`（订阅 `TRIAL_BALANCE_UPDATED`） | 沿 `parent_project_id` 递归标 `consol_trial.is_stale` + `broadcast_stale` |
| 统一刷新重算试算表 | `formula_hub/refresh.py` `recalc_tb` → `chain_orchestrator._step_recalc_tb` → `full_recalc` | 两处都不发事件 ⇒ 上级不知情 |
| 统一刷新附注 | 公式推送 `formula_push/note_events.py`、离屏刷新经附注接口 | 已发 `NOTE_SECTION_SAVED` ⇒ 合并附注按绑定标待更新（已通） |
| 三码变动 | `group_links.sync_group_links` | 只标直接新旧上级的 `consol_trial`；只广播 `consol.scope_changed` |
| 合并页提示 | `consol_push_runs.push_status`（读 `consol_trial.is_stale`）、`ConsolidationIndex.vue` 监听 `consol.note_stale` / `consol.scope_changed` | 标了就能看到 |

`TRIAL_BALANCE_UPDATED` 订阅者：公式推送 triggers、合并试算待更新、合并附注自动刷新、程序表缓存、地址坐标缓存、级联日志。统一刷新若发它，公式推送会在后台再跑一遍并与刷新任务的「公式推送」步骤争锁（`ADVISORY_LOCK_TIMEOUT_MS` 120 秒）⇒ 不发，直接调合并通知。

## 2. R1 方案

- `consol_trial_stale_handler` 抽出 `notify_consol_parents_tb_changed(project_id, year, *, session_factory=None) -> list[UUID]`：开新会话、`_find_consol_parents` 找上级、`mark_consol_trial_stale`、提交、`broadcast_stale`；`handle_child_tb_updated` 改为调用它（行为不变）。
- `refresh.run_refresh` 在 `recalc_tb` 步骤提交且非「跳过」后调用它（传入 `run_refresh` 的 `session_factory`，测试可注入），结果写 `summary["consol_parents_notified"]`；异常写 `summary["consol_notify_error"]`，不改步骤状态。与 `link_workpapers` 的提交后广播同一位置、同一写法。

## 3. R2 方案

`sync_group_links`：
1. 写链接后（同一事务内）算祖先闭包：`frontier = affected`，循环查 `Project.parent_project_id`，去掉已见过的，直到为空（`seen` 集合防环）。
2. `consol_trial` 的 UPDATE 范围由 `affected` 改为闭包。
3. 新增 `consol_note_data` UPDATE：闭包内当年、`is_stale = false` 的行写 `stale_values(GROUP_TREE_CHANGED)`；按项目统计行数。
4. `_broadcast_after_commit` 改记闭包；提交后 `_flush_pending_broadcast` 对每个项目发 `consol.scope_changed`（原有）、`consol.push_stale`（`source_project_id` 填该合并项目本身：树变动没有单一来源企业，前端不读该字段）、`consol.note_stale`（`reason=group_tree_changed`，`stale_count` 为本次标的行数）。
5. 返回值仍为 `affected`。

`consol_note_stale_state.ConsolNoteStaleSource` 新增 `GROUP_TREE_CHANGED = "group_tree_changed"`；`stale_reason` 是 `VARCHAR(40)` 无 CHECK 约束 ⇒ 不需迁移。

## 4. 测试

- `tests/test_consol_standalone_linkage_gaps.py`（真 SQLite + 真 ORM）：
  - R1：单体 → 中间合并 → 顶层合并三层，`run_refresh` 注入只做 `recalc_tb` 的步骤函数与同库 `session_factory` ⇒ 两级合并试算都标待更新、`broadcast_stale` 收到两个项目、摘要 `consol_parents_notified == 2`；通知抛异常 ⇒ 步骤仍 completed、摘要带错误；步骤失败 ⇒ 不通知。
  - R2：改子企业上级代码使其从中间合并挪到另一合并 ⇒ 新旧上级及顶层（祖父）的合并试算与合并附注都标待更新、原因 `group_tree_changed`；已待更新行原因不被覆盖；回滚不广播；返回值仍只含直接上级。
- 回归：`test_group_links_sync.py`、`test_consol_note_stale_state.py`、formula_hub 刷新相关测试。
