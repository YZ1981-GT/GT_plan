# 任务：C 类裁剪复盘待决事项收口

- [x] 1. 整册组件子底稿不算同组件子底稿（R1）
  - `wp_account_host.PER_SHEET_BUNDLES` / `is_per_sheet_bundle`，`_locate_host` 排除；单元测试与真 PG 归一测试
- [x] 2. 撤回复核作废已批准任务（R2.1~2.3）
  - `adjustment_review_task_service.revoke_task`、`AdjustmentReviewCoordinator.revoke` 调用、导出状态中文；测试
- [x] 3. 存量复核任务修正（R2.4）
  - `scripts/fix/void_revoked_review_tasks.py` 演练 → 备份后执行 → 复跑为 0
- [x] 4. 在线编辑内容只数带文件产物的版本（R3）
  - `_online_content_versions` JOIN 表示行；测试；共享库重跑分叉巡检
- [x] 5. 回归、变异与浏览器实测（R1~R3）
  - 对 HEAD 干净 worktree 求差；各项变异；四川 D3-1、安徽 B60-1 浏览器实测
- [x] 6. 文档与提交推送（R4）
  - 本 spec 三件套与验收记录、INDEX / CATALOG、memory；提交推送

## 验收记录

2026-12-31，证据在 `tmp_followup/`（一次性目录，gitignore）。

- **R1 整册组件**：`test_wp_account_host.py` 新例断言 B60-1 不转、不查主底稿、`host_workpaper_id` 返回自己；`test_wp_sub_merge_pg.py` 新例（临时把 D2 组件登记为整册）断言不归一。子底稿相关 4 个测试文件 40 passed，真 PG 归一 5 passed（自建临时库）。
- **R2 撤回复核**：`test_adjustment_review_revoke_task.py`（夹具复用 `test_adjustment_review_flow`，原文件已到 800 行门禁）断言撤回后任务为 `stale`、批准人与批准时间不变、原因带理由、可再次提交；与原文件、混合批次共 21 passed；验收临时库（`create_adjustment_accept_db.py` 建、跑完删）并发与全链路 8 passed。
- **R2.4 存量**：演练 20 条（重药安徽 19 条，分录组已是软删的草稿；【测试】安徽页面链路 1 条），`--apply` 执行，备份 `backend/backups/void_revoked_review_tasks_20261231_091810.jsonl`，复跑演练 0 条。
- **R3 在线编辑内容**：共享库分叉巡检 `check_sub_workpaper_divergence.py` 由 3 张降到 0 张；逐张探针：四川 D3-1 / D3-2 带文件版本 0、转 D3；安徽 B60-1 带文件版本 7、不转（R1）。
- **变异**：7 组全部打红（撤回作废 2、在线内容计数 1、整册判定 2、导出姓名 2）。
- **回归**：136 个测试文件对 HEAD `39166dba8` 干净 worktree 同条件（不存在的库）求差：基线 199 failed / 1986 passed，工作区 199 failed / 1989 passed，新增红 0（工作区一侧在 `_locate_host` 最后一次修改后重跑）。补姓名后调整分录 18 个测试文件再求差：新增红 0。
- **真实数据（只读，事务回滚）**：重药安徽 26 条复核任务导出「复核历史」页，状态为「已作废 / 已撤回提交」，提交人、决定人、指定复核人全部显示姓名或用户名，0 个 id。
- **浏览器**（`tmp_followup/t13_e2e.mjs`）：四川 D3-1 转 D3 并定位到「审定表D3-1」页签；安徽 B60-1 打开它自己，两张工时表页签都在，不再退回表格模式；只有编辑锁与 ACNR 解析请求、不写检查表；控制台错误 0、接口 4xx/5xx 0。第一版（转主底稿但不算分叉）在这一步发现 B60 退回表格模式、B60-1 内容看不到，因此改成现行设计。
- **R2.3 导出**：`test_adjustment_export_review_history.py` 4 例（姓名回退到 id、原 id 不变、「复核历史」页写中文状态与姓名、只有 Excel 导出取姓名）；`test_adjustment_ie_characterization.py` 52 passed。
- **未修（HEAD 即红，与本批无关）**：`test_adjustment_export_summary_roundtrip.py` 6 例。导出 2026-11-23 下沉到 `adjustment_export_service` 后，测试仍只替换路由模块里的 `AdjustmentService`，服务层用真实类查替身库（`.scalar()` 不存在）。把替身打到服务层后（探针 `tmp_followup/probe_roundtrip.py`），导出是四张表（汇总 / 明细 / 复核历史 / 处理与证据），测试仍按旧的两张表（AJE审计调整 / RJE重分类）断言；汇总页没有科目列，原样送导入校验报「缺少必填列: 二级科目名称」。即「汇总导出可原样导回」这条契约在下沉时已经不成立，是改导入认四表还是放弃这条契约，要用户定，本批没改。

## 复盘更正（2026-12-31，追加）

上面「浏览器」一条写「安徽 B60-1 打开它自己，两张工时表页签都在，不再退回表格模式」，验收只核对了默认落在底稿目录、页签标题在，没有点开页签。复盘实测：B60-1 自己的页面点「B61-1工时预算与控制表」等页签同样显示「数据尚未导入」，工时表内容只在 B60 页面整册的「B60-1 工时表」页签里（读写 B60-1 自己的底稿 id）。当时否决「转到 B60」的理由也不成立：退回表格模式是转过去时带了 `?sheet=B61-1…`，不是转主底稿本身。已由 `trim-review-retro-improvements` 改为「转 B60 并选中整册 B60-1 页签」，写入方、归一、批量导入导出仍按 B60-1 自己的 id（本 spec R1 的数据口径不变）。
