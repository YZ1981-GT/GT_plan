# 05 前端架构研究简报（audit-platform/frontend）

> 研究人：fe-scout（前端研究员）· 研究日期：2026-11-28
> 方法：README.md + `.kiro/steering/architecture.md` 前端部分 + 前端源码逐文件实证。
> 凡引用源码处均为"实测"；architecture.md 的旧快照数字单独注明日期。
> 范围：前端分层架构、页面/模块清单、与后端交互链路。
> 只覆盖 `audit-platform/frontend/`（仓库唯一前端路径，仓库根无 `frontend/`）。

---

## 0. 实测规模基线（复核，2026-11-28 PowerShell 计数）

| 指标 | 实测值 | 说明 |
|------|--------|------|
| src 下 .vue 文件总数 | **2,539** | 递归计数，与任务基线一致 |
| src 下 TS+Vue 总行数 | **2,285,061 行** | 约 228 万行，与任务基线一致 |
| views/ 下 .vue | **144**（根目录 102 + 子目录 42） | 子目录：workpaper-editor 9、extension 9、qc 6、workpaper-list 5、eqcr 3、ledger 3、ai 2、components 2、adjustments/admin/independence 各 1 |
| components/ 下 .vue | **2,390**，按 **51 个业务子目录** 组织 | 含 acnr/adjustment/ai/attachment/collaboration/common/consolidation/deliverable/disclosure/eqcr/formula/grid/ledger/notes/report/qc/template-library/workpaper 等 |
| components/common/ | **49 个 .vue** | architecture.md"28 个"为 2026-05-18 快照，已过时 |
| composables/ | 顶层 .ts **293** 个，递归 **551** 个文件（含测试） | 核心能力 + 循环专属逻辑 |
| components/workpaper/composables/ | **91 个 DualMode/SyncMode 相关 .ts** | HTML↔OnlyOffice 双模式族 |
| services/ | 顶层 .ts **57** 个 + apiPaths/ 子目录 9 个域文件 + sse/ 子目录 7 个文件 | |
| stores/ | 非 spec 的 .ts **11** 个 | 核心 9 个 + chatRunState + guidancePanelStore |
| utils/ | **84** 个 .ts | http.ts 811 行 / sse.ts 590 行 / eventBus.ts 851 行 |
| router/ | index.ts 162 行装配 + **11 个域文件**，共 **121 条路由记录** | domains/{auth,dashboard,projects,workpapers,reports,notes,confirmations,qc,extension,system,standalone}.ts |
| 技术栈 | Vue 3.5 + TS + Vite 6 + Element Plus 2.9 + Pinia 2.3 + Vue Router 4.5 + TanStack Query 5 | 另有 Univer（preset-sheets-core / preset-docs-core）、TipTap 3、vue-office、ECharts/D3、axios 1.7、exceljs/xlsx-js-style |
| 端口 | 开发 **3030**（strictPort 禁静默漂移） | 代理 `/api`、`/wopi` 到后端 **127.0.0.1:9980**（vite.config.ts L171-192） |
| 构建分块 | vendor-core / heavy-univer / heavy-office / heavy-excel | manualChunks + onlyExplicitManualChunks 防循环 chunk 白屏（check-chunk-cycles.mjs 守卫） |

---

## 1. 分层架构与职责边界

### 1.1 目录树要点（实测）

```
audit-platform/frontend/
├── vite.config.ts            # manualChunks、GridCellAdapterResolver、候选快照身份守卫、/api·/wopi 代理
├── src/
│   ├── main.ts               # 装配：Pinia / VueQueryPlugin / router / gridPlugin / 全局指令
│   │                         #   installCrossWpEventBridge / startSessionHandoff
│   │                         #   claimClientInstanceId / WebVitals / ServiceWorker
│   ├── router/               # index.ts 只装配；domains/*.ts 为唯一真源（routeDomainProjection.spec 守卫）
│   ├── layouts/              # DefaultLayout.vue（18KB，全宽路由 + 项目列表中栏）
│   │                         # ThreeColumnLayout.vue（63KB，四栏底稿工作台 + SSE catch-all）
│   ├── stores/               # 11 个 Pinia store：纯客户端/UI 状态
│   ├── services/             # apiProxy 统一入口 + apiPaths/ 域文件 + 57 个业务 API + sse/ 事件流总线
│   ├── composables/          # 293 个顶层 composable（useEditorMode/useEditorUniver/usePermission/useEditMode…）
│   ├── utils/                # 84 个工具：http/sse/eventBus/formatters/shortcuts/queryClient/getSingleFlight…
│   ├── components/           # 51 业务子目录 2390 个 .vue；common/ 49 通用组件；workpaper/ 为底稿域
│   ├── views/                # 144 个页面级 .vue（102 根 + 42 子目录组件）
│   ├── permissions/          # permission-matrix.ts：前后端共享权限矩阵
│   ├── directives/           # v-permission、vTabWheel（main.ts 全局注册）
│   ├── i18n/                 # 自研轻量 i18n：zh-CN/en-US JSON + t() 点分 key
│   ├── styles/               # gt-tokens.css（350 行 GT 紫令牌）+ 17 个全局样式（暗色/打印/表格/网格/a11y）
│   └── shell/ shared/ types/ constants/ config/ generated/ data/ api/ stories/ test/ __tests__/
```

### 1.2 职责边界（实测约定）

- **stores**：只管客户端 UI 状态（表单草稿/折叠/向导步骤/角色上下文）。
  queryClient.ts 注释明示："统一管理服务端状态（缓存/重试/乐观更新），
  Pinia 只管客户端 UI 状态（表单草稿/折叠状态等）"。
- **services**：唯一允许发起 HTTP 的层（apiProxy → utils/http）；
  apiPaths 集中所有 URL；view/component 不直接写 axios URL。
- **utils/http**：纯传输关切（token/刷新/去重/重试/错误分级），与业务无关；
  apiProxy 在其上做"已解包数据 + 受控 GET single-flight"。
- **composables**：可复用行为；循环专属 composable 在 `components/workpaper/composables/`
  （useXFormulaEngine / useXFormData / useXCrossSheet / useXAdjudication /
  useXImportExport / useXDualMode 族）。
- **GtWpRenderer**（components/workpaper/GtWpRenderer.vue）：
  所有专属底稿的统一运行时边界。
  setup 中基于响应式 `wpId/projectId/wpCode/year` 调用一次 `useWorkpaperScaffold`，
  provide 下发 8 项平台能力：displayPrefs / agingConfig / version（版本链+自动快照）/
  review（复核对话）/ ai（generateAiText）/ jumpToSection / reload /
  persistence（checklist 持久化适配器）。
  子组件一律 `inject<WorkpaperRuntimeContext>`，不再本地 provide；
  CI guard `check_coverage_ledger.py --strict` 按 `wp_code × capability` 阻断缺失。
- **WorkpaperEditor.vue 挂载关系（实测）**：
  `GtWpRenderer`（HTML 路径唯一承载）与 `UniverEditorCore`（Univer 路径，
  不挂 GtWpRenderer、单独读同一 render-config identity 目录）双轨并存；
  workpaper-editor/ 子目录 9 个组件（EditorBanners / EditorStatusBar /
  VersionHistoryDrawer / ReviewMarkDialog / AuditNavDialog / CycleDialogHost /
  CycleTriggerPanel / WorkpaperFrozenBanner / UniverEditorCore）为编辑器骨架。

---

## 2. 模块清单与页面路由（实测）

路由按 `router/domains/` 11 个域文件组织，共 **121 条路由记录**（含 redirect）：
DefaultLayout 子路由 115 条 + standalone 4 条。
index.ts L23-27 注释：域文件为唯一真源，spec 断言"每个域导出在 layoutChildren /
top-level routes 中各展开恰好一次，域内 path 全部进入声明集合，跨域 name 不重复"。

### 2.1 按业务域分组（路由条数实测，每域挑核心页面列示）

| 业务域（域文件） | 路由数 | 代表页面（路由 → src/views/ 组件） |
|------|--------|------|
| auth 登录注册 | 2 | `/login` → Login.vue；`/register` → Register.vue |
| dashboard 仪表盘 | 6 | `/` → Dashboard.vue；`/dashboard/partner` → PartnerDashboard.vue；`/dashboard/manager` → ManagerDashboard.vue（permission=view_dashboard_manager）；`/my/dashboard` → PersonalDashboard.vue；`/my-procedures` → MyProcedureTasks.vue |
| projects 项目与查账 | **45** | `/projects` → Projects.vue；`/projects/new` → ProjectWizard.vue；`/projects/:id/trial-balance` → TrialBalance.vue；`/projects/:id/adjustments` → Adjustments.vue；`/projects/:id/ledger` → LedgerPenetration.vue；`/projects/:id/mapping` → AccountMappingPage.vue；`/projects/:id/ledger-import` → LedgerImportPage.vue；`/projects/:id/consolidation` → ConsolidationIndex.vue；`/projects/:id/task-tree` → TaskTreeView.vue；`/projects/:id/entry` → redirect（partner/admin→仪表盘，其余→试算表） |
| workpapers 底稿 | 7 | `/projects/:id/workpapers` → WorkpaperList.vue（reuseOnQueryChange：切视图只改 ?view= 不重挂）；`/projects/:id/workpapers/:wpId/edit` → WorkpaperEditor.vue；`/workpapers/:wpId` → WorkpaperShortLink.vue（ACNR 短链） |
| reports 报表 | 8 | `/projects/:id/reports` → ReportView.vue；`/projects/:id/report-config` → ReportConfigEditor.vue；`/projects/:id/audit-report` → AuditReportEditor.vue（报告配置/生成，Word 正文经 DeliverableCenter 编辑）；`/projects/:id/deliverable-center` → DeliverableCenter.vue；`/projects/:id/report-trace` → ReportTracePanel.vue |
| notes 附注 | 3 | `/projects/:id/disclosure-notes` → DisclosureEditorRoute.vue（年度门禁：无审计年度不挂编辑页）→ DisclosureEditor.vue；`/projects/:id/annotations` → AnnotationsPanel.vue；`/knowledge` → KnowledgeBase.vue |
| confirmations 函证 | 2 | `/confirmation` → ConfirmationIndex.vue；`/projects/:id/confirmation` → ConfirmationHub.vue |
| qc/EQCR 质控 | 11 | `/projects/:id/qc-dashboard` → QCDashboard.vue；`/eqcr/workbench` → eqcr/EqcrWorkbench.vue（requiresAnnualDeclaration）；`/eqcr/metrics` → eqcr/EqcrMetrics.vue（roles+permission 双筛）；`/qc/inspections` → qc/QcInspectionWorkbench.vue；`/qc/rules` → qc/QcRuleList.vue；`/qc/cases` → qc/QcCaseLibrary.vue；`/qc/annual-reports` → qc/QcAnnualReports.vue |
| extension 扩展 | 12 | `/template-library` → TemplateLibraryMgmt.vue；`/extension/custom-templates` → extension/CustomTemplateList.vue；`/extension/custom-templates/ingest` → extension/CustomIngestionWizard.vue；`/extension/template-market` → extension/TemplateMarket.vue；`/extension/signatures` → extension/SignatureManagement.vue；`/extension/gt-coding` → extension/GTCodingSystem.vue；`/custom-query` → CustomQuery.vue |
| system 系统管理 | 21 | `/settings/permissions` → PermissionCenter.vue（旧用户管理路由 redirect 合并至此）；`/settings/staff` → StaffManagement.vue；`/recycle-bin` → RecycleBin.vue；`/settings/operation-logs` → OperationLogs.vue；`/display-settings` → DisplaySettingsView.vue（不挂 admin 门禁——每个登录用户可改自己的显示偏好）；`/consolidation` → ConsolidationHub.vue；`/archive` → ArchiveIndex.vue；`/partner/sign-decision/:projectId/:year` → PartnerSignDecision.vue（permission=sign:execute）；`/admin/performance` → PerformanceMonitor.vue；`/admin/event-dlq` → admin/EventDLQ.vue |
| standalone 独立窗口 | 4 | `/ai-chat` → ai/AIChatView.vue（AI 助手独立弹窗，顶层路由避免三栏挤压对话区）；`/ledger-workbench/:projectId` → LedgerStandalonePage.vue（独立查账窗口，window.open 固定窗口名防重复创建）；`/:pathMatch(.*)*` → NotFound.vue |

> 覆盖路由→组件映射共 30+ 个核心页面（上表），其余为同域变体（archive/jobs、
> qc/rules/:id/edit、custom-templates/:id/edit、projects/:id/settings 等）。

### 2.2 路由行为要点（实测）

- **未保存拦截不在 router 级**：由 `useEditMode` 的 `onBeforeRouteLeave`
  在组件级处理，beforeEach 不重复拦截（index.ts L57-58）。
- **项目上下文自动同步**：路由含 `:projectId` 时 `projectStore.syncFromRoute(to)`
  （非阻塞，不等 API）；换项目且没带年度时由 DefaultLayout 的
  ProjectContextGate 挡住页面（index.ts L148-154）。
- **开发中页面**：`meta.developing` → DevelopingPage.vue；
  实测当前挂此标记的 4 处：AuxSummary、ConsolSnapshots、ReportFormatManager、CheckIns。
- **登录态首页分工**：项目入口按角色分流
  （partner/admin 看仪表盘，其他角色直接进试算表）。

---

## 3. 与后端交互规范

### 3.1 apiProxy 统一入口（services/apiProxy.ts，90 行实测）

- `api.get/post/put/patch/delete/download` 是全部业务代码的访问口；
  `apiProxy` 为兼容别名，`utils/apiProxy.ts` 只是 re-export（两处 import 路径并存）。
- **响应解包约定**：utils/http 响应拦截器统一解包 ApiResponse 信封——
  `{code, data}` 形状自动取 `d.data`（http.ts L445-450）；blob/arraybuffer 不解包。
  因此 `api.get` 返回"已解包业务数据"，`http.get` 返回 AxiosResponse
  （双语义并存，业务层各自选用）。
- **错误信封归一**：`normaliseErrorEnvelope()`（http.ts L251-257）把后端业务
  HTTPException 的 `{"code":404,"message":"项目不存在"}`（走全局 error_handler，
  无 detail 键）补齐 `detail = message`；
  starlette 原生 404/405 与 422 校验错误的 `detail` 保持原值不被覆盖。
  此后 `handleApiError`、各视图 `e.response.data.detail`、sync 桥 `readWireError`
  的读取统一生效。
- **GET single-flight**：同 URL+参数+返回类型+静默标记+登录身份的 GET 在飞时
  共享同一请求（utils/getSingleFlight 是 http 层与 apiProxy 层共用规则源）；
  每个调用者有自己的订阅 Promise 和取消边界，取消一个不影响其他；
  后加入者拿浅拷贝响应 + 数据拷贝。
  写请求结束推进"新鲜度屏障"（`advanceGetShareBarrier`），旧 GET 结果不再交给新订阅者；
  登录身份切换（requestIdentityEpoch 代际）作废旧订阅。
- **POST/PUT/PATCH 防重复提交**：按 `method:url:params:body指纹`
  （双路 32-bit FNV 全文扫描）进 pendingMap，同体写请求在发出前 abort（保留先发）；
  去重键钉在 config 上（DEDUPE_KEY Symbol），`removePending` 只读不重算——
  防"插入 A 键删除 B 键"键泄漏（http.ts L100-118 有 2026-09-23 真栈根因长注释）；
  5 分钟兜底定时器防泄漏。GET 不进去重表、保留调用方 signal。
- **download**：blob 永远独立发送（`_dedupe:false`），每次点击都是真实下载。

### 3.2 apiPaths 集中管理（services/apiPaths/，实测）

- 原 apiPaths.ts 单文件 1558 行已**按域拆分为 9 个文件（共 2,269 行实测）**：
  system.ts 653 / report.ts 393 / workpaper.ts 372 / accounting.ts 263 /
  formula.ts 210 / index.ts 124（装配）/ collaboration.ts 119 /
  formulaSettings.ts 79 / project.ts 56。
- index.ts 统一 re-export 约 **100 个域命名空间**
  （projects/trialBalance/adjustments/materiality/misstatements/reports/
  reportConfig/consolidation/workpapers/wpReviews/formula/eqcr/governance…）
  并组装聚合对象 `API`，支持 `import { API } from '@/services/apiPaths'`
  或按命名空间直接 import。
- 业务 API 文件 57 个（实测）按域组织，大文件：commonApi.ts 93KB、
  consolidationApi.ts 78KB、auditPlatformApi.ts 40KB、workpaperApi.ts 30KB、
  deliverableApi.ts 20KB、aiApi.ts 20KB、eqcrService.ts 16KB、
  collaborationApi.ts 11KB，另有 qc*Api × 6、ledgerImport*Api × 3、
  staffApi / systemRoleApi 等。

### 3.3 错误处理分级（http.ts 响应拦截器，实测链）

1. **401 刷新链**：先查 sessionStorage 是否已有其他窗口刷新的新 token
   （BroadcastChannel 到达后 auth store 已同步）→ 有则直接换 token 重试
   （不再触发 refresh）；无 refreshToken 直接 logout + 跳 /login；
   有则进入刷新队列（`isRefreshing` + `refreshQueue`），首个请求执行
   `authStore.refreshAccessToken()`，成功后重放队列全部请求，
   失败 reject 全队 + logout。
   刷新后仍 401：静默登出（不弹"无效凭据"干扰底稿操作）。
   401 优先级高于 `_silent`（避免 silent health/ACNR 跳过刷新导致连环鉴权失败）。
2. **409 客户已入账调整**：解析确认组 → ElMessageBox"已移除，继续发布" →
   带 ack 保留原 body/token 重发一次（`_bookedAdjustmentRetried` 防循环）。
3. **5xx 自动重试**：`shouldRetry5xx`——仅幂等读（GET/HEAD/OPTIONS）
   或带 `Idempotency-Key` 头 / `_retrySafe:true` 的写；
   500/502/503 最多 2 次（1s、2s 退避）；
   多并发共用单个"服务器暂时异常，正在重试..."toast 防弹窗堆叠；
   重试耗尽用 feedback.notify 持续错误卡片。
4. **423 编辑锁**：解析 locked_by/locked_at/unlock_hint 展示
   "资源已被 X 锁定（时间）\n解锁方式"；
   合并锁（detail 含"合并锁定"）触发 `consol-lock:detected` 事件刷新锁定态。
5. **503 MIGRATION_PENDING**：数据库结构未升级，直接展示后端说明不重试；
   **ECONNABORTED 超时** 60s 防抖提示（大文件导入期间
   `__suppressTimeoutToast` 全局抑制）；
   **断网**（!navigator.onLine）专用提示。
6. **分级 toast**：5xx → error 卡片；403 → `_forbiddenHandler` 钩子
   （附注编辑门禁专用）否则 error；其余 warning；
   消息尾附 `（ID: x-request-id）` 追踪号
   （422 公式引用错误逐条列出"引用：原因"）。
7. **调用方控制位**（GtRequestConfig）：`_background`（不计 NProgress）/
   `_dedupe` / `_retrySafe` / `_silent`。

### 3.4 其他传输约定（实测）

- token 只存 **sessionStorage**（auth.ts 有一次性 localStorage→sessionStorage 迁移，
  防 XSS）；`X-Client-Instance` 窗口号 header：所有写请求 + 编辑锁端点 +
  onlyoffice-config 必带（后端判断持锁窗口）；窗口号未认领前不发写请求。
- `X-App-Version` 响应头推送 versionBridge（前端版本协商/升级提示）；
  `X-Request-ID` 记录 trace（getLastTraceId）；
  最近 100 请求 5xx 环形缓冲供 DegradedBanner 展示 `recent5xxRate`。
- 下载必须走 `downloadFile`（axios blob + Bearer，从 Content-Disposition
  解析 UTF-8 文件名）；README 明令禁用 `window.open` 下载认证资源
  （不带 token → 401）。
- NProgress 前台请求计数器：activeRequests 0↔1 控制 start/done，
  `_background` 请求不登记也不减少他人计数。
- dev 代理：`/api` 与 `/wopi` → 127.0.0.1:9980
  （显式 IPv4 避免 Windows localhost ::1 先解析 +2s）；
  代理层回改 FastAPI trailing-slash 307 的 Location 头保持前端 origin。

---

## 4. 实时通信：SSE 单连接总线

三层结构（实测，2026-07-23 收敛定型）：

1. **utils/sse.ts（590 行）— 平台唯一 SSE 解析器/transport**：
   W3C 规范级 `parseSSE` 纯函数——跨 chunk buffer 断句（CRLF/CR/LF 三种行尾）、
   多行 `data:` 合并、`id:`/`event:`/`retry:` 完整追踪、
   心跳注释帧不 dispatch 不推进 lastEventId、`server_draining` 识别、
   AbortSignal 传播、Last-Event-ID 断点续传；
   `createSSE` 为 **fetch-based** 连接（Authorization header 传 token，
   token 不入 URL——native EventSource 无法设 header，只能 `?token=` 有安全隐患）
   + 指数退避重连（maxRetries=5，与总线阈值对齐）；断线重连/退避单一真源。
2. **services/sse/projectEventStream.ts（485 行）— 项目事件流单例总线**：
   每 projectId 至多一条共享连接到 `/api/projects/{pid}/events/stream`；
   `subscribeProjectEvent(pid, eventName, handler, {onReconnect, onDegraded})`
   按事件名 fan-out + 引用计数生命周期（Ref_Count_Lifecycle）；
   `WILDCARD_EVENT='*'` 通配（精确订阅者 + 通配订阅者都收到）；
   handler 异常隔离（同步 try/catch + async Promise catch）；
   Redis Stream id **数值序**比较（`99-0` 与 `100-0` 不能字符串比较）；
   replay/live 竞态缓冲（replay 在途时暂存 live 事件，
   有界 2048 id 去重窗防双投）；
   **跨标签页共享**（projectEventStreamShare，BroadcastChannel，
   领导标签页离开时接管 takeover，重连后按断线重连通知）；
   共享连接超重试上限 → 降级 TTL-only 并触发 onDegraded，消费者退回兜底。
   守卫测试 `sseConsolidationGuard.spec.ts`：
   除总线与 utils/sse 外禁直连 `/events/stream`。
3. **ThreeColumnLayout.vue（L981-1007 实测）— 全局 catch-all**：
   订阅 `'*'`，按 `data.event_type` 分流转发到 mitt eventBus：
   同步失败 → `sse:sync-failed`，其余 → `sse:sync-event`；
   onReconnect/onDegraded → `sse:connected` / `sse:disconnected`
   （SyncStatusIndicator 组件消费显示连接状态）。

事件分发最终落到 **utils/eventBus.ts（mitt，851 行）**：
类型安全 Events 映射表（新事件必须先加键，否则 TS 报错——
architecture.md 关键前端事实），SSE 事件、`substantive:adjudicated`
（审定表回写 TB）、`consol-lock:detected`、`four-col:switch`、
`open-formula-manager` 等跨组件事件均走此总线；
`crossWpEventBridge`（main.ts 安装，组件挂载前）统一
window CustomEvent ⇄ mitt 双向桥，归一 `substantive:adjudicated` /
`disclosure:note-text-updated` payload。
SSE 每次分发还会 `advanceGetShareBarrier()` 使在飞 GET 共享失效，
保证事件触发的重取不命中旧缓存。

```mermaid
flowchart LR
    subgraph Transport["utils/sse.ts — 唯一解析器"]
        P["parseSSE 纯函数（跨 chunk/多行 data/心跳）<br/>createSSE：fetch 连接 + Authorization header<br/>指数退避重连 ×5"]
    end
    subgraph Bus["services/sse/projectEventStream.ts — 项目单连接总线"]
        S["每 pid 一条共享连接<br/>/api/projects/{pid}/events/stream<br/>按事件名 fan-out + 引用计数<br/>通配 * · 跨标签页 Share · replay 去重"]
    end
    subgraph Layout["ThreeColumnLayout"]
        W["catch-all '*' 订阅"]
        M["mitt eventBus<br/>sse:sync-event / sse:sync-failed<br/>sse:connected / sse:disconnected"]
    end
    C1["ConsolidationIndex"] -->|"subscribe(pid, 事件名)"| S
    C2["useAcnr / LineagePanel"] -->|"subscribe(pid, 事件名)"| S
    W -->|"subscribeProjectEvent(pid, '*')"| S
    S --> P
    W -->|"data.event_type 分流"| M
    M --> C3["SyncStatusIndicator / 各业务组件"]
    S -.->|"数据变更"| G["advanceGetShareBarrier<br/>在飞 GET 共享失效"]
    G2["sseConsolidationGuard.spec.ts"] -.->|"禁直连 /events/stream"| P
```

---

## 5. 在线编辑三栈分工（实测组件与端点）

| 栈 | 场景 | 接入组件 | 关键端点/配置 |
|----|------|----------|--------------|
| **Univer**（preset-sheets-core + preset-docs-core，heavy-univer chunk） | 底稿表格在线编辑（xlsx 语义、Excel 式选中）、Word 底稿正文（docs preset） | `composables/useEditorUniver.ts`（引擎生命周期：xlsx-to-json → createUniver → mergeLocales zh-CN → 脏检测 DIRTY_COMMAND_PATTERNS → isDirty）→ `views/workpaper-editor/UniverEditorCore.vue`（sheet 上下文/定位/总线监听）→ `views/WorkpaperEditor.vue`；Word 路径：`views/WorkpaperWordEditor.vue`（UniverDocsCorePreset） | render-config（identity 目录）；快照写回 `parsed_data['univer_snapshot']` JSONB；SnapshotWriter 乐观锁：X-File-Opened-At vs updated_at → 409 WritebackConflict |
| **OnlyOffice**（DocsAPI.DocEditor，JS API） | 底稿 sheet 高保真编辑（~90 个循环 useXDualMode 的"在线编辑"侧）、出品物 Word 正文/附注章节编辑与回填 | 底稿 sheet：`components/workpaper/GtOnlyOfficeSheet.vue`（按 sheet 名挂载）；`sync/WorkpaperSyncEditorHost.vue` + `workpaperSyncEditorHostRuntime.ts`（DocsAPI 载入、DocEditor config 组装、真实回调语义——`ready` 只表示 DocsAPI 触发，不伪造服务端确认）；出品物：`components/deliverable/OnlyOfficeEditor.vue`（DeliverableCenter 挂载，supportsWriteback 门控回填面板，OO 不可用时内部降级 @vue-office/docx）；弹窗：OnlyOfficeWordDialog.vue、WpPopupDocxEditor.vue | 健康探活 `GET /api/workpapers/onlyoffice/health`（多处裸 fetch 无 Bearer / `_silent`）；sheet 配置 `GET /api/workpapers/{wpId}/sheets/{sheet}/onlyoffice-config?project_id=…`（project_id 必填，缺失 422）；`/wopi` 代理保留向后兼容；WorkpaperList 预热 api.js（preload 不初始化 DocsAPI） |
| **TipTap**（@tiptap/vue-3 useEditor） | 附注（disclosure notes）富文本编辑 | `views/DisclosureEditor.vue`（L1320 useEditor）+ `views/components/NoteEditorToolbar.vue` + NoteMappingDialog.vue；WorkpaperWordEditor.vue 同用 Editor/EditorContent | 附注 section 同步 `POST /api/projects/{pid}/disclosure-notes/sync-from-workpaper`（前端 buildXSyncPayload，section_id 驱动） |
| **vue-office**（docx/excel/pdf） | 只读预览（OO 降级路径） | `components/attachment/preview/AttachmentPreviewCore.vue`（legacy client 渲染：variant='client' 走 vue-office blob，'server' 走 preview-pdf iframe）；`components/deliverable/DeliverablePreview.vue`；DeliverableCenter 只读预览 | docx/pdf 经 requestOptions 传 auth header；懒加载 `import('@vue-office/docx')` 等 |

**双模式体系（HTML ↔ OnlyOffice）实测**：
`components/workpaper/composables/` 下 **91 个 DualMode/SyncMode 相关 .ts**——

- 统一入口 `useWpDualMode.ts`：结构化视图/在线编辑切换；
  健康检查 `res?.data?.healthy ?? res?.healthy` 双层兼容解包
  （修复信封键名 BUG：`api.get` 已解包 data、旧代码 `res?.healthy` 恒 undefined
  导致"在线编辑"被误摘）；
  不健康时从 modeOptions 摘掉"在线编辑"并强制回退；
  切换前 flush 结构化视图未保存编辑防丢数据。
- 参数化工厂 `factories/createDualMode.ts`：
  收敛 useD2/useF1/useG1 等同构实现
  （defaultMode/persistKey/healthEndpoint 配置，localStorage 持久化，
  恢复时健康才自动切回）。
- 每循环一份 `useD1DualMode … useN1DualMode`
  （D1-D7 / F1-F5 / G1-G14 / H2-H10 / I1-I6 / K8-K13 / M1-M10 / N1-N2 全覆盖）
  + 入口级 `useXEntryDualMode`
  （对齐 useWorkpaperEntryDualMode 接口便于宿主最小改动）；
  `useCycleHtmlOoDualMode.ts` 通用版（健康探活回答"OO 服务在不在"，
  与"这条 entry 两侧是否都支持"解耦）；
  `useOnlyOfficeHealthProbe.ts` 探针。
- 宿主 UI 模式（useWpDualMode.ts L15-17 实测注释）：
  `<el-segmented v-model="mode" :options="modeOptions" />`
  + `v-if` 切换结构化视图 / `<GtOnlyOfficeSheet :wp-id :sheet-name>`。

---

## 6. 状态管理全景（stores/，实测 11 个）

| Store | 职责（实测注释/代码） | 接入面 |
|-------|------|--------|
| **auth** | JWT 会话唯一真源：login/refreshAccessToken/logout/fetchUserProfile；token+refreshToken+user 存 sessionStorage（一次性 localStorage 迁移）；Web Locks `singleFlightRefresh` 保证同一时刻只有一个标签页刷新（refresh token rotation 防冲突）；BroadcastChannel 广播 token 更新/登出；logout 先同步清本地再通知后端（防 137 轮 401 重载死循环——源码注释有实测案例）；advanceRequestIdentityEpoch 作废旧身份订阅 | 全局（router 守卫、http 拦截器、crossWindowAuth） |
| **project** | 项目上下文唯一真源：projectId/year/standard/clientName；ProjectContext facade（currentProjectContext 统一暴露）；loadProjectContext / resetProjectScopedState（切项目清空旧状态）/ setCurrentYear（年度切换协议：缓存清理 + SSE 重建）；DefaultLayout watch 路由自动 syncFromRoute | 全局（DefaultLayout、所有项目子页） |
| **roleContext** | 登录后自动加载用户多角色/多项目身份（ProjectRole[]：project_id/role/permission_level），缓存 sessionStorage，切项目时刷新项目角色 | 布局导航、角色工作台 |
| **wizard** | 建项向导步骤状态：BasicInfo（client_name/audit_year/project_type/accounting_standard/company_subtype/business_category/scenario/custom_template_id 等） | ProjectWizard.vue |
| **dict** | 枚举字典：App.vue onMounted 调 load()，`GET /api/system/dicts` 一次，sessionStorage 缓存；label()/type()/options()；与 statusMaps.ts 硬编码映射互补（dictVersionCheck.ts 防前后端版本漂移） | 全局（GtStatusTag、表单选项） |
| **displayPrefs** | 显示偏好：金额单位（AMOUNT_UNITS）/字号（FONT_SIZES）/小数位/零值/负数红/固定列；服务端持久化（patchDisplayPreferences，DisplayPreferencesRevisionConflict 修订冲突处理）+ TTL 缓存 + 固定列键上限 | 5 核心模块 + GtAmountCell/GtMeasureCell/formatDisplayAmount |
| **drilldown** | 四表穿透导航栈（BalanceRow/LedgerRow/VoucherRow…），余额表↔序时账↔明细账↔凭证逐层下钻 + 金额反查 | Drilldown.vue、LedgerPenetration 穿透链 |
| **addressRegistry** | ACNR 地址坐标全局注册表：`GET /api/address-registry` 系列；refresh(projectId, year)/search()/resolve(uri)/validate(formula)/jump(uri)（返回跳转路由） | CellSelector、FormulaRefPicker、公式编辑器 |
| **collaboration** | 通知列表 + unreadCount；procedure task SSE 事件摄取（isProcedureTaskSseEvent → ingestProcedureTaskEvent）；认证真源显式声明归 auth（旧 user/login/fetchMe 已删，防 token 双写回 localStorage——authTokenSingleSource.spec 守卫） | CollaborationIndex、通知组件 |
| **chatRunState** | AI Chat Run 生命周期（idle→creating→running→terminal），typed 事件 dispatch、Last-Event-ID 续传、重连逻辑、中文错误消息（dsh-agent-panel-integration） | AIChatView / DshPanel |
| **guidancePanelStore** | 底稿编制指导面板：setWpContext 是上下文变化的唯一自动请求入口；短时首屏预览缓存 + revalidate 双道校验；host 三态 html/univer/onlyoffice | 底稿编辑器 |

TanStack Query（utils/queryClient.ts 实测配置）：
refetchOnWindowFocus=false（审计场景数据变化不频繁）、staleTime 5min、
query retry 1（指数退避 `min(1000*2^n, 10s)`）、mutation retry=false。

---

## 7. 权限控制三层（实测）

1. **路由守卫**（router/index.ts L59-155，6 步）：
   ① `meta.developing` → DevelopingPage；
   ② 已登录访问 /login 重定向首页；
   ③ `meta.requireAuth` 未认证 → `awaitSessionHandoff()`
   （新标签页向已登录标签页要会话，最多约 2 秒，
   避免首个导航被误送登录页）→ 仍无会话则 `/login?redirect=...`；
   ④ `meta.permission`：admin 放行 +
   `ROLE_PERMISSIONS[role].includes(permission)`
   （beforeEach 中不用 usePermission()——避免创建游离 computed，改用常量表）；
   ④b `meta.roles` 数组粗筛（R-1 安全加固）；
   ⑤ EQCR 路由 `requiresAnnualDeclaration`：角色粗筛（仅 EqcrMetrics 限 roles）
   + `GET /api/eqcr/independence/annual/check` 年度独立性声明阻断
   （has_declaration=false → 弹回 EqcrWorkbench，工作台弹声明对话框；
   端点异常也放行到工作台二次检查）；
   ⑥ `:projectId` 路由自动 `projectStore.syncFromRoute(to)`。
2. **按钮级 usePermission**（composables/usePermission.ts，192 行）：
   `ROLE_PERMISSIONS` 硬编码兜底表——
   AUDITOR_PERMISSIONS 10 项基础集（project:view / adjustment:* /
   workpaper:view+edit+submit_review / report:view / independence:edit），
   MANAGER_OWN 22 项（project:edit/create、adjustment:review/delete、
   workpaper:review_approve/reject/escalate、view_dashboard_manager、
   approve_workhours 等），
   PARTNER_OWN 6 项（project:delete、sign:execute、archive:execute、qc:initiate 等），
   QC_OWN 4 项，EQCR_OWN 5 项（view_eqcr/record_opinion/shadow_compute/approve_eqcr）；
   角色继承 admin>partner>manager>auditor，
   partner/manager 必须是下级 superset；
   `site_lead` 对齐 manager（与后端 ROLE_ALIAS_MAP 一致）；
   优先用 `authStore.user.permissions`（`/api/users/me` 下发）
   防前后端权限表不同步；
   配套 `v-permission` 指令全局注册；
   usePermission 已标 @deprecated → 新代码用 `usePermissionMatrix()`。
3. **共享权限矩阵**（permissions/permission-matrix.ts，205 行）：
   6 角色（assistant/manager/partner/qc_partner/eqcr/readonly）
   × 6 资源（workpaper/adjustment/report/note/template/project_settings）
   × 8 动作（edit/review/approve/delete/export/import/refresh/view）
   的 `Set<Action>` 表；
   单一入口 `can(role, action, resource, context)`；
   特殊规则：view 恒允许（信息透明）、锁定底稿仅 partner 可 edit、
   reviewStatus=approved 后任何角色不可 edit；
   `isReadonly()` / `getAllowedActions()` / `whyCannotDo()`（返回中文拒绝原因）；
   前端只做体验优化（按钮显隐/只读态），
   **后端 deps 层为安全边界**（前后端共享同一份定义，
   PBT 枚举 ALL_ROLES×ALL_ACTIONS）。

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户/浏览器
    participant L as Login.vue
    participant A as auth store（sessionStorage）
    participant R as Router 守卫
    participant H as utils/http（axios）
    participant B as 后端 :9980
    participant SSE as projectEventStream 总线

    U->>L: 输入账号密码
    L->>A: login()
    A->>B: POST /api/auth/login（无拦截器专用实例）
    B-->>A: {access_token, refresh_token, user}
    A->>A: advanceRequestIdentityEpoch + 写 sessionStorage
    U->>R: 导航 /projects/:id/trial-balance
    R->>R: developing→auth→permission→roles→EQCR 年度声明检查
    R->>A: syncFromRoute(:projectId, year)
    R->>H: 页面发起 api.get(...)
    H->>B: 请求 + Bearer + X-Client-Instance
    B-->>H: 401（token 过期）
    H->>H: 先查 sessionStorage 新 token（其他窗口已刷新？）
    alt 无新 token
        H->>A: refreshAccessToken()（Web Locks 单飞 + 刷新队列）
        A->>B: POST /api/auth/refresh
        B-->>A: 新 token 对
        A-->>U: BroadcastChannel 广播 token（其他窗口同步）
        H->>B: 重放原请求（refreshQueue 排队者同享新 token）
    end
    B-->>H: 200 ApiResponse {code, data}
    H->>H: 解包 data / 信封归一 detail / X-App-Version→versionBridge
    H-->>U: 业务数据（GET single-flight 共享在飞）
    U->>SSE: ThreeColumnLayout 挂载
    SSE->>B: fetch GET /api/projects/{pid}/events/stream（Authorization header）
    B-->>SSE: event 流（Last-Event-ID 续传，断线退避重连）
    SSE->>U: fan-out 事件名订阅 + '*' catch-all→mitt sse:*
    Note over H,B: 5xx 自动重试≤2次（幂等读/幂等键写）· 423 锁详情 · 409 已入账确认重发
```

---

## 8. 其他实测要点

- **i18n**：自研轻量实现（i18n/index.ts，95 行，无 vue-i18n 依赖），
  zh-CN/en-US 两份 JSON；`t()` 点分 key 解析，
  缺失回退 zh-CN、仍缺失返回 key 本身；
  语言偏好存 localStorage `gt-language`；响应式 locale。
- **主题令牌**：styles/gt-tokens.css 350 行——
  GT 核心紫 `--gt-color-primary:#4b2d77`、亮紫 `#A06DFF`、
  水鸭蓝 `#0094B3` / 珊瑚橙 `#FF5149` / 麦田黄 `#FFC23D` / 成功绿语义色及 light 底色；
  渐变预设 7 条；
  **审计循环色板 `--gt-cycle-A…S`**
  （与 constants/cyclePalette.ts 同源，禁止组件内另定义）；
  灰度 9 阶（R10 追加扩充不重命名）；焦点环 `--gt-focus-ring`；
  暗色模式走 `html.dark` + element-plus 暗色 css-vars + gt-dark-overrides.css（16KB）；
  另有 gt-page-components / gt-polish / gt-table / gt-grid / gt-print 等分层样式。
- **Vite 工程化**：unplugin-auto-import（vue/vue-router/pinia）
  + unplugin-vue-components（GridCellAdapterResolver 先于 ElementPlusResolver——
  表体单元格的 ElInput/ElInputNumber/ElSelect/ElDatePicker/ElCheckbox/ElSwitch/
  ElRadioGroup 解析到 `components/grid/adapters` 懒挂载编辑器，
  spec excel-style-table-editing）；
  `cacheDir:'.vite'`（worktree junction 共用 node_modules
  防 504 Outdated Optimize Dep）；
  候选快照模式（GT_RUNTIME_MODE=stable）带 git tree OID 身份校验、
  端口守卫、禁代理共享后端。
- **多窗口体系**：crossWindowAuth（BroadcastChannel + Web Locks +
  startSessionHandoff 会话交接——main.ts 在 app.use(router) 之前发起）、
  clientInstance 窗口编号认领（claimClientInstanceId，复制标签页换新号）、
  编辑锁隔离，覆盖 token 同步/登出/锁三件事；
  main.ts L45-47 认领不阻塞挂载。
- **全宽路由登记铁律**：DefaultLayout `FULLWIDTH_PATHS` **15 条路径实测**
  （`/`、`/projects/new`、`/projects/full`、`/recycle-bin`、`/forum`、
  `/private-storage`、`/knowledge`、`/consolidation`、`/attachments`、
  `/confirmation`、`/archive`、`/work-hours`、`/template-library`、
  `/custom-query`、`/my-procedures`）
  + `FULLWIDTH_PREFIXES` **7 个前缀**（`/extension/`、`/settings`、
  `/display-settings`、`/dashboard/`、`/eqcr/`、`/workpapers/`、`/partner/`）；
  新建一级路由不登记会被三栏"浏览模式"判定吞掉
  （`isBrowseMode` 判定：非全宽且 `/projects` 或非 `projects/:id/...` 子路径时，
  右侧被项目列表/详情占据——DefaultLayout L316-348 实测含 4 条踩坑注释）。
- **通用组件（common/ 49 个实测清单节选）**：
  GtEditableTable（高阶可编辑表格：选中/拖拽/右键/批注/增删行/全屏/
  懒加载/小计/键盘导航/分组折叠/打印）、
  GtToolbar、GtPageHeader、GtInfoBar、GtAmountCell、GtMeasureCell、GtStatusTag、
  GtFormTable、GtTableExtended、GtVirtualTable、GtPageShell、GtEmpty、
  GtLoadingOverlay、GtRowActions、GtSimpleToolbar、GtTableDisplaySettings、
  GtPrintPreview、GtConsolWizard、GtEvidenceDrawer、
  GtOcrConfirmationPanel/GtOcrTimeline/GtOcrWritebackDialog + OcrStatusBadge、
  CellContextMenu、SelectionBar、TableSearchBar、CommentTooltip/CommentThread、
  VirtualScrollTable、ValidationList、OperationFeedback、
  SyncStatusIndicator（SSE 状态）、ExcelImportPreviewDialog、
  KnowledgePickerDialog、SharedTemplatePicker、GlobalSearchDialog、
  ShortcutHelpDialog、ProjectContextBar、LinkageStatusBar/LinkageTraceDrawer、
  TraceSourcePopover、WorkflowProgress、SignoffChecklist、
  AsyncJobProgress/PlatformJobProgress、AttachmentPreviewDrawer、
  ArchivedBanner/ConsolLockedBanner、DrilldownBreadcrumb、AuditYearMissingResult。
- **快捷键**：utils/shortcuts.ts（5.4KB）管理 13 个全局快捷键，全模块接入；
  ShortcutHelpDialog 展示。
- **底稿域组件规模**：components/workpaper/composables 下除 DualMode 族外
  还有 useXFormulaEngine/useXFormData/useXCrossSheet/useXAdjudication/
  useXImportExport/useXSyncMode 等循环专属族；
  D~N 循环专属组件按标准目录模式
  （core/policy/analysis/inspection/related/ipo/other）接入"注册四件套"
  （VALID_COMPONENT_TYPES / htmlRendererRegistry / RENDERER_DISPATCH /
  account_package_registry.json）。
- **分层差异说明**：architecture.md"9 个 store / 28 个 common 组件 /
  apiPaths.ts 1558 行 / 51 个 composable / utils 23 个"为 2026-05-18 快照；
  本轮实测已演进为 11 store、49 common 组件、
  apiPaths 拆 9 文件共 2,269 行、composables 顶层 293 个、utils 84 个。
  演进方向明确：域拆分 + 单一真源 + spec/守卫测试锁定
  （routeDomainProjection、sseConsolidationGuard、authTokenSingleSource、
  check_coverage_ledger 等）。

---

*证据文件：src/router/index.ts、src/router/domains/*.ts、
src/layouts/{DefaultLayout,ThreeColumnLayout}.vue、
src/utils/{http,sse,eventBus,queryClient}.ts、
src/services/{apiProxy.ts, apiPaths/*.ts, sse/projectEventStream.ts}、
src/stores/auth.ts、src/permissions/permission-matrix.ts、
src/composables/usePermission.ts、
src/components/workpaper/composables/{useWpDualMode.ts, factories/createDualMode.ts}、
src/components/deliverable/OnlyOfficeEditor.vue、
src/main.ts、vite.config.ts、src/styles/gt-tokens.css、src/i18n/index.ts。*
