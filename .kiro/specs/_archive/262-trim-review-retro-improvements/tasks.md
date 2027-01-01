# 任务：C 类裁剪待决事项复盘改进

- [x] 1. 整册子底稿转整册页签（R1）
  - 后端 `HostInfo.tab`、`_host_id` / `_bundle_tab_host`、路由清 tab；前端 `hostRedirectTarget` 补 tab、提示文案、`pickB60Tab`、`GtB60Bundle` 初始页签与滚到页签栏；测试
- [x] 2. B60 页面入口（R2）
  - 复合键 skip 两条；删「在主页面打开 →」按钮与 `GtBIndex` 映射；测试
- [x] 3. 整册登记守卫（R3）
  - `test_per_sheet_bundle_registry.py`
- [x] 4. 删除 `remove_by_source_ref`（R4）
- [x] 5. 回归、变异与浏览器实测（R1~R4）
- [x] 6. 同步清册复核门（R6，design §6）
  - 在 `0db680524`（并发会话的清册复核已入库）之上重跑发现器、复核 `GtB60Bundle` 挂点差异、更新 `approved_source_digest`、重生成清册 / 产物 / 遗留基线
- [x] 7. 文档与提交推送（R5）
  - 本 spec 验收记录、更正 `trim-review-pending-decisions`、INDEX / CATALOG、memory；提交推送

## 验收记录

2026-12-31，证据在 `tmp_followup/`（一次性目录，gitignore）。

- **R1 整册页签**：后端 `test_wp_account_host.py` 新增 / 改写 4 例（B60-1 转 B60 带 `tab`、不比对分叉、写入方仍是 B60-1；没有主底稿不转；普通子底稿不带 `tab`；看不到主底稿时连 `tab` 一起清），子底稿相关 4 个文件 43 passed。前端 `workpaperAccountHost.spec.ts` 加整册用例、`b60InitialTab.spec.ts` 2 例。运行中后端实测：B60-1 的主底稿判定返回 `host_wp_code=B60`、`tab=B60-1`、`sheet=null`。
- **R2 B60 入口**：B60 的 render-config 只剩「底稿目录」（原先多两张借来的 B61-1 页签）；B60-1 带 `?sub=1` 打开时不变。守卫钉住 B60 借来的页签都已 skip（依据离线分类缓存）。
- **R3 守卫**：`test_per_sheet_bundle_registry.py` 4 例：登记表解析（> 150 个组件）、检测器分得清 B60 整册与 D2 组件、同组件组里按页签取 id 的与 `PER_SHEET_BUNDLES` 双向相等、B60 借来页签已 skip。
- **R4 删除**：`test_p5` 改为按源码 AST 判定类里没有该方法。第一版用 `hasattr`，在 406 个文件的大回归里被同进程更早的某个测试污染成 True 而红（同文件前 60 个文件一起跑复现不了，单跑与小组合都绿），污染源未查。
- **R6 复核门**：`approved_source_digest` `00cd3ea6…` → `d0fcde1b…`；完整 manifest 重建逐 entry 比：197→197、统计相同、能力事实 0 变化，只有 `xlsx/b60/gt-b60-bundle` 的两个挂点（行号下移；工时表挂点序号 41→40、mountId 随之变）。复核记录 `evidence/source-digest-review-2026-12-31-b60.json`，overlay 的 `source_review_ref` 改指它。四件生成物 `--check` 退出 0。
- **变异**：10 条全部打红（后端 6：整册不查主底稿、不设 tab、看不到主底稿不清 tab、守卫认不出按页签取 id、去掉复合键 skip、方法恢复；前端 3：跳转不带 tab、提示文案不区分、不可见页签也选；B6 按 AST 写法重做一次）。
- **回归**：406 个测试文件对 HEAD `5bccee16e` 同条件（不存在的库）：基线 623 failed / 10764 passed，工作区 625 failed / 10771 passed；新增红 2 条：`test_classification_coverage::test_property_1b`（hypothesis 随机反例「重要性」，基线重跑同样红）、`test_p5`（见 R4，已改写）。同步清册相关（`tests/workpaper_sync` 等）对 HEAD `bfc1ae7cf`：见下一条。
- **同步清册测试**：`tests/workpaper_sync` + 遗留基线 + 清册契约 + 主底稿判定，对 HEAD `bfc1ae7cf` 同条件按 junit 逐例比：基线 15768 passed / 2091 failed，工作区 15772 passed / 2089 failed，新增红 0；修好 2 条：`test_current_state_projection::test_source_review_is_bound_to_overlay`（overlay 原指向的 12-14 复核记录没有 `decision` 字段，现指本 spec 的复核记录）、`test_template_override_lossless` 页面设置往返 1 例（未归因，可能不稳定）。
- **前端**：推送 worktree 里同步 / 路由 / B60 相关 70 个测试文件全过；区域类型检查本批文件无新增错（`GtB60Bundle.vue` 模板里两个 TS7006 在 HEAD 同样存在）。
- **浏览器**（`tmp_followup/t16_retro.mjs`，9 步全过）：打开 B60-1 → URL 变为 B60 `?tab=B60-1`，整册选中「B60-1 工时表」、页签栏在首屏、工时表面板读 B60-1 自己的条目；B60 工具栏没有 B61-1 页签、没有「在主页面打开」；切到别的页签后不被拉回；`?sub=1` 打开 B60-1 本身；四川 D3-1 仍转 D3（带 `sheet` 不带 `tab`）；不写检查表；控制台错误与接口 4xx/5xx 为 0。
- **未做（登记）**：分类表页签名与模板对不上的 15 个编码（A15 / A17-5-5 / A24-1 / A5 / B22A / B23 / B30-1 / B60-1 / C21 / F1-12 / H8 / H8-6 / L2A / M1A / S34，`tmp_followup/probe_cls_name_mismatch.py`）；B60-1 带 `?sub=1` 打开时它自己的两张工时表页签仍落「数据尚未导入」。
