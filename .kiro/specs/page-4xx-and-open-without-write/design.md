# 设计：底稿页面接口报错修复、打开底稿不写库

## 1 现状核实（实施前逐条确认）

| 问题 | 根因（文件） | 实测 |
|---|---|---|
| B50 保存 404 | `useB50FormData.doSave` 请求体 `project_id: wpId`，门禁按底稿反查出真实项目后判跨项目（`wp_bound_gate.resolve` 步骤 3），对外 404 | 每次 PUT 都 404，B50 什么都存不下；`useB30FormData:76` 同写法 |
| B50 预置行身份不稳 | 科目清单没存过时，预置行（收入确认 / 管理层凌驾控制）每次打开现铸 `B50-acct-<时间戳>` 行键，默认循环却按这个键保存、清单不存 | 拦截巡检看到 `B50-T3-cycle-B50-acct-1798610557915-…`；保存修好后每开一次就多两行对不上的循环 |
| B50 重要性 404 | `GtB50RiskAssessment.loadMateriality` 调 `/api/materiality`（不存在），未静默 | Tab3「风险×重要性」恒显示未设置，且弹提示 |
| G6/G8/G9/G10 重要性 422 | `g6CrossHelpers.fetchPerformanceMateriality` 不带 `year`（端点必填） | 执行重要性恒取 0，超重要性预警、按重要性筛选调整失效；`useCutoffMaterialityHint`（I2/I6）同 |
| C1 等找底稿 404 | 6 处调 `/api/projects/{项目}/workpapers?wp_code=`（端点不存在） | C1 的 B22A 拟测试控制参考区恒空；B22B/B22C 会弹提示；函证舞弊风险「跳 B50」恒失败 |
| A17 kam-references 404 | 端点从未实现；`kamReferences` 无消费方 | 「关键审计事项过期」提示走 `/api/a17/kam/stale-check`，与它无关 |
| 编制指引 422 | 后端按 render-config 页签清册精确比对；前端对清册外页签（F1-CONF 等页面自带页签、B15 这类 render-config 不给页签的底稿在 Univer 里的页签）也按页签名请求 | 同一底稿 `whole_workbook=true` 返回 200 |
| B60C/M1A 等归类 404 | 种子脚本 `seed_docx_document_classification.py` 后来追加的编码从没在库里跑过；候选回退只认 `-N` 后缀 | 真实项目 226 个缺归类行的编码里 20 个 404，全部在种子清单里；B60C 因此退到 Excel 编辑器，`xlsx-to-json` 对 docx 报 400，又引出 `Sheet1` 编制指引 422 |
| 经理看板逾期含已裁剪 | `manager_dashboard_service._aggregate_projects` 只按 working_paper 计数 | — |
| 打开即写库 | 见 §3 | 医疗器械 18 张底稿 426 行、18 个快照 |
| 自动快照串到下一张底稿 | `useWorkpaperVersionToolbar` 的 3 秒定时器卸载时不取消 | 拦截巡检里 B50 的快照请求在 C10 打开后才发出 |

## 2 R1 修复

1. **B50 / B30 保存**：请求体改带真实 `projectId`（组件已有 `props.projectId`）。全仓 grep `project_id: wpId` / `project_id: props.wpId` / `project_id: .*wpId` 同类写法一并改；`components/workpaper/composables/useCControlTestData.ts`（运行时无导入方）同改，不删。
2. **B50 预置行身份**：科目清单没存过时，行身份是打开时现铸的（`initializeFromData` 注释写明「随清单写回」，但只有增删科目才写清单）。改为：铸了新身份时把科目清单记入暂存，与预置行默认循环一起在第一次用户写时保存（见 §3.2 逐格键形态），之后身份跨会话稳定。
3. **重要性**：`fetchPerformanceMateriality(projectId, year?)`——调用方能拿到年度就传，拿不到用 `fetchProjectAuditYear(projectId)`；都没有返回 null，不发请求。`useCutoffMaterialityHint` 加年度参数，四个截止页签传 `props.year`。B50 改用 `P.materiality.get` + `params.year` + `_silent`；「前往设置」跳 `/projects/{项目}/materiality`。
4. **按编码找底稿**：6 处改调 `resolveWorkpaperByCode(projectId, code)`（默认静默、找不到返回 null）；两份把错误接口写进夹具的测试（`useB22BControlMatrix.spec`、`confirmationStubWiring.spec`）按新接口改。
5. **A17**：删 `loadKamReferences` / `kamReferences` / `KamReference` 及 `GtA17Bundle`、`GtA17Summary` 里的引用。
6. **编制指引**：`WorkpaperSheetContext` 增可选字段 `inRenderManifest`。`resolveUniverSheetContext` 在 render-config 里找不到页签时置 `false`；HTML 宿主对页面自带页签同样置 `false`。`guidancePanelStore.fetchGuidance` 遇 `inRenderManifest === false` 发 `whole_workbook=true`，请求加 `_silent`。其他消费方不读这个字段，定位契约不变。
7. **归类补齐**：新迁移（号取 `max(磁盘, 共享库已应用)+1`）按种子清单 `DOCX_DOCS` 全部编码 `INSERT … ON CONFLICT (wp_code, sheet_name) DO NOTHING`，`sheet_name = wp_code`，`template_version_id` 取当前版本；回滚脚本删这些 `(wp_code, sheet_name)`。守卫：读 `DOCX_DOCS`，断言每个编码都出现在某个迁移的 `workpaper_sheet_classification` 插入里。
8. **经理看板**：`get_overview` 在 `asyncio.gather` 之前逐项目顺序取 `_trimmed_predicate`（它用 SAVEPOINT，不能与并发查询交错），把 `{项目: 判定}` 传给 `_aggregate_projects`；查询改 JOIN `WpIndex` 按 `(project_id, wp_code)` 分组，Python 里汇总时跳过已裁剪编码，总数 / 已复核 / 待复核 / 逾期同口径。

## 3 R2 打开底稿不写库

### 3.1 原则

- 打开时算出来的预填、默认值、派生值只放内存，页面照常显示。
- 用户写发生时把同一区块的这些值一起保存（行清单整块 JSON 本来就整块保存，不用额外处理；逐格键的区块在第一次用户写前先补存暂存的格）。
- 卸载时只冲刷用户写留下的待保存项（`useChecklistPersistence.flush` 的 pending 本来就只有 save 进去的项，不变）。
- 判断「已有数据」的逻辑不动。

### 3.2 按写入形态

| 形态 | 位置 | 改法 |
|---|---|---|
| 预填一次落库（行清单 JSON） | K7~K13 `initFromResponses` 的 `hasSeededPrefill` 分支；N4 预填；H1-1 分类预填 `applyCategoryPrefill(false)`；H1-2 `seedDetailFromFourTable`；G3 明细 `persistAll` 的挂载调用；D4 `initRows` 的旧格式迁移 | 去掉挂载时的 `_persist` / `persistAll`；确认各自的编辑函数整块保存行清单与合计 |
| 预填一次落库（逐格键） | K3 `seedFromPrefill`；K1 `ensurePortfolioLabels`；B50 `ensurePresetCycleDefaults` | 写内存并记入暂存集；本区块第一次用户写时先补存暂存格 |
| 挂载取试算表数落库 | G11/G14/H10 `loadTrialBalanceFromApi → updateTrialBalance`；同形态 G1/G8/G9/G10/G12/G13/F4/F5 逐个核对 | 挂载取数只更新内存；用户手改试算表数或点取数按钮才保存 |
| 挂载发布审定数 | G11 `publishAdjudicated`、H10 `emitAdjudicated` 的挂载调用写 `*-1-adjudicated-amount` | 挂载只发事件不保存；编辑、发布时照旧保存 |
| 派生值 watch 落库 | K3TabAdjudication 审定合计 watch；D1 ECL 合计 watch；H10 调整分录 overlay（immediate） | 只在本会话有用户写之后才保存；overlay 打开时只改内存 |
| 派生格 + snap 同步 | D3/D5/D6/D7 `syncDerivedCellsIntoStore`（immediate watch）；D4 `syncDerivedRowsIntoStore` | 见 §3.3 |
| 数据加载完成后整页保存 | C24 `loadFromLedger(silent)` 末尾 `debounceSave()` | 静默加载不保存；手动导入、编辑照旧 |
| 回填汇总 | C2~C15 `CControlTestSubPage` 的 `watch(deviationCount, immediate)` → `updateSummaryEnum` | 去掉 immediate；样本变化时才回填 |
| 挂载同步附注 | L2 两个披露页签 deep watch 在数据载入时触发 `scheduleAutoSync`；同形态的其他披露页签逐个核对 | 改由编辑函数触发；数据载入不触发 |
| 挂载上报审计检查 | G11、K11 `onMounted(scheduleAuditCheckReport)` 及数据载入引起的 watch | 只在用户写之后上报 |
| 快照定时器 | `useWorkpaperVersionToolbar` | 作用域销毁时清定时器；打开不再有写，也就不再排快照 |

清单以和平药房拦截巡检（`tmp_page_4xx_autosave/crawl_hpyf.jsonl`）为准补全，新增写入点按同表形态处理。

### 3.3 D 循环派生格

四态判定（前端 `resolvePerCellDerivedState`、后端 `d3_adjudication.per_cell_state`）在「主值、snap 都没写」或「主值 = snap ≠ 派生」时都显示派生值，所以打开时不落派生格不影响显示和后端门禁。snap 的作用是记住「人工覆盖那一刻的派生值」，因此：

1. 打开时不同步派生格（D3/D5/D6/D7）。
2. 用户改派生格时，`updateCell` 同时写主值和 snap（= 当时的派生值）；恢复取数照旧两格都写。S2 / S4 判定因此不依赖打开时的同步。
3. D4-1 的在线编辑投影读 `D4-1-rows` 里的派生行（`phase5_d4_adjudication_sheet`），打开时不落会让「打开后直接切在线编辑」少行 ⇒ 切在线编辑前（宿主已有的 `flushPendingSave` 入口）先同步派生行再冲刷。D3/D5/D6/D7 的在线编辑派生列是公式，不读主值。
4. 既有守卫里断言「挂载即同步」的用例按新语义改：S4 可达性改为「覆盖时写 snap → 上游再变 → S4」。

### 3.4 影响

只打开过、没编辑过的底稿，预填值不再进入公式推送（K3/H1/H10 审定合计写空）、一致性门禁（显示「未执行」）、附注一键刷新（K8~K13 离屏读不到 `*-audited-by-item`）、AI 复核上下文（按无数据），和从没打开过的底稿一致。编辑过的底稿行为不变。

## 4 验证

- 每处修改配单元测试；变异：B50 回到 `project_id: wpId`、重要性去掉年度、找底稿改回旧接口、编制指引去掉清册判断、看板去掉裁剪过滤、各打开写入点恢复挂载保存，测试都要变红。
- 后端：迁移在一次性 PG 库上跑通 + 守卫；经理看板裁剪测试（照 `test_wp_progress_overdue_trim.py`）。
- 前端：`vitest related` 覆盖改动文件；区域类型检查 0 错误。
- 浏览器：拦截巡检医疗器械全量 + 和平药房全量，写库请求 0、4xx 只剩登记的正常项。共享库指纹（两项目 `checklist_responses` 行数与最大更新时间、`workpaper_snapshots` 行数）巡检前后一致。
