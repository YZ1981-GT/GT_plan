# 任务：页面加载失败自动恢复、逾期底稿口径与跳转、新窗口编辑底稿

- [x] 1. 页面文件加载失败自动恢复（2026-12-30：vitest 4 通过；无头 Edge 拦截一次 `WorkpaperList.vue` ⇒ 自动整页加载后列表 20 行，一直拦截 ⇒ 提示含文件名；非模块错误提示带原始报错。追加：开发环境经 HMR 通道把浏览器端路由错误写到前端服务窗口（`vite.config.ts` 插件 `gt-client-route-error-log`），无头 Edge 实测窗口里能看到「未正常返回：0 …/WorkpaperList.vue」。看板 66 个可点元素逐个点击，41 个跳转全部正常、0 条路由错误；重启前后端后带窗口 Edge 复测同样 0 问题）
  - `utils/routeLoadRecovery.ts` + `main.ts` 接入
  - vitest：首次自动整页加载、60 秒内二次提示含文件名、非模块错误原提示、会话存储不可写不刷新
  - _需求：R1.1~R1.4_

- [x] 2. 新窗口编辑底稿（2026-12-30：`utils/openWorkpaperWindow.ts` + 伴生 `views/workpaper-list/useWorkbenchRowOpen.ts`；行操作「新窗口编辑」、Ctrl/⌘ 点击行与子底稿行；vitest 3 通过，变异「加 noopener」被抓到；Shell 1000→993、Workbench 1740→1711 行，均低于行数预算）
  - `utils/openWorkpaperWindow.ts`；`WorkpaperWorkbenchView` 行操作「新窗口编辑」、Ctrl/⌘ 点击行与子底稿行
  - vitest：行操作与 Ctrl 点击调 `window.open`（不带 noopener）、普通点击仍 emit navigate、被拦截提示
  - _需求：R2.1~R2.3_

- [x] 3. 逾期清单排除已裁剪底稿（后端）（2026-12-30：pytest 2 通过，变异「去掉过滤」被抓到）
  - `WpProgressService.get_overdue` 用 `_trimmed_predicate` 过滤
  - pytest：裁剪编码不出现、读裁剪失败按未裁剪
  - _需求：R3.1_

- [x] 4. 逾期卡片跳转与列表「仅看逾期」（2026-12-30：`views/workpaper-list/useOverdueWorkpaperFilter.ts`，地址同步抽成 `syncFilterQuery` 与「仅看待重算」共用；vitest 3 通过，变异「开启不取数」被抓到）
  - `ProjectDashboard` 卡片跳 `?view=list&filter=overdue`；`WorkpaperList` / ctx / `WorkpaperWorkbenchView` 过滤与标签
  - vitest：`filter=overdue` 强制列表并取逾期集合、关闭标签去掉地址参数、集合未取到不过滤
  - _需求：R3.2、R3.3_

- [x] 4b. 子底稿与跳转取对底稿 id（验证时发现，见 R4）（2026-12-30：18 个文件改取 `wp_id`；`resolveWpCodeState` 底稿未生成时不可点；签字日期改用 `/api/audit-report/{项目}/{年度}`；修正两份把错误形状写死的测试夹具（A17 引用可用性 PBT 的目标编码原先几乎从不落在索引里、A16 空态用例的条目没有 wp_id），新增「编辑器拿 wp_id」用例；变异「A16 改回取 id」「A17 改回取 id」均被抓到；`vitest related` 129 个测试文件全过）
  - _需求：R4.1、R4.2_

- [x] 4c. C2~C15 控制测试保存恒 422（验证时发现）（2026-12-30：偏差决策树步骤五前端按推导落 `'true'`/`'false'`（CC-65，2026-10 起），后端 C2~C15 白名单一直没收这两个值 ⇒ 打开「评价控制偏差」页签触发的整批保存被拒；8 个真实项目 C2~C15 控制测试数据仅 1 行。白名单补两值；`test_checklist_conclusion_options_whitelisted` 登记该写入点（变异「去掉两值」被抓到）、契约测试期望集同步；后端 33 例通过。浏览器复测 C10 打开不再出现 422）
  - _需求：—（验证中发现的既有缺陷）_

- [x] 5. 验证（2026-12-30）
  - 区域类型检查本批 31 个文件 0 错误；`vitest related` 129 个测试文件全过；工作底稿列表相关 95 文件 1063 例通过（另有 1 条 ProjectSettingsCenter 的 NProgress 定时器在环境销毁后触发，单独跑不复现，与本批无关）
  - 浏览器（医疗器械，无头 Edge）：拦截一次 `WorkpaperList.vue` 自动恢复、一直拦截提示含文件名；看板逾期 264 = 列表「仅看逾期」共 264 张、已裁剪 0 行，关闭标签地址去掉 `filter`；「新窗口编辑」打开 E0、Ctrl+点击打开 E0-1，两窗口均已登录、均可写（无只读提示），主窗口不跳转
  - 282 张底稿逐张站内跳转打开、685 个页签逐个点击（脚本 `tmp_login_fail/tmp_wp_crawl.mjs`，结果 `wp_crawl.jsonl`）：路由错误 0、渲染出错 0、页面文件加载失败 0、错误提示 0；修 R4 前 A16 七个页签与 B13-2 的子底稿请求全部 404，修后为 0
  - _需求：全部_

- [x] 6. 收尾（2026-12-30：INDEX 行改 8/8、CATALOG 重生成；memory 记下 wp_id 教训、巡检自动保存副作用与未修 4xx）
  - INDEX / CATALOG；memory
  - _需求：—_

## 已发现、未在本 spec 修的

- 逐张打开时页面自己发出的写请求：31 张底稿打开 / 点页签就保存 checklist-responses 并建版本快照（K3 一张 55 次 PUT；D1/D3/D4/G3/G11/G14/H1/H10/K1/K3/K8~K13/N4 等），属各页签挂载即回填的既有行为，巡检因此在医疗器械项目上产生了这些保存与快照；是否改为「有改动才保存」另议。
- 页面内 4xx（非跳转，已逐条记在 `wp_crawl.jsonl`）：B50 读重要性用了 `/api/materiality?project_id=`（端点是 `/api/projects/{pid}/materiality`）；G9 `g6CrossHelpers` 读重要性不带年度 422；C1 找 B22A 用 `/api/projects/{pid}/workpapers?wp_code=` 404；B15 / F1 / B60C 读编制指引 422；B60C 读模板 `xlsx-to-json` 400；B60C / M1A 归类查询 404；G0 按编码找 G1~G10（本项目未生成）404 属正常。

- A17 打开时请求 `/api/projects/{pid}/kam-references`，后端没有这个端点（全仓无实现），A17「关键审计事项引用过期」提示因此从不出现；要补需定口径，另议。
- 经理看板「逾期」（`manager_dashboard_service`）是另一套口径（working_paper 建立满期限且未复核通过），也没排除已裁剪底稿。
