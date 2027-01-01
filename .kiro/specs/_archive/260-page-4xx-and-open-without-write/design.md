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

## 5 复盘遗留修复（R4）

### 5.1 A14-2

根因：`guidance_runtime_facts.normalize_render_sheet_facts` 用去掉全部空白的页签名做身份判重，A14-2 的两张页签归一后同名 ⇒ `ValueError` ⇒ 按页签 422、整本 503。带尾随空格那张是 A14-4 拷贝残留（`a7_a15_xlsx_audit.json`、`A14-2.yaml` 注释都记过），7 张 A14-2 底稿在 checklist_responses 都是 0 行。

修法：`wp_code_overrides.json` 加复合键 `A14-2-A14-2企业层面控制缺陷评价   ` → `skip`（render-config 已有的 `{wp_code}-{sheet_name}` 判据），不改编制指引的「歧义一律拒绝」规则。不选「改判重规则」：身份链上 10 处都绑归一名，改动面大且会放松全平台的歧义拒绝；不选「改模板页签名」：要重新种子化归类表、已有实例对不上。守卫扫模板库全部 xlsx（`xl/workbook.xml` 读页签名，跳过 `_reference`），归一后重名的组里至多一张未被跳过。

### 5.2 空底稿文件

`_resolve_template_path` 与 `resolve_wp_file` 只判 `is_file()`，0 字节也算命中 ⇒ 不回退模板库。两处都加「大小 > 0」：xlsx / docx 都是 zip，0 字节不可能是有效文件。WOPI 写入（`_resolve_put_target`）在「已存在」分支拿不到路径时走「首次保存」分支，归一后仍是同一路径，可正常覆盖写。存量 25 个 0 字节文件不动（行为与「文件不存在」的 482 张一致）。

### 5.3 L2 披露页签

宿主按页签 `v-if` 渲染，披露页签与 L2-2 明细不会同时挂载 ⇒ 需要跨页签的编辑信号。`useL2FormData` 模块级记「每张底稿 L2-2 明细保存成功的次数」，`_doSave` 的 PUT 成功且条目含 `L2-L2-2-rows` 时加一；披露页签按 `(底稿, 版本)` 记已同步到的次数，挂载时和次数变化时若有新的保存，就 `noteUserEdit()`（挂载后再变化时先重新载入）。只在内存里，刷新页面后要靠平台刷新同步，与其他页签一致。

### 5.4 未保存的带入数据

新模块 `components/workpaper/sync/stagedPrefill.ts`：

- `useStagedPrefill({ wpId, label, flush })` 返回 `{ mark, clear, active }`。宿主在把带入值写进内存时 `mark()`，在自己的补存函数里 `clear()`。登记随 effect scope 注销；同时登记一个写入屏障 flusher（有暂存时调 `flush`），切在线编辑时先保存。
- `stagedPrefillLabels(wpId)`：当前有暂存的宿主标签（响应式，版本号 + 各登记的 `active`）。
- `saveStagedPrefill(wpId)`：依次调有暂存的 `flush`，再 `flushPendingWrites()` 等防抖与在途写入结束；失败汇总原因抛出。

外壳：`views/workpaper-editor/StagedPrefillBanner.vue`，挂在 HTML 渲染分支的标题栏下方。WorkpaperEditor 只加一行引用（行数门）。

接入的宿主（每处只在既有暂存点加 `mark()`、在既有补存函数里加 `clear()`）：K1 审定 / K1-8 测算 / K1 两版附注 / K2 / K3 / K7~K13 审定 / K12·K13 两版附注、N4、G8~G14 与 H10 审定的试算表取数、G12·G13·G14·G1·G2·G6·I3 附注回填、H1-1 / H1-2、H10-3、D1-15、D4、B22A、B22B 控制矩阵旧格式迁移、B50、C2~C15 偏差页、F1-4、F1 / K1 辅助余额种子、H1-13 / H8-9 / I1-9 分配表。不接：只改显示、不需要保存的派生值（D3/D5/D6/D7 派生格、H3-12 被审计单位、C24 序时账、F2 裁空行、M5）。

> 实施后更新（2026-12-30）：G6 没接（暂存在 `G6TabDisclosureSOE` 自己的 `applySourceRows` 里，本轮未改）；G1-2 / G3-2 明细没有暂存值、`CControlTestSubPage` 打开不计算，不需要接。B22B 控制矩阵的旧格式迁移原先打开就整表保存，任务 19 核实 B50 时发现，改为登记暂存。

守卫：清单里每个文件都调 `useStagedPrefill(`，且 `mark(` 与 `clear(` 都出现。

### 5.5 B50 真实保存暴露的问题（任务 19）

1. 「保存带入的数据」第一次就 422：`checklist_responses.py` 的 B50 结论白名单原先只收 H/M/L、Y/N 和风险因素来源，页面下拉还写业务循环（D~N、`pervasive`）、类别、拟信赖程度、应对方案、风险因素类型、影响层次、来源「函证」，一保存整批 422。白名单按页面选项补齐；守卫 `test_checklist_conclusion_options_whitelisted.py` 加 B50（选项读前端常量数组）。
2. 保存失败也建快照：B50 / B22A / B22B 两张 / B22C 五个宿主监听 `saving` 由真变假排自动快照，422 后照样建出「无变更」快照，挤掉旧版本。composable 加 `savedCount`（PUT 成功才加一），宿主改 `watch(savedCount)`。
3. 其他宿主（G8 / G10 / G12 / G14 / H10 等）在编辑时就排快照、不看保存结果，逐个改面太大。后端 `VersionTrailService.create_snapshot` 统一兜住：`snapshot_type='auto'`（编辑后自动快照）且与上一份内容相同（按 item_id 比较 conclusion / remark / wp_ref）时不再新建、不做生命周期清理，返回上一份的元数据。手动、导入前、抽凭、签字、状态变更快照不受影响。

### 5.6 数据清理

医疗器械（52c04ed1）12-30 03:44~05:03 的写入只有插入、没有改动更早的行：checklist_responses 426 行（C24 316 + 其余 17 张 110）、workpaper_snapshots 18 个；同窗口还有 2 次离屏附注刷新（改了 44 节附注、626 条值来源）。删检查表行与快照前整行写 jsonl 备份；删后跑统一刷新，附注与值来源按清理后的数据重算。

## 6 剩余项修复（R5）

### 6.1 G6 附注（国企）

`G6TabDisclosureSOE` 挂载时 `loadPersisted()` 后记下结构化披露的序列化形态，`soe.applySourceRows()` 灌数后再比一次，变了且非只读就 `staged.mark()`；`persistStructured()` 与版本恢复后的 `loadPersisted()` 里 `clear()`。补存函数就是 `persistStructured`（走宿主的 `g6:save-items`）。

### 6.2 保存失败保留提示

- `saveStagedPrefill` 记下本轮补存成功返回的条目；随后 `flushPendingWrites()` 失败时把它们重新标成有暂存。多数补存走防抖保存，补存函数返回只代表「已排队」，真正的失败要在屏障里才知道；分不清是哪条失败，一律保留（重试时同值重存，幂等）。
- F1 的 `useF1FormData` 写队列不经写入屏障，`saveImmediate` 吞掉失败。新增 `saveImmediateStrict`（同一队列，失败时拒绝），F1-2 辅助余额种子的补存与 F1-4 分析表（`F1TabAnalysis` 新可选属性 `saveImmediateStrict`，没传退回 `saveImmediate`）改用它；F1-4 保存成功后才丢掉暂存的带入值。
- G6 主表写队列对 422 这类不可重试错误会挡住同一条后续保存，直到重新载入；此时再点「保存带入的数据」不发请求、提示保留，符合「没存上」的事实。

### 6.3 测试替身与基线

- OnlyOffice 回调：新 `tests/_onlyoffice_callback_db.py` 按语句形态分派（`FROM working_paper JOIN wp_index` → 底稿行、`FROM projects` → 软删守卫、其余为空），binding 查询为空即「没有 binding、非 draining」。`test_onlyoffice_word_template_callback.py` 同时挂 `public_router`；属性 13 的期望路径改用本例的存储根。
- 版本回滚：类级 autouse 把 `enforce_wp_gate` 换成放行并断言以 `version_restore` 调用过一次；经理用例包 `stub_unified_content_commit()` 并断言走到了恢复写入。
- 遗留基线：按生成器 `--apply` 重生成 JSON 与前端投影；「单模式切换债有源码行证据」改为统计与逐条证据对得上，另用合成 `.vue` 源证明判据还活着（单模式出现切换控件记债、双向不算）；退出码语义用例把运行时 registry 事实换成静态事实，不连库。
- K10：模型调用换成替身并断言内容回到响应里。
