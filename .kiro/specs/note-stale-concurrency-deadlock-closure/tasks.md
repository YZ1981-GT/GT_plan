# 附注 stale 并发死锁根除 — 任务

> 依据 requirements R1~R5 与 design §2。铁律：任务完成须有实际代码+测试证据；R1 不坐实不动 R2 代码。

## 波次 1：坐实成因（R1，设计前置）

- [x] 1.1 真库 EXPLAIN 验证 `_ids_locked_in_order` 子查询执行计划（是否 seq scan），结论写 design §1.2 补记
- [x] 1.2 双事务复现脚本：两个并发事务批量 clear 重叠章节集合，真库稳定复现 ShareLock 死锁；脚本入测试资产（隔离库或真库 savepoint），治理前打红（有死锁）

## 波次 2：全局锁序统一（R2，主方案）

- [x] 2.1 stale_state mark/clear 入口纳入 advisory 协议：章节排序逐把取 `note_section:` key advisory 锁后再行更新；docstring 假前提修正
- [x] 2.2 `_ids_locked_in_order` 按 1.1 结论处置（简化去 FOR UPDATE / 或保留+计划守卫）——按 1.1 结论**保留现状不改 SQL**，补计划守卫 `test_stale_lock_plan_guard.py`（真库 EXPLAIN 钉 `LockRows` 之下 `Sort(Key: id)` 且为首节点）+ `test_stale_lock_plan_guard_synthetic.py`（5 条合成计划覆盖真库造不出的分支：无 LockRows / 无 Sort / Sort Key 非 id / Sort 非首节点 / 正向）；6/6 变异打红，还原 sha256 一致、还原后 10 例全绿。🔴 第一版守卫按「直接子节点类型」分类被变异证伪恒绿（M2/M3 打不红）——真实计划里 LockRows 直接子节点恒为 Sort，退化只表现为「首节点不是 Sort」或「Sort Key 不含 id」，故收紧为整棵子树双判据。证据 `tmp_note_stale_deadlock/_mutation_selfproof.txt` / `_probe_plan_nodes.txt`
- [x] 2.3 sync_from_workpaper / sync_from_html 事务内 advisory 获取与批量 clear 锁序一致化——抽共享模块 `services/disclosure/note_section_lock_order.py`（`acquire_section_locks` + ns 常量 + 方言判定，避免 stale_state ↔ write_kernel 循环 import），stale_state 改为委托它（消除双份实现）；接入三条写路径：`sync_from_workpaper` 在 `with_for_update()` 之前、`WpDisclosureSyncService.sync_from_html` 在 `_get_note` 之前、`run_sync_batch_from_workpaper` **进循环前整批**排序取锁（否则取锁序退化成 items 顺序 ⇒ 批量×批量成环）。🔴 实踩：首次用 fsWrite 整体重写 `wp_disclosure_sync_batch.py` 丢了 `db.commit()`/`success`/`sections_synced`/row_scope 明细报错等既有语义，`git diff` 核对发现后 `git checkout --` 回滚改最小插入补丁（+18/-2，既有逻辑零改动）——**大文件改动一律先 diff 核对再定，别整体重写**
- [x] 2.4 守卫扩展：`test_note_stale_lock_order_guard.py` 9 例 AST 结构性判据（mark/clear 取锁在行更新之前、整项目 mark 先查章节集合再取锁、锁序模块必须 `sorted`、ns 与 write_kernel 同值、sync/html/批量三条路径接线且批量在循环前、禁绕过 stale_state 的裸 `update(DisclosureNote).values(is_stale=...)`）；9/9 变异全打红（V1a/V1b/V2/V3/V4/V5/V6/V7/V8），还原 sha256 一致、还原后 9 例绿。🔴 三个真实守卫缺陷被变异抓出并修：①判据 4 把 `values` 当关键字参数找，实测 AST 里 `values` 是**方法名**（`Attribute.attr`）、`is_stale` 才是它的 keyword ②链式调用 `db.execute(sa.update(X).where(...).values(...))` 沿 `.func` 上溯方向错（上溯到 `db.execute` 层两个特征都判不到），改为子树扫描 ③V1 变异锚点只删 else 分支是等价变异体（mark 有两处取锁），改为删全部取锁。证据 `tmp_note_stale_deadlock/_mutation_lock_order.txt`

## 波次 3：兜底与（条件）项目级串行（R4 / R3）

- [x] 3.1 sync-from-workpaper 端点 DeadlockDetectedError 有限退避重试（幂等重放，参数进配置，超限如实失败）+ 测试——新增 `services/disclosure/note_sync_deadlock_retry.py`（`is_deadlock_error` 沿 `sqlstate`/`DBAPIError.orig`/文本三形态判 40P01；`run_with_deadlock_retry` 指数退避带抖动、上限封顶；**只重试死锁**，业务性异常一次抛出）+ 两个端点（单章节 / 批量）服务调用各包一层（+30/-20 纯包装）+ 配置四项 `NOTE_SYNC_DEADLOCK_*`（照 `LEDGER_IMPORT_OUTBOX_*` 命名惯例）+ 守卫 6 例（重试到成功 / 非死锁不重试 / 超限抛原异常 / 开关关闭不重试 / 退避封顶 / 三形态识别含反例）。回归：sync 域 + stale 域 + 锁序/计划守卫 **162 passed / 9 skipped**
- [x] 3.2 仅当波次 2 后复现脚本仍出环：加 `note_stale:{pid}:{year}` 项目级 advisory 串行锁（R3）；否则 YAGNI 不做并记录裁决——**裁决：YAGNI 不做**。判据：原复现脚本三组合全是裸 SQL 双事务、不经服务入口 ⇒ advisory 对它天然无作用，组合 B 恒红属预期、不能当「治理后仍出环」的证据。为此新增 `test_note_stale_advisory_serialization.py` 在协议内造**能真实成环**的场景（批量 id 升序 × 逐行 id 降序 = design §1.3 环型 2）：协议内 0 死锁 × 10 轮 × 3 次重跑全绿，裸 SQL 对照组同场景**能**复现死锁（证明场景有效、前一条非假绿）⇒ advisory 覆盖足够，R3 项目级串行锁属过度设计。🔴 实踩：第一版场景用「批量 × 批量」，对照组也是 0 死锁——两者都走 `ORDER BY id FOR UPDATE` 取锁序相同本就成不了环（环型 1 已被 R1.1 EXPLAIN 推翻），差点用假绿场景得出「advisory 足够」的错误裁决；**对照组打不红的验收用例等于没有验收**

## 波次 4：验证与收口（R5）

- [x] 4.1 回归：note_formula 锁序守卫 3 例 + stale_state 测试 + sync 域测试全绿；变异验证——`backend/tests/formula_writer_ownership/` 全目录 + 8 个 sync 域文件合跑 **225 passed / 0 failed**（PG 连接下）。顺带修掉一处永久红：`test_note_stale_deadlock_repro.py::test_combo_B_repro_deadlock` 原断言 `deadlock_trials > 0 ⇒ pytest.fail` 把「治理前打红」写成了恒红（裸 SQL 不经 advisory，死锁照常出现），已改为「场景有效性探针」语义（只钉脚本能跑完 + 无意外异常），治理验收移交 3.2 的协议内用例
- [x] 4.2 真库多轮演练：重药安徽 + 和平物流一键刷新各 ≥3 轮死锁计数 0——两项目各 3 轮全部 `succeeded`（重药安徽 8.3~8.6s / 和平物流 4.1~4.2s），`pg_stat_database.deadlocks` 增量**每轮均为 0**（演练前后总数恒 264），对比基线 2~3 次/单轮 ⇒ 死锁归零。脚本 `tmp_note_stale_deadlock/_drill_refresh2.py`（结果 `_drill_refresh_anhui.json` / `_drill_refresh_wuliu.json`）。🔴 实踩两条：①项目名 LIKE 用「重药安徽」匹配不到真名「重药控股安徽有限公司_2025」⇒ 只跑了和平物流，项目 id 应直接给死 ②轮询走 HTTP `/api/platform-jobs/{id}` 读不到 status（端点/结构不对）⇒ status 恒 null 每轮白等 300s，实际刷新早已 succeeded；**改查 `platform_jobs` 表**（memory 既有铁律，第一次没照办）
- [x] 4.3 note-formula-disclosure-chain-closure 任务 2.5 标注更新（指向本 spec 收口）+ 提交推送 + INDEX/CATALOG 双守卫全跑——2.5 状态 `[ ]*`→`[x]` + 末尾 append-only 收口标注（原文按铁律不回改）+ 文末「剩余 2 个」改「剩余 1 个」；CATALOG 重生成（859 spec / 活跃 5 / 归档 854）；INDEX 统计行 Active 4→5 经 `backend/scripts/check/fix_spec_index_archive_paths.py --apply` 对齐（并发钩子曾回写成 4）；**INDEX + CATALOG 双守卫 27 passed**
## 复盘四修（2026-12-21，收口后；随 v1.0.659 推送 dev1.0）

收口推送（d367e7e09 / v1.0.657）之后复盘查出四项问题并全部修复（append-only 记录，不改已勾任务行）。

1. 🔴 **真缺陷：死锁重试前未把 session 拉回干净事务 ⇒ R4 兜底在单章节路径下等于没生效**
   - 问题：`run_with_deadlock_retry` 重试前未 rollback ⇒ PG 判死锁后事务进入 aborted 态，后续查询报 25P02 `InFailedSQLTransactionError`；单章节路径服务层无 rollback ⇒ 被判死锁的一侧再查必撞该错（非死锁 ⇒ `is_deadlock_error` 判 False ⇒ 不再重试 ⇒ 直接 500）。
   - 修法：重试前 `await db.rollback()`（新增 `_reset_session_for_retry`，rollback 失败只记日志不阻断重试）。
   - 变异自证：探针 `tmp_note_stale_fix/_probe_retry3_out.txt`——被判死锁一侧不 rollback 直接再查得 InFailedSQLTransactionError，rollback 后正常。

2. **`is_deadlock_error` 中文分支过宽**
   - 问题：`"死锁" in text` 分支误伤面大——仓库大量 docstring / 业务异常文案含「死锁」二字 ⇒ 业务异常被误判成死锁、白重试三次。
   - 修法：删中文分支，只认 PG/asyncpg 实际英文文案 `deadlock detected`（及 40P01 sqlstate）。
   - 变异自证：守卫补的两条反例（业务异常含「死锁」字样不重试）打红能力验证通过，见第 3 条。

3. **守卫缺活体验收（缺口 1 能溜过的根因）**
   - 问题：原 6 例全用假异常对象，验不到「真 session aborted 态拉回」这条真实路径 ⇒ 缺口 1 修没修守卫都绿。
   - 修法：补 4 例——真 PG session 人为制造 aborted 态后被拉回可用、端到端「假死锁 + 真 session 重放成功」、以及缺口 2 的两条反例。
   - 变异自证：还原缺口 1 的修复（去掉 rollback）后活体用例打红，恢复后绿。

4. **消隐式契约：session 探测靠 lambda 闭包，路由改形即静默失效**
   - 问题：`_find_session` 靠 lambda 闭包探测 session，路由改成偏函数/装饰器形态即静默失效且无守卫打红。
   - 修法：`run_with_deadlock_retry` 增可选 `db=` 参数、路由两处调用显式传 `db=db`（探测降级为兼容兜底）+ 新增 AST 守卫钉住两处调用必带 `db=` 实参（含 label 集合断言，防调用被删后守卫静默放行）。
   - 变异自证：删掉路由调用里的 `db=` 实参后 AST 守卫打红。

**验证结果**：PG 连接下 `backend/tests/formula_writer_ownership/` **103 passed / 0 failed**；不带 DATABASE_URL 时 90 passed / 13 skipped（skip 全是 pg_only 正常跳过）。

**本 spec 沉淀的教训四条**：
1. 「子查询 FOR UPDATE 保证锁序」类注释性假设必须真库 EXPLAIN 坐实——本 spec 立项的因果假设（id 序不成立）本身即反例，R1.1 实测推翻。
2. 对照组打不红的验收用例等于没有验收——3.2 第一版「批量×批量」场景双方同 id 序本不成环，差点假绿裁决。
3. 大文件改动先 git diff 核对再定、禁整体重写——批量同步服务曾被 fsWrite 整体重写丢 commit/报错语义，diff 核对后发现回滚改最小插入补丁。
4. 复盘时推测也会被探针推翻——曾误判「死锁必污染我方 session」，实测环中只有一方被 abort；推测判问题必须探针坐实再改码。