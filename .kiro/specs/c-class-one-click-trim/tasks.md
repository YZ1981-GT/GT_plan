# Implementation Plan: C 类一键裁剪

## Overview

2026-12-15 立项并实施（未提交）。[需求](requirements.md) · [设计](design.md) · [建议书](../../../docs/proposals/c-class-one-click-trim-2026-12-15.md)

## Tasks

- [x] 1. 清单：`c_class_trim_profile.py`（键函数、读取、分类）+ 生成器 `gen_c_class_trim_profile.py`（`--check`）+ `data/c_class_trim_profile.json` + 守卫（覆盖、键唯一、分类合法、拍板结论）。（R1）
  - 89 个科目、1124 个键（同编码多版页签合并），默认裁 271 张 + K 循环 16 个 IPO 程序行；`test_profile.py` 22 passed（含子程序表组成员须为同科目可改表）。
- [x] 2. 存储与理由码：V289 / R289 迁移、ORM `WorkpaperSheetTrim`、`TrimReasonCode.C_CLASS_SIMPLIFIED` 与前端镜像。（R3.1）
  - SQLite 部分唯一索引实测拦重复活跃行；理由码契约后端 33 passed、前端 `procedureTrimDecision.spec.ts` 118 passed。V289 待启动时落库（任务 7 核对）。
- [x] 3. 服务与接口：`c_class_trim_service.py`（plan / preview / apply、目标集合、整行条目、资格、409、幂等）+ 路由注册 + 服务测试。（R2、R3）
  - `test_service.py` 9 passed（含子程序表随组恢复）；进程内变异 8/8 打红（原 M3「组不全时移出子程序表」是等价变异：子程序表属锁定分类进不了目标，`discard` 恒为空操作，已删并改为一次求并集）；路由注册两守卫 + `{pid}` 鉴权基线 55 passed；`tests/procedure_trim` 387 passed（唯一红为 pg_only 用例连不存在的库，环境红）。
- [x] 4. 显示判定：`sheet_trim_state.py`、render-config `trim_state` 参数与契约、`_a_program` 程序表投影 + 测试。（R4.1~R4.3、R5.1）
  - 读取进保存点、失败只记 warning；`test_render_state.py` + wire 契约 + 共享载荷 + 理由码契约合计 99 passed；变异 12/12 打红（子程序表组首码判定改用 E26A 才测得出：D4-22A 去掉 A 按编码层级也能推到）；前端 `renderConfigSharedHtml.spec.ts` 8 passed（URL 带 `trim_state=1`）。
- [x] 5. 前端弹窗：`cClassTrimApi.ts`、`cClassTrimSelection.ts`、`CClassTrimDialog.vue`、程序裁剪页入口 + 测试。（R2）
  - `cClassTrimSelection.spec.ts` 12 passed、`CClassTrimDialog.spec.ts` 8 passed（预览 → 汇总确认 → 编制内容二次确认 → 执行；409 重读清单保留勾选；A / B 类只能撤销；理由为空不可执行）；程序裁剪页入口（有未保存修改先拦下、首次打开才挂载、执行后重载本循环）补 2 例，页面相关 4 个测试文件 160 passed。
- [x] 6. 前端隐藏：页签过滤与开关、底稿目录置灰、程序表开关与派生行、程序裁剪页隐藏已保存裁剪行 + 测试。（R4）
  - `composables/trimmedSheets.ts`（跳到被隐藏的已裁页签时自动显示，含深链 `initialSheet`）+ `GtWpTrimmedToggle.vue`；GtWpRenderer 净增 0 行（1508，白名单 1509）；底稿目录置灰做在 `GtBArchitectureTree`（GtBIndex 与「切换」弹出树共用）；程序表默认隐藏不适用行、派生行不显示「恢复执行」；程序裁剪页隐藏已保存且仍是裁剪的行（搜索 / 复核定位时照常列出）。`trimmedSheets.spec.ts` + `trimRowVisibility.spec.ts` + `GtAProgramConsole.spec.ts` 37 passed（后者 2 例按 R4.4 改期望）；GtWpRenderer 相关 6 个文件 41 passed；前后端前缀与编码正则一致由后端 `test_render_state.py` 两例核对。
- [x] 7. 回归与浏览器实测：后端相关测试与契约、前端相关 vitest、vue-tsc 无新增错误；隔离测试项目执行 → 核对 → 撤销，控制台无报错。（R5、R6）
  - 后端：`tests/c_class_trim` 50 passed；渲染 / 程序表相关 14 个既有文件 1872 passed，另 4 个渲染管线守卫失败在 HEAD worktree 上同样失败（基线红）、15 个夹具连不存在的库（环境），其中 4 个投影 / 渲染用例连真库（回滚事务）4 passed。V289 已由开发服务器重启落库，校验和与磁盘一致。
  - 前端：裁剪 / 程序表 / 渲染器相关 41 个文件 823 例中 6 例失败，原因是 `GtAProgramConsoleChipDisabled` / `RowControl` 两个文件要找不适用行，按 R4.4 默认隐藏后找不到，挂载后打开开关即过（13 passed）。vue-tsc 在 HEAD worktree 上「基线 vs 基线 + 本次改动」按（文件、错误码、信息）比对：1098 → 1098，新增 0（首轮比出 GtWpRenderer 合成页签缺可选字段 3 条，已改成 `isTrimmedTab` / `trimmedTabTitle` 后消除）。
  - 浏览器（127.0.0.1:3030，新建隔离项目【测试】C类一键裁剪实测 58ffd3c2，D/E/K 程序初始化，生成 D1/D2/E1/K8）：弹窗按循环列科目、计数、锁定项、预填理由；默认执行裁 271 张表 + 16 条专项行 + 7 条程序行整行不适用；D2 隐藏 5 张、E1 隐藏 14 张、K8 隐藏 2 张，目录卡片置灰、目录进度只计未裁的表（D2 0/7、E1 0/13），点置灰卡片自动显示并跳到该页签；程序表 D2A / K8A 默认隐藏派生行，开关显示后理由正确、无「恢复执行」；程序裁剪页隐藏已保存裁剪行；页面上取消 D2-5 再执行，PG 上该行恢复执行、记录软删并记操作人；整批撤销后程序行、表级记录、页签标记、派生行全部复原。控制台 0 error（警告均为 WorkpaperEditor 过渡动画 / 工具栏下拉 / CycleProgramConsoleTab 缺 schema 三类既有警告）。实测中修了一处：窗口高 777 时弹窗底部按钮出屏，主体高度改为随窗口收缩。
- [x] 8. 收尾：INDEX 登记、建议书第五节写明拍板结论、memory 更新、清理 `tmp_c_trim/`。
  - 建议书标题改为已拍板、第三节各小节补「定稿」、第五节写拍板结论、第六节附录按数据文件重新生成（1124 张，默认保留 853 / 裁剪 271，专项程序行 16 条）；需求 R1.1 / R1.4 改为页签与合并后表数两种口径；INDEX 本行进度更新；`CATALOG.md` 由生成器重建（`--check` 通过，本 spec 已收录）；memory 更新；`tmp_c_trim/` 已删除（临时 worktree 已移除）。
  - `test_spec_index_consistency.py` 剩 3 例红，原因是并发会话新建的 `consol-note-d1-refresh-integrity` 未登记 INDEX，与本 spec 无关。
  - 保留的测试数据：共享库里的隔离项目【测试】C类一键裁剪实测（58ffd3c2），已撤销到执行前状态，不需要可在项目列表删除。

## 复盘与后续改进（2026-12-15，未实施，按优先级）

P1（真实缺口，建议先做）

- 操作日志：程序表逐行裁剪经 `procedure_trim_engine` 写语义操作日志（`workpaper.procedure_trimmed`）；本功能的表级增删只记在 `workpaper_sheet_trims`（谁、何时、理由），统一操作日志里看不到裁了哪些表（通用 HTTP 请求日志是否带请求体未核实）。改法：`c_class_trim_service.apply` 末尾写一条操作日志（裁 / 恢复的键、理由、清单版本），约 10 行。
- 程序表派生裁剪只在渲染时投影：页面数据里仍是待执行，读持久化页面数据的消费方会把它当未完成。程序表控制台自己的导出用的是投影后的数据，不受影响；离线导出 `wp_export/export_engine.py` 的程序表、进度看板、质控规则未逐个核实。改法：先列出读 `programs[].status` 的后端消费方，再决定让它们同样调用 `project_program_trims`，或在保存时落库。
- 默认隐藏对所有项目生效：已有项目里被程序行裁剪覆盖的页签、程序表不适用行、程序裁剪页已裁行现在都默认隐藏。是否只对有 C 类记录的项目默认隐藏，或首次出现开关时给一句提示，需用户拍板。

P2（值得做）

- 弹窗：1124 张表没有搜索，也不能只看改过的表；左栏列出全部 89 个科目，含本项目没初始化、没生成底稿的循环。建议加编号 / 名称搜索、「只看已生成底稿的科目」、改过的科目打标记。
- 入口：需求 R2.1 写 A / B 类「置灰并说明原因」，现在是按钮照常可点，进弹窗后执行按钮禁用并显示原因（这样才能保留撤销）。可改成按钮旁标「A 类不适用」，仍能打开弹窗撤销。
- 手工改裁的风险表没有单独提醒：披露关联、函证、监盘类默认保留但可改，用户改成裁剪时，确认框应单独列出「以下表给附注供数 / 属准则要求」。
- 重复读取：带 `trim_state=1` 的 render-config 读一次裁剪状态，整册里每个程序表页签再各读一次，循环程序控制台自加载又读一次（每次 2 个查询）。实测计划接口约 50 ms，量不大；按 6000 并发目标，可按请求缓存在 `db.info` 上，先压测再定。
- 自动化：浏览器实测是 Playwright MCP 手工步骤（MCP 浏览器被多会话共用，不稳）。建议把执行 → 逐张恢复 → 撤销写成无头脚本放 `evidence/`；PG 上并发执行撞部分唯一索引 → 409 只有 SQLite 单测，补一个 `pg_only` 用例。

P3（维护）

- 行数余量：`ProcedureTrimming.vue` 4183（门禁阈值 4212）、`GtAProgramConsole.vue` 1901（阈值 1983），后续新逻辑放伴生组件或 composable。
- 清单只能由开发改 JSON；若事务所要按行业或项目调整，需要管理页或项目级覆盖。
- 未在内网地址（http，非安全上下文）复测；请求号用带回退的 `newUuid`，风险低。

### 处理结果（2026-12-15 同日，未提交）

- P1 操作日志：已加。`apply` 有变化时写一条 `project.c_class_trim_applied`（裁 / 恢复的键、整行裁 / 恢复的程序行、理由、清单版本、请求号）；同一请求重试没有变化不再写；写失败只告警，不回滚裁剪。`test_service.py` 新增 1 例。日志经队列落库这一段没有实测。
- P1 派生裁剪只在渲染时投影：查过后端全部读 `programs[].status` 的地方，没有质控规则、签字 / 复核门禁、Excel / Word / PDF 导出读它。A 循环程序进度只统计 A 循环（不在 D~N 范围，不会派生），B2 → B1A 自动完成读的数据路径实际为空，都不受影响。唯一显示不一致的是程序表「审计逻辑图」（`wp_audit_flow_graph.py`），已改为同口径投影（返回副本，不改已存数据），新增 1 例。委派人保存控制台时会把派生行写进页面数据，撤销靠前缀规则复原；归档包导出的是原始 JSON，保留未投影状态。
- P1 默认隐藏对所有项目生效：与已批准的 R4.1 一致，保持现状，待用户另行决定。
- P2 弹窗：加搜索框（科目或表的编号 / 名称，命中的科目自动选中），改过默认处理的科目标「已改」；默认保留的披露关联、函证、监盘盘点、待确认保留表被改成裁剪时，确认框最前面单独列出。浏览器实测通过（搜「截止」列出 8 个科目，D1-12 改裁后确认框首行提醒），控制台 0 错误。
- P2 入口：保留「弹窗可打开、执行置灰、可撤销」的做法，需求 R2.1 措辞改为与实现一致。
- P2 重复读取：裁剪状态按会话缓存在 `db.info`（同一请求只读一次），C 类执行写完记录后清缓存，新增 1 例。
- 回归：后端 `tests/c_class_trim` + 审计逻辑图 + `{pid}` 鉴权基线 73 passed；前端选择 / 弹窗 / 页签过滤 35 passed；改过的文件编辑器诊断无错误。全量 vue-tsc 本轮没有重跑。
- 留给下一个会话：左栏「只看已生成底稿的科目」（需要计划接口带出每个科目是否已生成底稿）、执行 → 恢复 → 撤销的无头 E2E 脚本、PG 上并发执行撞部分唯一索引返回 409 的 `pg_only` 用例、内网地址复测、全量 vue-tsc 差集复核；P3 各项不变。

### 处理结果（第二轮，2026-12-15 晚，未提交）

- 默认隐藏改为只对有生效 C 类裁剪的项目（用户拍板，R4.1 / R4.4 / R4.5 已改）：判据是项目有 `source = c_class_profile` 的有效表级记录（撤销后不算）。render-config 带 `trim_state=1` 时顶层下发 `c_class_trim_active`（契约 `PARAM_GATED_ROOT_FIELDS` 与前端 `RENDER_CONFIG_FIELD_STATUS` 登记），页签过滤与程序表经渲染器 provide / inject 取默认值；程序裁剪页读新增的只读接口 `GET /api/projects/{project_id}/c-class-trim/status`（项目成员可用）。三处开关共用 `showTrimmedToggle`：用户没动过跟随项目，动过以用户为准。
- 弹窗左栏「只看已生成底稿的科目」：plan 每个科目带 `generated`（未删除、未进回收站的底稿，编码按 `account_of_table` 归并，K1 / K10 不混）；有科目生成了底稿时默认勾选，并提示其余科目执行时同样按勾选处理。
- 并发缺陷（新发现、已修）：`plan_digest` 原来只含清单版本、勾选与理由，两人基于同一现状预览、勾选不同时，后执行的一方会按过期的确认框覆盖对方（例如替对方恢复刚裁的 K8A#6），违反 R3.4。先写 SQLite 用例在改前代码上复现（DID NOT RAISE），再把实际变更（表级增删 + 整行条目）纳入摘要；摘要不符但现状已是目标（同一请求重试、别人做了同样的修改）按无变化成功。
- PG 用例 `tests/c_class_trim/test_concurrency_pg.py`（pg_only，提交型临时 schema，`workpaper_sheet_trims` 用 V289 原文建）：勾选不同 ⇒ 一方成功一方 409、两次执行确有重叠、生效的是先执行一方；勾选相同 ⇒ 后一方无变化成功；去掉咨询锁 ⇒ 部分唯一索引兜底 409、软删后可再裁。连共享库 3 passed，临时 schema 无残留；连不上 PG 时跳过。
- 变异（进程内改内存源码）7 / 7 打红：摘要退回旧口径（SQLite 与 PG 各红）、摘要不符一律 409（重试与同选红）、去掉唯一索引冲突翻译、status 不看软删与来源、已生成不排除回收站。
- 无头 E2E `evidence/cct_e2e.mjs`（结果 `evidence/browser-e2e-2026-12-15.md`）：粗裁一条程序行 → 无 C 类裁剪时三处照常显示 → 弹窗过滤 → 默认执行 → 逐张恢复 D2-5 → 整批撤销 → 复原并核对编辑锁已释放。`127.0.0.1:3030` 与内网 `192.168.20.60:3030` 各 18 / 18，控制台 0 错误。实测抓到并修了一处：确认框把其他原因已裁（锁定）的 D2-9 / D2-11 / D2-12 列成「默认保留，现改为裁剪」，`riskyTrimLines` 改为只看可改的表并补单测。
- 回归：后端 `tests/c_class_trim` + 渲染契约 70 passed；`tests/procedure_trim` + `tests/c_class_trim` + 32 个渲染 / 程序表文件 2581 passed，失败集合与 HEAD worktree 比只多 1 条 `test_task23_zero_regression`（字节比对 `note_empty_table_detector.py`，该文件是并发会话改的，不属本 spec），路由与鉴权守卫除 HEAD 同样红的 metabase 一条外全过。前端相关 24 个文件 296 passed + 选择 / 弹窗 29 passed。
- 全量 vue-tsc：HEAD worktree 基线 1098 条 → 加本 spec 全部 25 个前端文件与 `components.d.ts` 两行后 1098 条；按（文件、错误码、信息）比出的 4 对差异是同一批既有错误（信息里打印的 RenderConfig 类型多了 `c_class_trim_active`），新增 0。行数：`ProcedureTrimming.vue` 4187、`GtAProgramConsole.vue` 1903、`GtWpRenderer.vue` 1509（等于白名单），`check_file_size.py` 通过。
- 仍未做：P3 两项（行数余量、清单管理页）；归档包导出的程序表仍是未投影的原始 JSON（第一轮已说明）。
