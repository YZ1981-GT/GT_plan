# 任务：底稿页面接口报错修复、打开底稿不写库

- [x] 1. 拦截写库请求的巡检脚本 + 和平药房全量巡检（补全打开写入清单）（2026-12-30：脚本放在 `audit-platform/frontend/tmp_crawl_block_writes.mjs`（要用前端 node_modules 的 playwright），放行登录 / 编辑锁 / `acnr/resolve-batch` / A17 只读校验，其余非 GET 在浏览器里回假成功并记请求体；`crawl_errors.py` / `writes_items.py` 汇总。医疗器械与和平药房全量巡检补出的写入点（披露页签自动同步、G/K/I 系挂载回填、F1/K1 辅助余额种子、C 循环偏差回填、G11/K11 审计检查上报、K2-1 预填、H3-12 被审计单位、I1/H1/H8 对方底稿数、M2-4 外币行、C24 序时账）全部并入任务 11）
  - `tmp_page_4xx_autosave/crawl_block_writes.mjs`：非 GET 的 `/api/` 请求（登录、编辑锁、`acnr/resolve-batch` 除外）在浏览器里回假成功并记录请求体
  - 跑前跑后核对共享库指纹（两项目 `checklist_responses` 行数与最大更新时间、`workpaper_snapshots` 行数）
  - _需求：R3.1、R2.3_

- [x] 2. B50 / B30 保存与 B50 重要性（2026-12-30：B50 / B30 请求体带真实项目 id（全仓扫 178 处写请求体只有这 3 处取错，`useCControlTestData` 旧副本改为不传）；B50 预置默认循环与现铸身份的科目清单暂存、并进第一次用户写；顺带修：矩阵在 setup 时用空数据建好预置行后不再按载入数据重建 ⇒ 已存风险显示不出来（原先保存全 404 没暴露），宿主 `loadAll` 后调 `reloadFromData`；重要性走项目接口 + 年度 + 静默，「前往设置」跳项目下重要性页。vitest 8 例 + 既有 B50 / 行身份 30 例通过；变异 4/4 打红）
  - 请求体带真实项目 id，全仓同类写法；B50 重要性走 `/api/projects/{项目}/materiality?year=`、静默；「前往设置」路径
  - B50 预置行身份与默认循环暂存，第一次用户写时随科目清单一起保存
  - vitest：请求体 `project_id` 等于项目 id、重要性请求带年度、打开不发 PUT、第一次编辑时批量带上清单与默认循环
  - _需求：R1.1、R1.2、R2.2_

- [x] 3. 执行重要性带年度（G6/G8/G9/G10、I2/I6 截止页签）（2026-12-30：共用函数 `fetchPerformanceMateriality(项目, 年度?)` 没给年度时取项目审计年度，取不到不发请求；截止提示加年度参数，四个页签传 `currentYear`。vitest 5 例；变异 4/4 打红）
  - vitest：有年度带 `year`、无年度不发请求
  - _需求：R1.3_

- [x] 4. 按编码找底稿改走 `resolveWorkpaperByCode`（C1、B22B×2、B22C、B22B 表单、函证舞弊风险）+ A17 删死请求（2026-12-30：6 处改完，函证舞弊风险去掉无用的 `http` 导入；A17 删 `KamReference` / `kamReferences` / `loadKamReferences` 与两处宿主引用；三份把旧接口写进夹具的测试改 mock `wp-id-by-code`（除计划里的两份外，`b22bControlMatrix.spec` 也是）；新守卫 `nonexistentEndpointGuard.spec` 扫全部源文件禁三个不存在的接口。4 文件 43 例通过；变异 3/3 打红）
  - 修两份把旧接口写进夹具的测试
  - _需求：R1.4、R1.5_

- [x] 5. 编制指引：清册外页签请求整本底稿说明（2026-12-30：`WorkpaperSheetContext.inRenderManifest` 只在清册外时出现（值 `false`），清册内不带该字段 ⇒ 既有逐字段比较的用例不受影响；Univer 找不到 render-config 页签、HTML 虚拟页签（`html_data.virtual`，F1-CONF）置值；编辑器把它并进传给编制指引面板的 `whole-workbook`；请求加 `_silent`。真库探针：B15 / F1 / B60C 整本请求均 200。vitest 3 文件 24 例；变异 4/4 打红）
  - `WorkpaperSheetContext.inRenderManifest`；Univer 与 HTML 两个解析入口置值；`guidancePanelStore` 静默 + `whole_workbook`
  - vitest：清册外 ⇒ `whole_workbook=true`、清册内仍按页签请求
  - _需求：R1.6_

- [x] 6. 归类补齐迁移 + 守卫（2026-12-30：V301 / R301 由 `tmp_page_4xx_autosave/gen_v301.py` 按种子清单 32 个编码生成，`id = md5('V301:' || 编码)::uuid`，R301 只删这些确定 id 的行、手工种子的随机 id 行不动；共享库回滚事务演练：插 20 行（正好是缺的 20 个）、重跑插 0、R301 删 20、A18 / S17 原有行不动；随后经 `MigrationRunner.run_pending` 应用 301；全部真实项目缺归类行的编码重查 0 个 404。守卫 `test_docx_classification_seed_migrated` 2 例，变异「去掉 M1A」打红。B5附件 没有 override，归类后派生成 `b-index`，按种子脚本原样，未改）
  - 迁移号实施时现取；一次性 PG 库跑迁移与回滚；守卫：种子清单每个编码都被迁移覆盖
  - 共享库应用后 B60C / M1A 等 20 个编码 `/api/wp-classifications` 返回 200
  - _需求：R1.7_

- [x] 7. 经理看板逾期等计数排除已裁剪底稿（2026-12-30：`get_overview` 在并发聚合前逐项目顺序取 `_trimmed_predicate`，`_aggregate_projects` 改 JOIN `WpIndex` 按 `(项目, 编码)` 分组、Python 汇总时跳过已裁剪编码，四个计数同口径。pytest 2 例 + 既有经理看板 15 例 + 项目看板逾期 2 例通过；变异 2/2 打红）
  - pytest：裁剪编码不计入四个计数、读裁剪失败按未裁剪
  - _需求：R1.8_

- [x] 8. 打开不写库：行清单预填与挂载取数（K7~K13、N4、H1、G3、G11/G14/H10 及同形态试算表取数、G11/H10 挂载发布）（2026-12-30：K8~K13 预填建行记「已预填未存」，第一次 `_persist` 补存审定合计一次；K7 预填分支不再 `_persist`；N4 `pullFromTB(源, { persist })`，打开静默带入只进内存、重新载入且无已存行时再放一次；G8~G14、H10 `loadTrialBalanceFromApi` 加「是否保存」，挂载传否（G12/G14 沿用「手动」参数）、按钮缺省照旧保存；G8/G11/H10 挂载发布只发事件不存审定合计，G13 合计变动只在本页签有过用户写后才存；H1-1 自动分类预填只进内存，重新载入冲掉后再放一次，第一次编辑三块一起保存；H1-2 四表种子抽成 `seedH1DetailRows`，打开只写本地 Map；G1-2 / G3-2 空表占位行不计铸造（同 F3/F5），存量无 id 行的身份迁移仍补存。核对：医疗器械巡检的 `*-1-audited-net/receivable` 是后端公式推送在前端保存之后写的，前端不写了它就不出现。vitest 3 文件 34 例 + `vitest related` 122 文件全过；变异 kseed 5 + gtb 14 + h1g3 6 全部打红）
  - 每个 composable：挂载 0 次保存；第一次编辑整块保存（含合计）
  - _需求：R2.1、R2.2、R2.4_

- [x] 9. 打开不写库：逐格键预填与派生 watch（K3、K1、D1、H10 overlay）（2026-12-30：K3 `seedFromPrefill` 只写本地 Map 并登记，新 `flushSeed` 按 Map 当前值补存，Map 被换掉后再种一次；K3 审定页签合计 watch 在本页签用户写之前只改内存，第一次用户写（改格 / 带入调整 / 结论 / 完整性 / 发布）先补存预填格，合计没存过的一并存；K1 审定表 `onSave` 包一层暂存：打开时 `prefillOnOpen` 补默认组合名称、套四表预填只登记，第一次用户写（含宿主直存的说明 / 结论 / 分布调整）先 `flushStaged`；K1-8 测算合计打开只进内存、保存测算时一起存；K1 上市 / 国企附注首次从源底稿取数只改内存（离屏本就如此），`k1HeadlessDisclosure.spec` 原断言「Tab 挂载即存」改为「不存」；D1-15 ECL 三条合计在本页签用户写之前只记下，第一次写时补存；H10-3 分录聚合首次（打开）只放本地 Map、不发回写事件，之后分录被外部改照旧保存。vitest 4 文件 22 例 + `vitest related` 133 文件全过；变异 t9 13 + k18 2 全部打红。同形态待巡检补：G12/G13/G14/K12/K13 附注页签挂载回填即保存（既有用例明文钉住），任务 11 处理）
  - K3 / K1 暂存格在第一次用户写时补存；派生合计只在本会话用户写后保存
  - _需求：R2.1、R2.2_

- [x] 10. 打开不写库：D 循环派生格（D3/D5/D6/D7）与 D4 派生行（2026-12-30：D3/D5/D6/D7 删去 `syncDerivedCellsIntoStore` 与它的 immediate watch，`updateCell` 改派生格（期末未审）时同时写 snap = 当时派生值；审计说明 watch 加「与已存相同不存」——探针证实首次载入本就不触发，但宿主重载（已存说明变了）会把读回的值原样存一次；D4 行清单拆出 `putRowList`（只写 Map），派生行同步与旧格式迁移都只写内存并记 `rowListUnsaved`，`flushSave` 读 Map 当前值、下一次保存自然带上，`flushPendingSave`（桥切在线编辑前调）在无防抖但有未存行时也落一次，说明 / 结论同加「与已存相同不存」。核对：Excel 导入只写主值不写 snap，旧逻辑下没打开过就导入同样判 S2，新逻辑不变。既有 `d3/d5/d6/d7CellOverrideRender.spec` 7 例按新语义改：覆盖改走 `updateCell`（S4 判据 = 经页面覆盖 → 上游再变），「同步器落库」断言改为「store 里没有派生格、显示仍是派生值」；新增 `d4OpenWithoutWrite.spec` 4 例 + D3/D5/D7 重载各 1 例。D 循环 `vitest related` 123 文件 2079 例通过；变异 t10 11/11 打红）
  - 打开不同步；改派生格同时写 snap；D4 切在线编辑前同步派生行；改写断言「挂载即同步」的既有用例
  - _需求：R2.1、R2.2_

- [x] 11. 打开不写库：C24、C2~C15 偏差回填、披露页签自动同步、审计检查上报、快照定时器（2026-12-30：①披露页签自动同步：`useDisclosureAutoSync` 加 `deferUntilEdit` / `noteUserEdit` / `trackEdit`，60 个 watch 触发同步的页签全部改为第一次用户保存后才同步（L2 两版没有编辑路径，登记 `NO_EDIT_PATH`，只手动 / 平台刷新同步），AST 守卫钉住；G12/G13/G14/G1/G2/G6/I3/K12/K13 挂载回填改只进内存、第一次用户写补存；②B22A 打开时的格式迁移改暂存；C 循环偏差槽位只在内存建、同值不存；③F1/K1 辅助余额种子后端加 `persist` 参数，前端打开时传 `false`；④G11/K11 审计检查上报只在本页签有过用户写后才发；⑤K2-1 四表预填 / 历史行迁移只进内存（`flushSeed`），孤儿空键只从本地移除；⑥F2 系 12 张明细表加载时裁空行 / 升级旧格式不再定时保存；⑦H1-13 / H8-9 / I1-9 打开时自动拉对方底稿数只进内存（`flushPending`），H8 旧比例结构迁移同样暂存；I1 摊销分支只在用户点分段时保存；⑧H3-12 被审计单位只带入显示；⑨M2-4 删去深度监听 rows 自动保存；⑩C24 打开时自动拉序时账只算不存；⑪共享持久化适配器 `useChecklistPersistence` 对「无未落库改动、无在途请求、与库里同值」的保存统一跳过（载入回填 → 监听 → 存回同值），覆盖所有走该适配器的宿主；⑫顺带：变异在主工作区改文件触发 HMR、浏览器记住失败的模块地址 ⇒ 「页面渲染出错: Failed to fetch dynamically imported module」，`ErrorBoundary` 识别模块加载失败后整页刷新（同一地址 60 秒内只自动一次），变异一律改在镜像目录跑。快照定时器不在卸载时清（会丢用户改动的快照），由「打开不写」消除来源。vitest related 367 文件 5160 例 0 失败；全量 vue-tsc 0 错误；变异 disc 27 + t11 14 + aux 6 + eb 4 + acr 5 + k2 18 + f2t 13 + alloc 28 + noop 8 + c24 2 全部打红）
  - 以及任务 1 巡检补出的其余写入点
  - _需求：R2.1、R2.3_

- [x] 12. 验证（2026-12-30：①本 spec 改过的前端文件 `vitest related` 367 文件 5160 例 0 失败，之后补修两批再跑 124 文件 2123 例 + 115 文件 1991 例 0 失败；全量 vue-tsc（40GB 堆）0 错误（首轮查出 8 个本批新错误已修：三个分配表 `@click` 改闭包、两份测试补类型、函证舞弊风险补无项目判断）；后端 4 个测试文件 12 例通过；变异 k2 18 + f2t 13 + alloc 28 + noop 8 + c24 2 + rp 12 全部打红（另见任务 11）。②拦截巡检：医疗器械 282 张底稿 / 679 个页签，写请求 0；和平药房 796 张，拦下 2 个——F1-2 `import-aux-balance?persist=false`（后端只算不存，巡检脚本改为放行，放行后指纹不变）和 F1-4 打开时从试算表带入锚点后存 `F1-ana-pack`（已修：`fillCrossCycleFromTb(..., { persist: false })` 只进内存、重新载入后再放一次），修后定向复跑 16 张写请求 0。③4xx：A16 等审计报告未生成 404（已登记）；按编码找本项目没有的底稿 404（G0→G1~G10、C1→B22A、H1/H8/I1 分配表→I6，与 G0 同性质，静默）；巡检新查出 3 个不存在的接口已修：`/api/projects/{项目}/related-parties`（D3/F1 关联方清单恒空、H1/H2/H4 先 404 再退）与 `related-party-summary`（H1-18/H2-17 的 A7 合计恒取不到）改走 EQCR 关联方接口（`fetchRelatedPartyNames` / `fetchRelatedPartyTransactionSummary`），M5-4 的 `m6-net-profit`（后端没有、读的条目也没人写）删去，打开时恢复已存值改 `restoreStored` 只赋值不保存；守卫 `nonexistentEndpointGuard.spec` 加这三个。🔴 未解决、待拍板：A14-2 模板本身有两个只差尾随空格的页签（「A14-2企业层面控制缺陷评价   」与「A14-2企业层面控制缺陷评价」，内容不同），编制指引按去空白后的名字判重 ⇒ 所有项目 A14-2 编制指引 422 / 整本 503。④路由 / 渲染错误 0；「HUNG」4 张（C24、A6-1、B30-13-1、K0）是巡检 150 秒预算内页签太多（35~47 个）没点完，C24 单独实测 10 个页签每个 1.5 秒内可操作、写请求 0，K0 复跑通过。⑤共享库指纹（两项目 checklist_responses 行数 / 最大更新时间、workpaper_snapshots 行数）巡检前后一致。⑥浏览器：B50 打开写请求 0；第一次编辑（矩阵加科目）发出 1 个保存请求、请求体 `project_id` 等于项目 id（全库 B50 都是 0 行，放行会在真实项目留下数据 ⇒ 拦下未落库，后端门禁按项目 id 校验见任务 2）；B60C 在巡检中正常打开）
  - 后端相关测试与守卫；`vitest related`；区域类型检查 0 错误；变异全部打红
  - 拦截巡检医疗器械 + 和平药房全量：写库请求 0、4xx 只剩登记项、路由 / 渲染错误 0；共享库指纹前后一致
  - _需求：R3.2、R3.3_

- [x] 13. 收尾（2026-12-30：INDEX 活跃行改 13/13；CATALOG 重生成 `--check` 无漂移；INDEX 统计行守卫 `test_statistics_line_matches_the_live_counts` 在新 spec 入库前必红（Active 8 vs 已入库 6，属预期，其余 26 例通过）；memory 活跃 spec 行更新；未提交，等用户决定）
  - INDEX / CATALOG；memory；向用户报告
  - _需求：—_

## 复盘遗留（2026-12-30 追加，R4）

- [x] 14. A14-2 编制指引：复合键跳过拷贝残留页签 + 模板重名守卫（2026-12-30：`wp_code_overrides.json` 加 `A14-2-A14-2企业层面控制缺陷评价   ` → skip；守卫 `test_template_sheet_name_collision.py` 3 例（扫 372 个模板只剩这一组，`_reference` 参考示例不在扫描面），去掉该键变异打红；顺带修 `test_wp_guidance_router.py` 3 例 HEAD 即红（替身 `_Db` 缺同步 `get_bind`，11-23 `fetch_project_audit_year` 改按方言分派后就红）。运行中后端 5 个项目 A14-2：render-config 页签只剩真实页 + 示例页，编制指引按页签 / 整本 / 不带参数均 200）
  - 运行中后端实测 A14-2 按页签 / 整本编制指引 200
  - _需求：R4.1_

- [x] 15. 0 字节底稿文件按缺失处理（render-config + `resolve_wp_file`）（2026-12-30：`_resolve_template_path`、`resolve_wp_file` 加「大小 > 0」，OnlyOffice 工作副本 `_resolve_wp_file` 遇 0 字节且有模板时丢弃重拷；`test_zero_byte_workpaper_file.py` 3 例，变异 3/3 打红；运行中后端和平药房 A16-1 / A16-2 `render-config?force_component_type=word-template` 返回模板结构（125 段 3 表 / 113 段 4 表），原先 `html_data: null`。存量 25 个 0 字节文件不动）
  - pytest：0 字节实例回退模板库；和平药房 A16-1 结构化视图实测
  - _需求：R4.2_

- [x] 16. L2 披露页签：L2-2 明细保存后打开披露页签自动同步；去掉 `NO_EDIT_PATH`（2026-12-30：新 `l2DetailEditSignal.ts`（按底稿计数、按 `(底稿, 上市/国企)` 消费）；`useL2FormData._doSave` PUT 成功且含 `L2-L2-2-rows` 时计数，`useL2ImportExport.importData` 成功导入 L2-2 / 整本时计数；两版披露页签 `watchL2DetailWrites` → `autoSync.noteUserEdit()`；`NO_EDIT_PATH` 清空（原理由里「手动同步照常」不实：两页都没有同步按钮）。vitest：`disclosureDeferUntilEdit.spec` 加 L2 行为 3 例 + `l2DetailEditSignal.spec` 2 例，30 例通过；变异 l2 8/8 打红）
  - vitest：只打开 0 同步；保存明细后打开 1 次；再打开不再同步
  - _需求：R4.3_

- [x] 17. 未保存带入数据提示与保存入口：`stagedPrefill.ts` + 标题栏提示 + D4 先接（2026-12-30：`sync/stagedPrefill.ts`（`useStagedPrefill` → `mark / clear / active`，登记随 scope 注销，另登记写入屏障 flusher；`saveStagedPrefill` 逐条补存后调 `flushPendingWrites` 等防抖，期间屏障里的暂存 flusher 不重复补存；失败按「标签：原因」汇总）；`views/workpaper-editor/StagedPrefillBanner.vue` 挂在 HTML 分支标题栏下（只读不显示，离开不拦截）；D4 `rowListUnsaved` 改为登记，`flushPendingSave` 回到 pending-only 形态（写入屏障覆盖棘轮要求）。vitest `stagedPrefill.spec` 6 例 + D4 1 例）
  - vitest：登记 / 注销、标签响应式、保存调 flush 与屏障、失败汇总
  - _需求：R4.4_

- [x] 18. 各宿主接入 `useStagedPrefill`（K / G·H·I / B·C·D·F·N 三组）+ 结构守卫（2026-12-30：47 处登记——K1 审定 / K1-8 测算 / K1 两版附注 / K2 / K3 / K7~K13 审定 / K12·K13 两版附注 / N4、G8~G14 与 H10 试算表取数、G12·G13·G14·G1·G2·I3 附注回填、H1-1 / H1-2 / H10-3、H1-13 / H8-9 / I1-9 分配表、D1-15、D4、B22A、B50、C 循环偏差页、F1-4、K1-2 / F1-2 辅助余额种子（种子函数加 `onStaged` 回调，宿主 setup 里登记）；只在确有带入值且与库里不同时 mark。没接：G6（暂存在 `G6TabDisclosureSOE` 自己的 `applySourceRows`，本轮未改）、G1-2 / G3-2（无暂存值）、CControlTestSubPage（打开不计算）。B50 / K7 宿主补传只读与底稿 id 后才登记。新测试 `stagedPrefillK.spec` 51 例、`stagedPrefillGHI.spec` 65 例、`stagedPrefillBCDF.spec` 23 例、`stagedPrefillAuxSeed.spec` 4 例；结构守卫 `stagedPrefillCoverage.spec`（清单 47 个文件双向对账、mark / clear 都在）。`vitest related` 65 个改动文件 → 203 文件 3473 例 0 失败；全量 vue-tsc 0 错误；变异 staged 19/19 打红）
  - _需求：R4.4_

- [x] 19. B50 真实保存核实（写后按备份还原）（2026-12-30：医疗器械 B50 浏览器实测「保存带入的数据」第一次 422（B50 结论白名单缺页面下拉取值）⇒ `checklist_responses.py` 补齐，`test_checklist_conclusion_options_whitelisted.py` 加 B50 22 passed；重测 PUT 200、库里 3 行 `project_id=52c04ed1…`、保存后与刷新后提示都消失。同轮发现并修：①B50 / B22A / B22B 两张 / B22C 五个宿主按 `saving` 由真变假排快照，422 后照样建「无变更」快照 ⇒ composable 加 `savedCount`、宿主 `watch(savedCount)`；②B22B 控制矩阵旧格式迁移打开即整表保存 ⇒ 改登记暂存（宿主传只读判定，只读不登记）；③后端 `create_snapshot` 对 `auto` 类型与上一份内容相同时不再新建（G8/G10/G12/G14/H10 等编辑即排快照的宿主一并兜住）。测试 `bHostSavedCount.spec` 14 例、`test_version_trail_auto_dedupe.py` 10 例；变异前端 bsave 15/15、后端 snap 4/4 打红；`vitest related` 10 个改动文件 → 118 文件 2049 例 0 失败；全量 vue-tsc 0 错误。测完按备份 `tmp_page_4xx_autosave/b50_restore_backup.jsonl` 删 3 行 + 4 个快照，B50 回到 0 行、快照只剩巡检留下的 34d9004d（任务 20 处理）；测试前 B50 只有 1 个快照，没有旧快照被挤掉）
  - _需求：R4.5_

- [x] 20. 医疗器械旧巡检写入清理（备份 → 删除 → 统一刷新）（2026-12-30：删前复核窗口 03:40~05:10 内 checklist_responses 426 行全是巡检账号插入、窗口后没人再改、更早的行没被改；workpaper_snapshots 18 个全是该账号的 `auto`。整行备份 `tmp_page_4xx_autosave/yl_cleanup_backup.jsonl`（444 行）后一个事务删除，窗口内剩 0。随后经运行中后端 `execute-full-chain` 跑统一刷新（任务 74351e66，五步全部完成，14 秒；附注同步 44 节，公式推送 written 2 / unchanged 331）。刷新后窗口内的附注与公式推送状态都已重写；值来源剩 12 条是巡检建的 H1-1 明细行（行已删、刷新因「明细表还没有行」跳过 H1），备份 `yl_cleanup_prov_backup.jsonl` 后删除。没动：附注校验历史 3 条（每次校验追加的记录）；K12 底稿 `updated_at` 与一条已发布的 `workpaper.saved` 事件（巡检切在线编辑时的投影保存）。K1 被挤掉的旧快照无法恢复。刷新回执里 K1「坏账准备审定合计 0.00 与试算表 1231-03 差 6,175,325.43」是删掉巡检写的 K1-1 行后的真实状态（K1 没人编制过））
  - _需求：R4.6_

- [x] 21. 验证与收尾：后端相关测试、`vitest related`、全量类型检查、变异、浏览器、INDEX / CATALOG / memory（2026-12-31：后端按改动模块挑 414 个测试文件，主工作区与 HEAD worktree 同条件（不存在的 PG 库）各跑一遍做失败集合差集：新增红 1 条 `test_k10_integration::test_k10_ai_generate_route_registered`，把同一份 `.env` 放进 HEAD worktree 也红 ⇒ 环境差异、与本批无关；HEAD 预存红 legacy_baseline 3 / OnlyOffice 回调 4 / 版本回滚权限 3 未修。前端 `vitest related` 两轮（65 个文件 → 203 文件 3473 例；B 类 10 个文件 → 118 文件 2049 例）0 失败，全量 vue-tsc 0 错误。变异：l2 8/8、staged 19/19、bsave 15/15、后端 zero 3/3、snap 4/4。浏览器（写请求全部拦截、不进共享库）：B50 打开 0 写、模拟 422 后不建快照且提示仍在、成功后建 1 个快照且提示消失；四川物流 B22A / B22B / B22C 打开 0 写；运行中后端对 B50 连发两次 `auto` 快照返回同一 id（测完删除，B50 回到 0 个快照）。INDEX 本 spec 行改 21/21，CATALOG 在推送 worktree 里重生成，memory 已更新）
  - _需求：R3_

## 剩余项修复（2026-12-31 追加，R5）

- [x] 22. G6 附注（国企）接入「保存带入的数据」（2026-12-31：`G6TabDisclosureSOE` 灌数前后比对已存形态，变了才登记；`persistStructured` / 版本恢复清除；覆盖清单加入。新测试 `stagedPrefillG6Soe.spec` 6 例（打开 0 次保存并登记、保存后整表存一次且提示消失、只读不登记、与已存一致不登记、三个宿主监听器结构守卫）；`g6HeadlessDisclosure.spec` 静态接线断言同步改）
  - _需求：R5.1、R5.3_

- [x] 23. 保存失败保留提示（屏障失败重新标记 + F1 严格保存）（2026-12-31：`saveStagedPrefill` 屏障失败时本轮补存过的条目重新标记；`useF1FormData.saveImmediateStrict`，F1-2 种子与 F1-4 分析表补存改用；F1-4 成功后才丢暂存；G6 三宿主 `g6:save-items` 监听器接住失败、失败不建快照。测试 `stagedPrefill.spec` +1、`stagedPrefillBCDF.spec` +1、`useF1FormData.spec` +3）
  - _需求：R5.2、R5.3_

- [x] 24. 改动前就失败的 16 个测试修替身与基线（2026-12-31：OnlyOffice 回调 9 例、版本回滚权限 3 例、遗留基线 3 例、K10 1 例，见 design §6.3；`test_wp_onlyoffice_router` / `test_onlyoffice_word_template_callback` / `test_onlyoffice_wopi_auth` 76 passed，`test_version_trail_integration` 16 passed，`test_workpaper_sync_legacy_baseline` 6 passed，`test_k10_integration` 44 passed；遗留基线重生成后 task13 两例、task73 一例随之转绿。task73 其余 16 例是清册复核门，见 R5.5，未动）
  - _需求：R5.4_

- [x] 25. R5 验证与收尾（2026-12-31：后端挑读遗留基线 / OnlyOffice / 版本链 / K10 / 同步清册生成器的 85 个测试文件，主工作区与 HEAD worktree 同条件各跑一遍：修好 17、新增红 2（`test_sync_editor_host_discovery_contract` 现算清册两例——HEAD worktree 没有 node_modules 时这两例跳过，补上前端依赖联接后 HEAD 同样红，属清册复核门，与本批无关）；`test_version_trail_integration.py` 超 800 行门 ⇒ 回滚权限用例拆到 `test_version_trail_rollback_permission.py`；`vitest related` 10 个改动文件 → 203 文件 3433 例 0 失败；全量 vue-tsc 0 错误；变异前端 r5 10/10、后端 r5 6/6（回调落盘、回滚角色门、单模式切换判据、闭合检查退出码、K10 返回内容）。浏览器（写请求全部拦截、不进共享库）：四川物流 G6 国企附注打开 0 写、提示显示，模拟 503 保存提示保留、重试 200 提示消失，模拟 422 后写队列挡住再存、提示保留，页面错误 0；陕西华氏 F1-2（只在页面内存去掉明细触发辅助余额种子）提示显示，503 保留、200 消失）
  - _需求：R3、R5_

> 复核演练（2026-12-31，临时 worktree，未提交）：更新 `approved_source_digest` 并重生成四件同步生成物后只多绿 6 个测试，另 17 个红与复核门无关（能力未裁决 77 条等），详见 requirements R5.5 后的「实施后更新」。复核门是否更新仍待用户决定；剩下 17 个红属已归档双向回写总 spec 的遗留。
