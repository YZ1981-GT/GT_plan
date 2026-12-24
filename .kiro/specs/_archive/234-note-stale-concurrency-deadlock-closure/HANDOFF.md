# 交接：note-stale-concurrency-deadlock-closure 实施（新会话接手）

> 上一会话（上下文 86%）完成三件套立项 + memory 锚点 + INDEX/CATALOG 登记，推送 v1.0.655/656。
> 本会话用户指令「干这个三件套」= 按 tasks.md 波次顺序实施。新会话直接开干，不用复述上下文。

## 立即执行：波次 1（坐实成因，设计前置，不动生产代码）

### 任务 1.1 真库 EXPLAIN 验证 `_ids_locked_in_order` 执行计划
- 目标 SQL 形态（`backend/app/services/stale_state.py` L84-107 `_ids_locked_in_order`）：
  `SELECT id FROM disclosure_notes WHERE project_id=? AND year=? AND is_deleted=false AND note_section IN (...) AND is_stale=true ORDER BY id FOR UPDATE`
- 用真实项目（重药安徽 0ec33ac9 或和平物流 b39809ed，disclosure_notes 行数多的）跑 `EXPLAIN`，**坐实是否 seq scan**。
- 判据：若计划里 LockRows 之下是 Seq Scan（而非 Index Scan using 有序索引），则「ORDER BY id 保证取锁序」假设不成立（Sort 在加锁之后），实际加锁序=堆顺序 ⇒ 环型 1 成立。
- 结论写进 design.md §1.2 补记（append-only，不改原文）。
- 环境：postgres MCP 只读可跑 EXPLAIN；或 python psycopg2 连 127.0.0.1:5432 audit_platform。

### 任务 1.2 双事务复现脚本
- 构造两个并发事务：各自 `clear_note_stale`（或等价批量 UPDATE ... WHERE id IN (子查询 FOR UPDATE)）章节集合**重叠但获取顺序不同**，在真库稳定复现 `DeadlockDetectedError`（ShareLock on transaction 交叉）。
- 用真实项目数据（选 disclosure_notes 行数多、有 stale=true 行的项目）。
- 脚本放 `backend/scripts/diagnose/` 或 tmp（一次性则 tmp_<任务>/，正式守卫资产则 scripts/）。
- 验收：治理前脚本能稳定打红（复现死锁）；治理后（波次 2 完成）同脚本零死锁。
- 注意：复现脚本写库须在**回滚事务**里跑完核验（memory 铁律：共享库演练回滚零残留），或用独立临时表/临时项目，别污染真实数据。

## 波次 2~4 预告（波次 1 坐实后再动，别提前）
- 波次 2 主方案：stale_state mark/clear 入口纳入 advisory 协议（章节排序逐把取 `note_section:{pid}:{year}:{section}` key，ns=0x6E6F7465，与 note_section_write_kernel/note_formula_provenance 同）；`_ids_locked_in_order` 按 1.1 结论处置。
- 波次 3：sync-from-workpaper 端点 DeadlockDetectedError 幂等退避重试。
- 波次 4：回归 + 真库多轮演练死锁 0 + 回写 note-formula-disclosure-chain-closure 任务 2.5 标注 + 提交推送 + INDEX/CATALOG 双守卫全跑。

## 关键事实（design.md §1 已详载，此处摘要）
- 三套锁机制无全局锁序：advisory（note_section: key）/ 单行 FOR UPDATE（wp_disclosure_sync L907）/ 批量 id FOR UPDATE（stale_state）——stale_state 批量行锁在 advisory 协议外。
- 三种成环：批量×批量 / 批量×单行 sync / mark 整项目×clear。
- 既有守卫：`backend/tests/formula_hub/test_note_formula_lock_order.py` 3 例 + `test_stale_state.py`。
- 前端并发模型 noteHeadlessDisclosure.ts CONCURRENCY=4 + 并查集分组（写竞争守卫正确，本 spec 不治前端）。

## 铁律提醒
- 改锁序前必须波次 1 坐实（别凭假设改）；变异验证守卫非恒绿。
- 动 tasks.md 勾选后必须重生成 CATALOG + INDEX/CATALOG 两守卫全跑。
- 提交推送走分离头 worktree + push_version（主树推 dev1.0 被 pre-push 命名门拒）。
- 主树 INDEX.md 有并发会话钩子回写的脏改动（Active 统计行），别混入本批提交。