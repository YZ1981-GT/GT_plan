# 附注 stale 并发死锁根除 — 设计

## §1 事实清单（context-gatherer 调查，2026-12-21）

### 1.1 三套锁机制并存、无全局锁序

| 机制 | 位置 | 锁什么 | 取锁顺序保证 |
|---|---|---|---|
| advisory（`note_section:` key，ns=0x6E6F7465） | `note_formula_provenance._advisory_lock` / `note_section_write_kernel` | 同章节公式执行/内核写互斥 | 有（单 key，事务级） |
| 单行 FOR UPDATE | `wp_disclosure_sync_service` L907-915 | 当前同步的 1 个章节行 | 有（单行） |
| 批量 id FOR UPDATE | `stale_state._ids_locked_in_order` | mark/clear 的章节行集合 | **假设按 id 序——不成立（见 1.2）** |

advisory 协议只覆盖「同章节写」互斥；stale_state 的批量行锁**不取任何 advisory 锁**——这是协议外大户。

> **⚠️ 实施后更新（2026-12-21 复盘，spec 已 11/11 收口 d367e7e09 / v1.0.657 → dev1.0）**
>
> 上表与其后一句是**立项时快照**，已被本 spec 自己的实施推翻/落地，以 **§1.2 R1.1 补记 + tasks.md 波次 2 备注**为准：
>
> 1. 表格第 3 行「批量 id FOR UPDATE … 取锁顺序保证：假设按 id 序——不成立」**是错的**——R1.1 真库 EXPLAIN 实测 id 序**成立**（LockRows 坐 Sort(Key:id) 之上、走 `uq_disclosure_notes_project_year_section` 索引非 seq scan，计划退化形态亦不变），详见同文件 §1.2「R1.1 补记」。死锁真凶不是批量内部乱序，而是环型 2（批量 id 序事务 × 单行 sync 长事务交错）+ 环型 3。
> 2. 「协议外大户」与「单行 FOR UPDATE 无 advisory」已不成立——R2.1/R2.3 后 stale mark/clear 与 `sync_from_workpaper` / `sync_from_html` / 批量编排（`run_sync_batch_from_workpaper` **进循环前整批**取锁，否则锁序退化成 items 序）全部经共享模块 `backend/app/services/disclosure/note_section_lock_order.py` 纳入同一 advisory 锁序（ns 0x6E6F7465、key 形态同 `note_section_write_kernel`）。

### 1.2 `_ids_locked_in_order` 的假前提（核心发现）

`stale_state.py` L84-107 docstring 声称「带锁定子句的子查询按 id 顺序取锁」。**PG 里不成立**：`SELECT ... ORDER BY id FOR UPDATE` 的行锁在扫描阶段逐元组获取；除非计划走有序索引扫描，Sort 节点在 LockRows 之上/扫描按堆顺序 ⇒ 实际加锁顺序=扫描/堆顺序，不保证 id 序。disclosure_notes 按 project/year/section 过滤行数少，优化器很可能选 seq scan ⇒ 批量 clear 的加锁顺序是任意堆顺序。**待 R1.1 真库 EXPLAIN 坐实**（这是设计阶段唯一未核实的前提）。

#### R1.1 补记（2026-12-21/22）：真库 EXPLAIN 实测——id 序假设成立，§1.2 两处怀疑被推翻

探针：`tmp_note_stale_deadlock/_probe_explain.py` / `_probe_explain2.py`（结果 `_explain_results.txt` / `_explain_results2.txt`）。库=共享 audit_platform，项目=重药安徽 0ec33ac9（2025，166 章节；全表 3227 行），普通 EXPLAIN 只读零加锁。

**实测计划关键行**（真实外层 `UPDATE … WHERE id IN (SELECT … ORDER BY id FOR UPDATE)`，mark 形态）：

```
Update on disclosure_notes
  ->  Nested Loop
        ->  HashAggregate (Group Key: ANY_subquery.id)   ← 阻塞聚合：子查询全部执行完才向上供行
              ->  Subquery Scan on "ANY_subquery"          ← 子查询未被展开（docstring 此半句成立）
                    ->  LockRows
                          ->  Sort (Sort Key: id)          ← Sort 在 LockRows 之下，不是之上
                                ->  Bitmap Heap Scan       ← 非 Seq Scan
                                      -> Bitmap Index Scan on uq_disclosure_notes_project_year_section
```

clear 形态（20 个真实章节 IN + is_stale）同构；`enable_bitmapscan=off` 退化形态走 `uq_…` 索引扫描 + Sort(id) + LockRows，形态不变。

**结论（逐条对 §1.2）**：
1. **不是 seq scan**——过滤条件命中 `uq_disclosure_notes_project_year_section`（project_id, year, note_section）走 Bitmap/普通 Index Scan；即使计划退化（关 bitmap）也走索引而非 Seq Scan。§1.2「优化器很可能选 seq scan」不成立。
2. **id 序假设成立**——PG 把 LockRows 放在 Sort **之上**（设计原文「Sort 在 LockRows 之上」写反了）；行按 id 排序后逐元组过 LockRows ⇒ 实际加锁顺序 = id 序。且该性质对计划形态稳健：只要 ORDER BY id 存在，任何基扫描（含 PK 索引免排序）喂给 LockRows 的都是 id 有序流。**§1.2「批量 clear 加锁顺序=任意堆顺序」的核心怀疑被推翻。**
3. 外层 HashAggregate 是阻塞节点：子查询（含全部行锁）完整执行后 UPDATE 才开始更新，且更新的行本事务已持有锁，不会再取锁 ⇒ 整条语句的取锁次序就是子查询 LockRows 的 id 序，无二次乱序。

**对死锁归因的修正**：批量×批量（环型 1）在 id 序保证下**不应成环**——两个批量事务按同一 id 序取锁。已观测的 ShareLock 交叉（八、6/八、16）更可能来自环型 2/3：单行 FOR UPDATE 的 sync 长事务与批量事务持有集相交且获取时机交错，或 mark（整项目子集）与 clear（章节子集）在**行锁之外**还有元组级等待（UPDATE 自身对目标行的 xmax 等待）。R1.2 双事务复现脚本应把「批量×批量」列为预期**不复现**的对照组，重点复现「批量×单行 sync」与「mark×clear」。

**对 D4（任务 2.2）的建议**：走 design §2 D4 第二分支的加强版——**保留 `_ids_locked_in_order` 现状（id 序实测成立），不改 SQL**；但补一条守卫钉住该计划依赖（对真实形态 SQL 跑 EXPLAIN，断言 LockRows 之下存在按 id 的 Sort 或走 PK 有序索引；计划退化如出现 LockRows 直接坐在无序扫描上即红）。D1 的 advisory 串行化仍然值得做——它统一的是**跨机制**（批量 vs 单行 sync vs mark/clear 交错）的锁序，而非批量内部的扫描序。

### 1.3 死锁成因链（ShareLock on transaction 交叉）

`ShareLock on transaction` = 进程 A 要更新的行元组 xmax 指向未提交事务 B，A 等 B 结束。可成环组合：

- **环型 1（批量 × 批量）**：事务 A=final refill `_finalize_refill_report`（note_wp_mapping_service L110-160）批量清 {S1..S30}（任意堆序）；事务 B=另一入口（refresh-from-workpapers/报表同步/mark）批量清重叠集合但堆序不同 ⇒ 互等。日志「八、6/八、16 ShareLock 交叉」吻合（空章节也触发=两个批量语句互等，非业务数据）。
- **环型 2（批量 × 单行 sync）**：sync 事务先 `SELECT FOR UPDATE` 锁章节行（L913），同一长事务里跑自己的 clear 子查询；批量事务在任意堆序下先锁了 B 后续要等的行 ⇒ 持有集/等待集相交且顺序不一致即成环。sync 事务从锁到 commit 夹审计/SSE，持有时间长放大窗口。
- **环型 3（mark × clear）**：调整审批 5 处理器并发 `mark_note_stale(sections=None)`（整项目）与 headless 批量 clear 同项目并发——`_ids_locked_in_order` 是它的历史修复，但 id 序保证不可靠 ⇒ 只降频未根除。

### 1.4 前端并发模型与后端事务对应

`noteHeadlessDisclosure.ts`：CONCURRENCY=4 + 并查集分组（共享 section 的 provider 归组、组内串行）。每 provider 一条 `sync-from-workpaper` = 后端一个独立事务。78 provider 约 59 有数据 ⇒ 一次 refresh_notes 最多 59 个事务串行化到 4 并发。后端另有 `MAX_CONCURRENT_RUNS=4`（渲染子进程）+ `JOB_CONCURRENCY=4`（项目 worker）⇒ 极端 4 项目 × 4 渲染 × 4 组并发事务流。并查集消除同组写竞争，但**不消除不同组事务间行锁死锁**。

### 1.5 既有守卫覆盖

`test_note_formula_lock_order.py` 3 例（执行器 advisory 复用 kernel 命名空间 / generator 读章节禁 FOR UPDATE / kernel advisory 先行）+ `test_stale_state.py`（SQL 形态）。**缺口**：无守卫钉 stale_state 批量锁的锁序真实性、无 sync 事务长度守卫。

## §2 方案

### D1 主方案：stale 写全局 advisory 锁序（R2）

mark/clear 入口改为：
1. 取章节集合，**按章节字符串排序**；
2. 逐把 `pg_advisory_xact_lock(ns, hashtext("note_section:{pid}:{year}:{section}"))`（全局排序获取 ⇒ 无环）；
3. 再执行行更新（此时单章节 advisory 已持有，批量 FOR UPDATE 的堆序问题被 advisory 串行化掩盖——同章节不会有两个事务同时走到行锁）。

与既有执行器/kernel 同 key 同命名空间 ⇒ 全平台附注写者一把锁序。代价：批量 clear 多取 N 把 advisory 锁（事务级、无死锁检测、排序获取即安全）。

### D2 备选/叠加：项目级 stale 串行锁（R3）

若 D1 后仍有环（mark 整项目锁集与 clear 章节集在 advisory 获取顺序上仍可能交错），批量 stale 写前取 `note_stale:{pid}:{year}` 粗粒度 advisory 锁。stale 清理频次低，项目级串行代价小。**按 R1 结论决定是否需要**——D1 若已根除则不做（YAGNI）。

### D3 兜底重试（R4）

sync-from-workpaper 端点对 DeadlockDetectedError 有限退避重试（幂等：sync 是覆盖写，重放安全）。离屏 provider 侧已有失败回报，不重复重试。参数进配置。

### D4 `_ids_locked_in_order` 处置（R2.2）

按 R1.1 EXPLAIN 结论：
- 若确为 seq scan 任意堆序 ⇒ D1 的 advisory 串行化已掩盖堆序问题，`_ids_locked_in_order` 可简化为普通 IN 子查询（去掉 FOR UPDATE，锁由 advisory 保证），并删除 docstring 的假前提；
- 若计划实际走有序索引（id 序成立）⇒ 保留现状但补守卫钉住计划依赖（加 index hint 或注释警告）。

## §3 不做（非目标）

- 不改前端并发度/分组（写竞争守卫正确）。
- 不动执行器既有 advisory 协议。
- 不改 stale 语义。

## §4 风险

- advisory 锁事务级：批量 clear 持锁到 commit，若 commit 延迟会延长其它同章节写等待——但 stale 清理事务短（无重计算），可接受。
- D3 重试掩盖真缺陷：重试只针对 DeadlockDetectedError 且限次，超限如实失败。