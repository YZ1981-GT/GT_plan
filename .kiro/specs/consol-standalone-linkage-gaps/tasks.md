# 合并与单体联动断点修复 — 任务

- [x] 1. 统一刷新通知上级合并项目（R1）
  - `consol_trial_stale_handler` 抽出 `notify_consol_parents_tb_changed`，`handle_child_tb_updated` 改调它
  - `formula_hub/refresh.run_refresh` 在 `recalc_tb` 提交后调用，摘要写通知数 / 错误
  - 顺带：`mark_consol_trial_stale` 与 `_find_consol_parents` 由裸 SQL 改 ORM 表达式（SQLite 下 UUID 字符串比较对不上 ⇒ 原实现在测试库里恒找不到上级）；`_find_consol_parents` 由递归改循环 + 已见集合防环
  - _需求：R1.1~R1.4_

- [x] 2. 三码变动标全受影响链（R2）
  - `ConsolNoteStaleSource.GROUP_TREE_CHANGED`
  - `group_links.sync_group_links` 祖先闭包、合并附注标待更新、提交后三类广播
  - _需求：R2.1~R2.4_

- [x] 3. 测试与回归
  - 新增 `tests/test_consol_standalone_linkage_gaps.py` 6 例（R1 三例 + R2 两例 + 环防护一例）全过；进程内变异 4/4 打红（去祖先闭包 / 去附注标记 / 去刷新通知 / 去新增广播）
  - 回归 25 个相关测试文件：本改动 19 failed / 534 passed，HEAD 基线 worktree 19 failed / 528 passed，失败集合差集 ∅（多出的 6 个通过即新文件）；聚合守卫 `test_group_topology_lock` / `test_group_links` 的 E 行逐行一致（26=26）
  - 基线已红的 19 例（与本 spec 无关，未处理）：`test_deliverable_generation_membership_auth` 8、`test_group_topology_lock` 5、`test_group_links` 3、`test_ctree_endpoints` 1、`test_group_code_entry_cas_mutations` 1、`test_consol_note_stale_state` 迁移回滚 1
  - 未做：真库 / 浏览器实测（本 spec 只改后端通知；合并页提示条读既有 `is_stale` 与 SSE，未在浏览器复核）
  - _需求：R1、R2_
