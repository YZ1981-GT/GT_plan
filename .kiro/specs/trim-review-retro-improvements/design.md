# 设计：C 类裁剪待决事项复盘改进

## 1 R1 整册子底稿转整册页签

后端 `services/wp_account_host.py`：
- `HostInfo` 加 `tab: str | None`（转到主底稿后整册要选中的页签编码）。
- 主底稿查询抽成 `_host_id(db, project_id, account)`，`_locate_host` 与新函数共用。
- `_bundle_tab_host(db, project_id, code)`：编码属整册（`is_per_sheet_bundle`）且满足同组件判据时返回 `(主底稿 id, 科目编码)`。
- `resolve_account_host`：`_locate_host` 判为非子底稿时再查整册；命中则 `host_wp_id / host_wp_code / tab=编码`，`sheet=None`，不比对分叉、不 blocked。
- `_locate_host` 与 `host_workpaper_id` 不动 ⇒ 写入方、归一、批量导入导出仍拿子底稿 id。

路由 `routers/wp_account_host.py`：看不到主底稿时同时清掉 `tab`。

前端：
- `router/workpaperAccountHost.ts`：`AccountHostInfo.tab`；`hostRedirectTarget` 在原 query 没带 `tab` 时补 `query.tab`；提示文案按整册页签区分（数据仍在子底稿名下）。
- `b60/b60InitialTab.ts`：`pickB60Tab(requested, visibleIds)`，请求的页签可见才返回。
- `GtB60Bundle.vue`：读 `route.query.tab`，在页签可见后选中一次（同一请求值只选一次，用户之后切页签不被拉回）。

不复用 `?sheet=`：编辑器把 `sheet` 当 render-config 页签名交给 `GtWpRenderer.selectSheet`，`B60-1` 解析不到会落回默认页签，两种语义会混在一起。

## 2 R2 B60 页面入口

- `app/data/wp_code_overrides.json` 加复合键 `B60-B61-1工时预算与控制表`、`B60-B61-1工时预算与控制板（按阶段）` = `skip`（页签名按分类表逐字）。现有同类：`A14-2-…`、`G11A-…`、`L0-…`。只影响 B60 的 render-config，B60-1 带 `?sub=1` 打开时不变。
- `GtB60Bundle.vue` 删「在主页面打开 →」按钮与 `navigate-sheet` 事件；`GtBIndex.vue` 删 `handleB60Navigate`、`worktimeSheetName` 与 `@navigate-sheet` 监听。B60-1 页签内本身有 HTML / 在线编辑模式开关。

不改分类表页签名的原因：分类表、`classification_cache.json` 与 ACNR 静态目录（含快照与发布门禁）都按「B61-1…」登记，且同类不一致有 15 个编码，需单独评估。

## 3 R3 守卫

`tests/test_per_sheet_bundle_registry.py`（纯文件读取，不连库）：
1. 由 `wp_code_overrides.json` 与 `same_account_component` 求出「同组件组」（组件 → 子编码）。
2. 由 `registry/entries/*.ts` 解析 `componentType → 组件文件`。
3. 组件文件及其直接引用的相对路径 `.ts` / `.vue` 中出现 `wpIdMap` / `subWpIdMap` ⇒ 按页签取底稿 id。
4. 断言：按页签取 id 的同组件组 ⊆ `PER_SHEET_BUNDLES`；`PER_SHEET_BUNDLES` 每项都是按页签取 id 的同组件组。

## 4 R4 删除

删 `AdjustmentSyncService.remove_by_source_ref`：生产 0 调用方；唯一引用是 `test_adjustment_sync.py` 的 P5 用例（已归档 spec `workpaper-adjustment-centralization` 的 Property 5「底稿删除分录组时软删集中条目」，设计了但从未接上调用方）。P5 改为断言方法已不存在。底稿删除分录组的集中条目处理如需实现，另立 spec，并须先判复核状态（已批准走撤回复核）。

## 5 验证

单元：后端主底稿判定、整册守卫；前端跳转与初始页签。变异：整册判定、`tab` 补参、初始页签、守卫。回归：对 HEAD 干净 worktree 求差。浏览器：打开 B60-1 → B60 并选中「B60-1 工时表」、工时表面板渲染；B60 工具栏只剩底稿目录；不写检查表；控制台与接口错误为 0。

## 6 同步清册复核门

`GtB60Bundle.vue` 有两个同步挂点（`GtOnlyOfficeSheet` 主册在线编辑、`WorkpaperSyncEditorHost` B60-1 工时表）。发现器（`discover-workpaper-sync-mounts.mjs`）把挂点的行号与模板节点序号算进 `sourceDigest`，本批在脚本区加代码、删掉一个按钮 ⇒ 两个挂点行号下移、工时表挂点序号 41→40（mount id 随之变），属性（页签名、底稿 id 表达式、entry-id）都不变。`approved_source_digest` 复核门与遗留基线守卫因此要按「复核挂点差异 → 更新摘要 → 重生成清册与产物」处理（先例：`3bedd1d34` 行号位移复核）。

并发会话的 `workpaper-sync-manifest-guard-closure` 正在把复核摘要更新到 HEAD 的挂点并重生成同一批清册文件，尚未入库。为不与之冲突：本批 `.vue` 改动只放推送 worktree（主工作区保持 HEAD 版，改后版本存 `tmp_followup/retro_hold/`）；待它入库后在其之上重跑发现器、复核本批挂点差异、更新摘要并重生成，随本批一起提交。
