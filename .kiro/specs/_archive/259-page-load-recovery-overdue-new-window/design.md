# 设计

## D1 页面文件加载失败自动恢复（R1）

新文件 `src/utils/routeLoadRecovery.ts`：

- `isModuleLoadError(err)`：按报错文本认动态导入失败——Chromium / Edge「Failed to fetch dynamically imported module」、Firefox「error loading dynamically imported module」、Safari「Importing a module script failed」、Vite 构建版「Unable to preload CSS」、「Failed to load module script」。
- `moduleLoadFailureMessage(err)`：从报错里取出第一个地址的文件名（去掉查询串），拼中文提示；取不到文件名时不写文件名。
- `installRouteLoadRecovery(router, { notify, reload, storage, now })`：注册 `router.onError((error, to) => …)`。
  - 模块加载失败：以 `router.resolve(to.fullPath).href` 为目标；会话存储键 `gt:route-load-retry` 记 `{ href, at }`，同一目标 60 秒内已自动过、或存储读写抛错 ⇒ 不刷新、给 R1.2 提示；否则写键后 `reload(href)`（默认 `window.location.assign`）。
  - 其余错误：`notify('页面加载失败，请刷新重试')`。
  - 两类都 `console.error('[路由错误]', error)`。
- `main.ts` 原 `router.onError` 换成 `installRouteLoadRecovery(router, { notify: ElMessage.error })`。

取舍：
- 只处理路由级失败。页面内 `defineAsyncComponent` 的页签加载失败走组件自己的错误处理，不在本 spec。
- 不监听 `vite:preloadError`：不 `preventDefault` 时构建版预加载失败照样让动态导入抛错，最终进同一个 `router.onError`。
- 整页加载而非重新 `import()`：Chromium 会缓存失败的模块请求，同一会话里再导入同一地址仍失败；整页加载换一个新的模块表。
- 不做首页「切换无头页面」按钮：页面只有一套，切换无对象；HTTP 缓存也不能由页面脚本清掉。

## D2 新窗口编辑底稿（R2）

新文件 `src/utils/openWorkpaperWindow.ts`：

- `workpaperEditorHref(router, projectId, wpId, query?)` → `router.resolve({ name: 'WorkpaperEditor', params, query }).href`。
- `openWorkpaperWindow(router, projectId, wpId, query?)`：`window.open(href, '_blank')`，不带 noopener（理由同 `ChatNoteSaveDialog` / `queryResultLinks`：登录令牌在 sessionStorage）。返回 `null` 时 `ElMessage.warning('浏览器拦截了新窗口，请允许本站弹出窗口')`。窗口编号由 `clientInstance` 现有认领逻辑区分，编辑锁不用改。
- `isNewWindowClick(ev)`：`ctrlKey || metaKey`。

`WorkpaperWorkbenchView.vue`（行数门基线 1768，+5% 内）：
- `getWpRowActions` 加 `{ key: 'edit-new-window', label: '新窗口编辑', priority: 2 }`，下载 / 委派顺延。
- `handleWpRowAction('edit-new-window')` → `openWorkpaperWindow`。
- 工作台行 `@click="onWorkbenchRowClick(node.row, $event)"`、列表表格 `@row-click="(row, _c, ev) => onWorkbenchRowClick(row, ev)"`、子底稿行 `@click="onChildRowClick(node.row, child, $event)"`：`isNewWindowClick` 为真走新窗口（子底稿带 `?sheet=`），否则原逻辑。

## D3 逾期底稿口径与跳转（R3）

后端 `WpProgressService.get_overdue`：查询后用 `_trimmed_predicate(project_id)` 去掉已裁剪编码，返回形状不变（仍是列表）。

前端：
- `ProjectDashboard.vue`「逾期底稿」卡片加 `gt-pd-stat--link` 与 `goOverdue()` → `WorkpaperList`，query `{ view: 'list', filter: 'overdue', year? }`。
- `WorkpaperList.vue`：`filterOverdue` ref；`applyRouteQuery` 认 `filter=overdue`（同 `stale` 强制列表视图）；开启时调 `getOverdueWorkpapers(projectId)` 取 `wp_index_id` 集合存 `overdueIndexIds`；`watch(filterOverdue)` 同步地址（与 stale 同写法，二者互斥：`filter` 只有一个值）。经 ctx 下发。
- `useWorkpaperListContext.ts`：`filterOverdue?: Ref<boolean>`、`overdueIndexIds?: Ref<Set<string> | null>`。
- `WorkpaperWorkbenchView.vue` 列表过滤：`filterOverdue` 开且集合已取到时只留 `wp_index_id` 在集合内的行；未取到（加载中 / 失败）时不过滤，标签显示「逾期清单读取失败」；标签「仅看逾期」可关闭。

## 验证

- vitest：`routeLoadRecovery.spec.ts`（内存路由 + 拒绝的组件导入：首次 reload、60 秒内二次给文件名提示、非模块错误原提示、存储抛错不刷新）、`openWorkpaperWindow.spec.ts`、WorkbenchView 过滤与新窗口点击、WorkpaperList `filter=overdue` 地址同步。
- pytest：`get_overdue` 排除裁剪编码、读裁剪失败不排除。
- 区域类型检查本批文件无新错。
- 浏览器（医疗器械，无头 Edge）：①拦截一次 `WorkpaperList.vue` 请求 ⇒ 自动重载后到列表；一直拦截 ⇒ 提示含文件名 ②看板逾期数 = 列表「仅看逾期」行数，且不含已裁剪底稿 ③「新窗口编辑」与 Ctrl+点击各开一个窗口，两窗口各编一张底稿均可写，测完离开编辑页释放锁。
