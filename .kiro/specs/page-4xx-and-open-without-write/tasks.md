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
