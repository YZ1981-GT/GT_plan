# 任务：公式推送附注锁序接入与附注公式可诊断性

- [x] 1. 推送 note 阶段接入章节 advisory 锁序（R1 / D1）
  - [x] 1.1 伴生 `formula_push/note_locks.py`（`note_sections_of` / `acquire_for_rules` / `relock_section`）
    + `_push_workpaper` 进 note 循环前整批取锁；定位查询去 `with_for_update`、命中后 `relock_section`
    补取 advisory 再取行锁；定位后章节消失给中文原因
    （🔴 行数门拦截 engine.py 1117 > 1095 ⇒ 按铁律抽伴生而非抬白名单，抽后 1074 行过；
    顺带删掉只为新函数加的 `Sequence` import）
  - [x] 1.2 守卫 `tests/formula_hub/test_formula_push_note_lock_order.py` 9 例 + 变异 **6/6 全红**
    （去取锁 / 定位查询改回带锁 / 命中后不补锁 / relock 先行锁后 advisory / 收集不过滤 note 阶段 / 空章节号也取锁），
    还原后两文件 sha256 一致
    （🔴 两处判据第一版都错、靠变异抓回：①按字符串位置找 note 循环会命中 CAS 冲突分支那个只 `ctx.skip`
    不写库的循环 ⇒ 改 AST 比 `_push_note` 调用行号、并断言取锁不在任何循环体内；
    ②`relock_section` 里 `acquire_section_locks` 在 `from … import` 行上也出现一次，
    删掉真正调用后 `src.index` 判据仍成立 ⇒ 改 AST 比调用行号）
- [x] 2. 附注公式运行记录逐格失败明细（R2 / D2）
  - [x] 2.1 迁移 `V294__note_formula_run_failed_details.sql` / `R294__rollback_…`（取号按磁盘与共享库
    双现扫 max=293 +1）+ ORM `failed_details: Mapped[dict | None] = mapped_column(JSONB)`
  - [x] 2.2 `execute_with_run` 统计循环顺带收明细：`FAILED_DETAIL_CAP=50` + `_append_failed_item`
    + `failed_details_payload`（`total` 是真实失败数、`listed` 是列出数、不等时标 `truncated`）；
    设计性跳过与 `skipped_manual` 不进；reason 截 300 字；无真失败 ⇒ 列留 NULL 不写空壳
  - [x] 2.3 守卫 `tests/formula_hub/test_note_formula_run_failed_details.py` 13 例 + 变异 **7/7 全红**
    （不写明细 / 设计性跳过也收 / 不标 truncated / total 写成已列出数 / 上限失效 / 无失败写空壳 / reason 不截断），
    还原 sha256 一致
    （🔴 守卫里的 `_collect` 是复刻统计分支，按铁律另加两条防「测拷贝」：AST 钉住生产
    `execute_with_run` 真的赋值 `run.failed_details` 且调了那两个函数；再加一条端到端真调
    `execute_with_run` 断言 partial + 明细内容）
- [x] 3. 真库并发演练与回归
  - [x] 3.1 真库并发演练（重药安徽，`p_deadlock_drill.py`，4 轮）：**对照组 12 次死锁 / 5 张底稿失败
    （partial 3 轮）→ 修复后 0 次死锁 / 0 张失败 / 4 轮全 succeeded**，死锁 SQL 与 12-22 真库那批同型
    （`SELECT disclosure_notes … FOR UPDATE`）
    - 🔴 **演练设计错了两版才立住判据**（note-stale 那轮「对照组打不红 = 没有验收」的教训复现）：
      ①第一版附注侧每章节一个独立 session（commit 即释放）⇒ 一次只持一把锁、**不可能成环**，对照组也 0 死锁；
      ②第二版改单事务但**直调** `execute_note_formulas`，绕开真实入口 `_apply_note_formulas` ⇒ 验不到修复；
      ③第三版走真实入口 + 倒序传 sections 才同时满足「对照组复现」与「验真实路径」
    - 🔴 **演练中发现第五个漏网写路径并一并修掉**（R1.5）：`note_workpaper_pull_service._apply_note_formulas`
      在同一事务里逐章节取锁（`pg_advisory_xact_lock` 事务级、savepoint 回滚不释放 ⇒ 累积持多把），
      顺序 = 入参 `list(by_section)` 的 **dict 插入序不是排序**，与推送排序取锁相反即成环；已改为进循环前
      `acquire_section_locks` 整批取。核查过其余调用方：`draft_refresh_orchestrator` 走 coordinator 且
      `page_keys` 已排序、`disclosure_notes.py:1476` 是单章节端点，均无此问题
    - 🔴 演练中暴露并修掉 R2 的真缺陷：V294 未落库时 `run.failed_details = …` 让 flush 报
      `UndefinedColumnError`、**整节公式执行失败**（真库实测四章节全崩）⇒ 新增 `run_column_available`
      （进程内缓存、查不出按不可用）+ 守卫一例；V294 已手动落共享库（schema_version 记 operator=manual）
  - [x] 3.2 推送复跑：修复后 4 轮全 `succeeded`、`failed_wp=[]`（12-22 那批死锁失败不再出现）
  - [x] 3.3 回归差集：按关键词收全 120 个相关测试文件（手列 9 个里只有 5 个真实存在，判据会漏），
    工作区 2295 passed / **新增红 0**，3 条两侧同红（`k2_canary_pg` / `note_skip_pg` / `owned_keys_baseline`）
    - 🔴 顺带修了一条被我打红的既有用例 `test_push_note_section_dynamic_lookup_unique_hit`：它的 mock 按
      **调用序号**分派，我给定位加了「补锁后重取」多一次往返就错位；改按 SQL 特征分派
      （判反查要看 WHERE 的 `LIKE` —— `sa.select(DisclosureNote)` 的 SELECT 子句含全部列，
      按列名分派会把主查询也判成反查）
- [x] 4. 收口：INDEX / CATALOG / memory 同步，报告写进 `tmp_fm_eval_1222/PUSH_LOCK_REPORT.md`
  - INDEX 活跃表补一行；CATALOG 生成器补 `OVERRIDES`（formula / note / platform）后重生成，`--check` 绿；
    两守卫 27 passed；memory 加一条收口锚点 + 把体检那条标注 A/C 已修、B 已销账
  - 🔴 未提交未推送；与 `real-project-eval-defect-closure` 同批，仍依赖并发会话未提交的
    `resolve_direction_with_project_override(..., standard_name=…)`
  - 🔴 V294 已手动落共享库（`schema_version` operator=manual），本地开发实例要全量重启 start-dev
    才会走迁移器正常记账

## 范围外（体检同批但本 spec 不做，理由见 requirements「不做」）
- B（D5 裸 KeyError `'end'`）：已由 `a88e30fbf`（2026-12-12 22:49）修复 —— `model["subtotal"]["end"]`
  的键其实叫 `current`，侧键写错；失败记录全在修复之前，**销账**
- 39 科零绑定、G~N 真库 0 覆盖、`category` 三值混血（UI 已由 `categoryLabel` 兜住）
