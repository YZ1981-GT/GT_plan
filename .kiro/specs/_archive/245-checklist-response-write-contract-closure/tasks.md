# Implementation Plan: Checklist 响应写入契约收口

## Overview

目标：把 `checklist_responses` 剩余 41 个漏 `project_id` 的 INSERT 与 7 个幽灵列站点清零，并用真实 PostgreSQL、事务专项与浏览器证据证明修复不是假绿。

## Tasks

- [x] 1. 固定 41 处逐站点清单和修复前红证据。记录文件、函数、入口、载荷列、commit owner；两套扫描器现算口径与数据库真实 schema 对齐。（R1）
  - 2026-12-24：现扫 41 个 INSERT / 39 个函数，41/41 漏 `project_id`；7 个幽灵列站点；35 个生产可达、6 个无当前调用方。真实 PG schema、路由与调用链已逐项核对，详见 requirements/design。

- [x] 2. 新建 service 层 `ChecklistResponseWriter`。按 active working paper 解析权威 project_id；字段白名单与 sentinel；绑定 UTC 时间；新建/更新推进版本；冲突修正项目归属；只 flush。D1 私有 helper 改为兼容包装。（R2、R5）
  - 2026-12-24：新增可复用 scope 与窄业务异常，D1 旧签名内部委派且 `project_id` 仅作 expected 校验；SQLite 契约、D1 既有导入和 project_id 棘轮共 14 passed，diagnostics / Ruff / 行数门 / `git diff --check` 通过。真实 PostgreSQL 按任务 8 留后续验证。

- [x] 3. 迁移 D2/D3/D5/D6 与 C24 共 10 处。逐请求复用 scope；保留 D3/D5/D6 辅助余额 merge；拆除 bulk 调用中的内部 commit，单独 HTTP 端点提交行为不变。（R3、R4）
  - 2026-12-24：目标五模块 AST 现扫 10→0，五个生产文件已无 `INSERT INTO checklist_responses`；D2 披露/逐格/普通导入、D3/D5 审定表与普通导入、D6 普通导入、C24 均统一走共享 writer。
  - 事务结论：D2/D3/D5/D6 主导入与 C24 HTTP 成功恰一次 commit、异常 rollback；D2/D3/D5/D6/C24 bulk 均只调无提交 `_impl`；D2/D3/D5/D6 辅助余额保留手工行并只追加新业务键，写入失败 rollback。
  - 验证：聚焦与相关回归共 115 passed（33+52+1+29）；Ruff、py_compile、路由清单、目标 AST 扫描与 `git diff --check` 全部通过。全局棘轮 BASELINE 按要求未改，留任务 10 统一清零。

- [x] 4. 迁移 H5/H7/J2 共 3 处。J2 `content` 全链改 `remark`；H7 写库异常不再吞掉且由路由统一提交/回滚；核 H5 运行时实际路由。（R3、R4）
  - 2026-12-24：H5 `_save_rows_to_db` 统一走共享 writer；真实 registry 路径为 `/api/h5/{export-template|export-data|import-data}`，前端 JSON/Form 已对齐，三个入口分别执行显式读/写权限校验；导入成功一次 commit，writer/commit 异常 rollback。
  - H7 service 复用单一 writer scope 且不 commit/rollback，零值保持为 `"0"`；导入/导出 openpyxl 与写库异常不再转为空文件或假成功；router 成功 commit，service/commit 异常 rollback 并返回非 200。H7/J2 经真实 `register_workpaper_routers` 注册且保留 `dedicated_wp_gate`。
  - J2 审定表与精算假设一次导入共用一个 writer scope，INSERT/UPDATE/SELECT/export-data 全部使用真实列 `remark`，Excel 对外标题继续兼容 `content`；解析失败 400，writer/数据库/commit 失败安全 500，均 rollback 且不回显原始异常。
  - 验证：聚焦 20 passed；聚焦 + H5 既有鉴权 + 路由可达性/稳定性相关回归共 85 passed。目标 3 个旧裸 INSERT 与 J2 SQL 幽灵列现扫均为 0；Ruff、py_compile、ESLint、前端 `typecheck:region`、`git diff --check` 全部通过。全量 vue-tsc 在 4/8/16 GiB Node 堆上均 OOM，按仓库正式区域诊断工具验证目标文件；全局 BASELINE 按要求留任务 10 统一清零。

- [x] 5. 迁移 L 族 10 处。覆盖 L4 三个 INSERT、两套 L6 实现及其他 L 模块；保持多 sheet 解析、JSON 形态和 service flush/router commit。（R3、R4）
  - 2026-12-24：router L1/L2/L6、service L4×3/L5/L6/L7/L8 共 10 个站点均改走共享 writer；每次导入最多解析一次底稿 scope，L4 三个 item 复用同一 scope。原 item_id、各自 JSON 字段、Excel 解析、数字规范、行数/文件限制和错误文案保持不变；两套 L6 均保留并由生产 callable 实测可达。
  - 事务结论：L4/L5/L6/L7/L8 service 只 flush、不 commit/rollback；L1/L2 与 live L6 成功恰一次 commit，writer/commit 异常 rollback；L4/L5/L7/L8 既有 router 继续持有 commit，service/commit 异常统一 rollback。live L6 修复了原先 flush 后直接返回 200、会话关闭即丢数据的假成功。
  - 验证：任务 5 聚焦 30 passed；相关非环境 L 族回归 238 passed（4 个共享库 namespace 探针另行裁定）；目标 10 处旧裸 INSERT 现扫为 0。Ruff、py_compile、模块导入烟测、目标 diff-check 全部通过。更宽集合 242 passed / 7 skipped / 6 failed：3 条是按本任务边界未修改的任务 10 全局 BASELINE 陈旧，另 3 条是改动前已同样失败的共享库 L5/L6/L7 namespace 数据前置断言。

- [x] 6. 迁移 M 族 8 处。M1/M2/M6 `value→remark` 并同步读路径；M4/M5/M10 删除 `status` SQL；M3/M8 迁移 writer，保持行数组结构。（R3）
  - 2026-12-24：M1/M2/M3/M4/M5/M6/M8/M10 八个真实 Excel 导入分支均改走共享 writer；每个请求用至少两次 upsert 验证只解析一次底稿 scope，service 不 commit/rollback。M1/M2/M6 的 checklist SQL 全链读取 `remark AS value`、写入 `remark`，业务变量与 Excel 字段 `value` 保持；M3/M4/M5/M10 行 JSON 继续存 `conclusion`，M8 继续存 `remark`，M4 嵌套 `check_status` 与 M10 嵌套 `remark` 均保留。
  - 事务与幽灵列：八个 router 成功恰一次 commit；service、模板 ValueError、真实 writer 和 commit 失败均 rollback 后传播，无假成功。目标八文件旧裸 `INSERT INTO checklist_responses` 为 0；M1/M2/M6 的真实列 `value` SQL 为 0；M4/M5/M10 的 `status/evidence` SQL 为 0，导出、汇总与分类读取均只取真实列。任务 10 的全局 baseline 未改。
  - 验证：任务 6 专属 42 passed；writer 聚焦 94 passed；相关 M 族既有回归 569 passed / 1 skipped，另有 1 条与本批无 diff 的预存 M5 注册计数断言（测试仍钉 6 项、现有映射含 M5-6）失败；公式管理子集 392 passed。目标 Ruff、py_compile、16 模块导入烟测、文件行数门和 diff-check 全部通过；旧 `test_m_cycle_export_import_verification` 的 56 条组件映射断言为本批前已存在且不属写入契约。

- [x] 7. 迁移 N/S 族 6 处及 G6/G7 4 处。两套 N3 均修；S 两种导入保持 delete→insert 原子；无现行调用方的 G6/G7 保存方法也使用安全 writer。（R1、R3、R4）
  - 2026-12-24：N3 现行路由与第二套 service、N4 service、N5 路由、S grid/dynamic、G6 main、G7 main/control/measurement 共 10 个站点全部改用共享 writer；两套 N3 生产 callable 均保留并由专项测试实际执行。目标函数内裸 `INSERT INTO checklist_responses` 现扫为 0，全局 BASELINE 未改。
  - 事务与事件：N3/N5/S 现行 router 继续持有 commit；writer、DELETE、逐行写入或 commit 失败均由外层 rollback。S 两分支在分派前只解析一次 scope，前缀 DELETE 与逐行 upsert 使用同一 session，service 全程不 commit。G 四方法只把载荷 `project_id` 当 expected 校验；G7 事件项目取 writer 权威归属，顺序为 upsert 成功后 resolve/publish，数据库失败不发布，事件失败仍返回业务成功并附稳定 warning。
  - 验证：任务 7 聚焦 27 passed；N/shared-writer 相关 177 passed、S 相关 89 passed、G 相关 197 passed，三组共 463 passed。目标 Ruff、py_compile、9 模块导入诊断、文件行数门与 `git diff --check` 均通过；S 既有回归中的 AsyncMock `get_bind` 假替身及过期 flush 源码断言已按真实 writer/统一发布门修正。
  - 后续边界：本任务证明同 session、无内部 commit、外层 rollback 调用与事件顺序；真实 PostgreSQL 的 FK/NOT NULL、冲突版本递增及 DELETE 后部分 INSERT 的物理回滚仍按任务 8/9 在一次性数据库验收，不以 Mock 代替。

- [x] 8. 建通用一次性 PostgreSQL 测试世界与表驱动矩阵。39 个函数全部执行生产 callable，验证首次插入、幂等更新、版本递增、项目隔离、软删/不存在拒绝。（R5、R6）
  - 2026-12-24：新增公共 `checklist_response_pg_world`，只接受 `gt_checklist_writer_<随机>` 数据库，并在每个用例内创建/删除随机 schema；DDL 固定 `checklist_responses` 11 列、3 个 FK、`UNIQUE(wp_id,item_id)`、`content_version`、`item_id VARCHAR(64)`，`working_paper.is_deleted` 与两个项目/三个 active wp/一个 deleted wp 均真实落 PostgreSQL。D1 原私有 256 宽且缺软删列的 world 已改用公共夹具。
  - writer 真 PG 契约覆盖：首次插入 version=1；同键更新 version=2 且 `created_at` 不变、未传字段保留；显式 `None` 清空；历史错 `project_id` 被权威底稿归属修正；同 item 跨同项目不同 wp / 不同项目隔离；软删、缺失与 expected-project mismatch 均拒绝且不新增；独立 observer 在调用方 commit 前不可见，证明 helper 只 flush 不 commit。
  - callable 台账以任务 1 的 39 函数 / 41 站点为独立冻结清单，逐项解析真实模块与 qualname，并绑定可执行 pytest 节点；缺任一函数、节点或 PG case 即红。18 个真 PG 代表 case 直接执行生产 callable，覆盖 D 逐格/整表/辅助 merge、C24、H5/H7/J2、L4 三 sheet、M `remark`/`conclusion`、N3 双实现、S grid/dynamic、G6 与 G7 三类保存；其余 21 个函数由任务 3–7 既有生产 callable 行为节点覆盖，不把 Mock/SQLite 当 PG 写入证据。
  - 一次性库 `gt_checklist_writer_6581a519a946` 中运行任务 2–8 聚焦与 D1 PG 回归：166 passed；Ruff、py_compile、diff-check 通过。finally 执行 `DROP DATABASE ... WITH (FORCE)`，随后查 `pg_database` 该库残留 0；命令与完整输出见 `tmp_checklist_writer/pg_run_evidence.json`。

- [x] 9. 完成专项 PostgreSQL/HTTP 事务测试：D3/D5/D6 merge、L4 三 sheet、S 中途失败回滚、H7 错误传播、bulk all-or-nothing、G7事件边界、双实现/双端点 parity。（R4、R6）
  - 2026-12-24：新增 16 个真 PG 专项 case。D3/D5/D6 各预置 1 条人工行：首次各新增 1 条、重复导入各新增 0 条；人工行首/重导共 6 次原始行 JSON 片段逐字节一致，权威 `project_id` 正确，版本均 1→2→3。三入口另各注入 1 次真实数据库失败，rollback 后 id/时间/version 在内的物理指纹 3/3 恢复、事务审计残留 0。
  - L4 同一 workbook 命中 3 个 item：真实 trigger 在第 3 次写入失败，数据库尝试数 3，路由 rollback 后 3 项残留 0、触发器审计行 0；清除故障点后 3 项提交，审计记录只有 1 个 `txid_current()`，证明同事务。
  - S 的 grid 与 dynamic 均做 DELETE→部分 INSERT 失败：每支预置 2 条旧前缀行，DELETE trigger 各观察到 2 行已删除，首个 INSERT 前再由数据库断言旧 item 已不存在；第 1 条 INSERT 成功、第 2 条被 trigger 拒绝，非事务 sequence 各记录 2 次写尝试。rollback 后两支旧行物理指纹 2/2 恢复、新行均 0；dynamic 正常路径另提交 2 行，`project_id` 与 version=1 正确。
  - H7 走同进程 FastAPI ASGITransport + 真 PG：成功 2 行经新 session 可见；第二请求第 2 行触发数据库失败返回 HTTP 500，数据库尝试 2、两行残留 0、首个成功请求仍保留，未把错误吞成 `imported_count=0`。
  - bulk 以 D→C 失败、C→D 失败两序执行真实 ZIP、`BulkImportService.run`、生产 `import_tab` 与 `SnapshotGuard` 的真实 checklist 快照段：两次 direct import 在外层 commit 前独立 observer 均不可见且 rollback 后为 0；两次首 tab 确实写库、第二 tab 失败后外层 commit，最终 PG 逻辑指纹均恢复。版本 revision/CAS/outbox sidecar 与导入审计日志因不属 checklist 原子性专项而 stub，边界已写入证据 JSON，未把替身当数据库恢复证据。
  - G7 按任务指定两条边界验收：写入成功而 event stub 失败时返回固定 warning，外层 commit 后 1 行可见；真实 trigger 令数据库写失败时 publish 0 次，rollback 后残留 0，先前成功行仍在。
  - 双入口对拍 3 组：N3 router/service 比较两种 item_id（`N3-detail-rows` / `N3-N3-2-rows`）、双方完整载荷及 8 个归一业务字段；L6 两入口同为 `L6-L6-2-rows`，比较双方完整 key 集与 12 个归一字段；H5 legacy 经生产 `import_tab`、注册入口经真实 FastAPI HTTP 200，两边同为 `H5-2-rows`，完整载荷逐字段核对并比较 5 个共享核心字段。3 组数据库 `project_id` 均等于底稿权威项目。
  - 最终证据：一次性库 `gt_checklist_writer_34444ba1e7fe` 中运行任务 9（16 case）+ 任务 8 PG 回归 + D1 PG 回归，41 passed / 17.76s；聚焦非 PG 回归既有 124 passed，本轮重跑其中 96 passed；Ruff、py_compile、diff-check 通过。finally 执行 `DROP DATABASE ... WITH (FORCE)`，随后按精确库名及 `gt_checklist_writer_%` 前缀查询残留均为 0，独立只读复查 `pg_database` 亦为空；逐场景数字、边界与命令见 `tmp_checklist_writer/task9_pg_evidence.json`。本任务未发现需改生产代码的新缺陷；H5 legacy 表头夹具与 PG 守卫跨场景串场两处测试基础设施问题均按真实口径修正，未放宽业务断言。

- [x] 10. 清零守卫。`test_checklist_insert_project_id_ratchet` 的 BASELINE 变空；schema守卫 missing/unknown 均为 0；删除 raw SQL 幽灵列基线；做故障注入证明守卫可打红。（R1、R3、R6）
  - 2026-12-24：`BASELINE` 39 函数 / 41 站点清为 `{}`，生产 AST 复扫为 0；INSERT 列清单扫描 62 个真实站点，missing `project_id`=0、unknown column=0，原 49 / 7 基线和 slack 逻辑全部移除，公开守卫改为严格空集合断言。
  - `checklist_responses.value/content/status/evidence` 四个幽灵列从 raw SQL 基线删除，真实 PG schema 下现算 0；三个守卫文件均补公开断言级故障注入，分别注入漏 `project_id`、unknown `value` 和 raw SQL `checklist_responses.value`，均由 `pytest.raises(AssertionError)` 证明守卫真实打红，不只验证 scanner helper。
  - 聚焦守卫 14 passed；py_compile、Ruff、diff-check 通过。另做生产文件字节级变异：共享 writer 的 INSERT 删 `project_id`、E0 读取改回幽灵列 `value`，两组守卫 2/2 KILLED；finally 逐字节还原，SHA-256 2/2 一致、py_compile 2/2，恢复后相关守卫 12 passed，证据 `tmp_checklist_writer/task10_guard_mutation.json`。完整 raw SQL 模块另有两组范围外既存红：`tb_balance.aux_* / audited_amount` 四个旧基线已陈旧，以及 `sqlite_master` / `{table_name}` 被幽灵表扫描器判新增；本任务未把它们混入 checklist 基线，也未擅自改其他并发会话的范围。

- [x] 11. 运行受影响后端回归、诊断、行数门和基线差集。失败必须定位根因，不得放宽断言、跳过用例或换参数绕开。（R6）
  - 2026-12-24：以 `653b4bcb697f9fdf60e9edad3f763e20244b3bbd` 创建并锁定 detached HEAD worktree；D/C、H/J、L、M、N/S/G、bulk/路由/鉴权/守卫六组在两树使用相同文件与 `-m "not pg_only" -k "not managed_namespace_is_clean" -q --tb=short`，并显式指向不存在的 PG 库。候选合计 1275 passed / 18 skipped / 72 failed，HEAD 1262 passed / 18 skipped / 84 failed；六组 `candidate-minus-HEAD` 均为 0，候选失败节点全部在 HEAD 同节点失败。
  - raw SQL 四个完整模块在共享库只读运行：候选 16 passed / 2 范围外红，HEAD 14 passed / 同 2 红；本 spec 的 ghost 列零基线与故障注入节点均绿。`managed_namespace_is_clean` 单列只读探针两树同为 1 passed / 3 共享数据前置红，差集 0。
  - 候选新增 task2–7 非 PG 测试 141 passed；task8/task9 + D1 在一次性库 41 passed；HEAD D1 在另一独立一次性库 2 passed。两库均 `DROP DATABASE ... WITH (FORCE)`，精确库名与 `gt_checklist_writer_%` 前缀残留均 0，未写共享业务库。
  - 本 spec 55 个生产文件与 21 个新增/修改测试文件行数门均通过，未抬 whitelist；Ruff F401/F811/F821/F841、py_compile、scoped/global `git diff --check` 均 rc=0，getDiagnostics 76 文件 0 诊断。任务 11 未改生产代码或测试夹具；完整分组节点、差集、环境归因与命令证据见 `tmp_checklist_writer/TASK11_REPORT.md` 及同目录 `task11_*.{txt,json}`。
  - 本会话的 `tmp_checklist_writer/baseline_wt` 已解锁并经 `git worktree remove` / `prune` 正常清理；并发会话随后创建并锁定的 `tmp_checklist_writer/head_wt` 不属于本会话，已原样保留。

- [x] 12. 无头浏览器验证 H5、bulk ZIP、G7、legacy Form代表入口。上传后刷新回读，控制台/失败请求 0，测试数据清理或事务回滚。（R5、R6）
  - 2026-12-24：四川物流真实项目完成 H5、M10、G7、bulk 四场景。H5/M10/G7 均经 UI 写入、reload、DOM+存储双读回；bulk 经列表 UI 导出 D 循环包、DryRun、异步正式导入终态、D3-2 双读回及正常 rollback。聚合观测四场景业务步骤全绿，console/page/非生命周期失败请求/HTTP 错误均为 0。
  - 浏览器实走修复三项真缺陷：M10 裸 `<template>` 导致整页空白；M10 后端导入的 conclusion/snake_case 行无法在前端回显；bulk import preflight 错把 sheet_code 当页面绑定键，合法 D3-1/D3-2 恒 404。均补防御测试；前端 108 passed / 1 todo，后端 29 passed，Ruff/py_compile/ESLint(0 error)/分文件 typecheck-region/行数门/diagnostics/diff-check 通过。
  - 数据恢复：主四底稿 checklist/业务 SHA 与备份逐字一致，D3-1/D3-2 子底稿恢复为 0 行；nonce=0、活动锁=0、其他用户锁未变化。仅清本次 18 个客户端锁；保留 audit 2、platform job 2、content version 4、workpaper snapshot 8。证据 `tmp_checklist_writer/task12/TASK12_BROWSER_REPORT.md`。
  - 并发 spec 的未提交 bulk 语义哈希改动造成原始导出 manifest 与 raw SHA 暂不一致；按并发隔离未覆盖其生产文件，任务 12 变造包重算保留条目 raw SHA 并在报告中单独披露。

- [x] 13. 更新 INDEX/CATALOG/memory 与证据摘要，现扫 41→0、7→0、任务全完成；列出不在本批处理的 CAS token统一与死代码删除边界。（R1–R6）
  - 2026-12-24：最终现扫复用三套严格守卫自身口径——历史漏 `project_id` 41→0；真实 INSERT 站点 62，missing `project_id`=0、unknown column=0；`checklist_responses.value/content/status/evidence` 历史 7 站点→当前命中键 0、基线命中 0。守卫 10 passed，证据 `tmp_checklist_writer/task13/final_scan.json`。
  - 文档已收口：INDEX 新增本 spec 13/13 活跃行，CATALOG 重生成，memory 只留一句锚点；任务 12 浏览器与恢复证据见 `tmp_checklist_writer/task12/TASK12_BROWSER_REPORT.md`。最终 INDEX/CATALOG/现扫守卫 37 passed，`build_spec_catalog.py --check` 无漂移，memory 186 行，diagnostics 与 scoped `git diff --check` 均通过。
  - 明确不在本批：①普通导入保持既有 LWW，严格 CAS 继续由 `WorkpaperMutationAdapter` / 已迁调用方负责，不统一全平台 CAS token；②G6/G7/L6/N3 的无现行调用方或重复入口只改成安全 writer，未做死代码删除，删除须独立裁决调用面与兼容期。

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1", "2"]},
    {"id": 1, "tasks": ["3", "4", "5", "6", "7"]},
    {"id": 2, "tasks": ["8", "9"]},
    {"id": 3, "tasks": ["10", "11"]},
    {"id": 4, "tasks": ["12"]},
    {"id": 5, "tasks": ["13"]}
  ]
}
```

## Completion rule

任务只有在生产代码、对应测试和验证证据均存在时才能勾选。真 PG 或浏览器条件暂不可用时保持 `[ ]`，不得用 SQLite/Mock 替代后假标完成。
