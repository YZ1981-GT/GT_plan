# 账套大表索引冗余压测报告（2026-12-02）

> 结论先行（2026-12-02 复盘后修订）：**两条 plain 索引可以删除，不丢任何查询能力；查询速度没有可测出的变化，
> 收益是磁盘（3169 MB）和导入写入（实测 COPY 快约 13%）**。初版写的「删后查询更快」不成立，见 §3 勘误。
> 「导入前删索引、导完重建」在本库**更慢**（表不分区、所有项目共用一张表），见附录复测。
> 守卫：`backend/tests/test_ledger_index_redundancy_guard.py`（8 例，钉住冗余对与「前提仍成立」）。

## 1. 问题

`tb_ledger` / `tb_aux_ledger` 上存在两代「窗口」部分索引，**列定义逐字符相同**，只差 `INCLUDE`：

| 表 | 索引 | 定义 | 大小 | 来源 |
| --- | --- | --- | --- | --- |
| `tb_ledger` | `idx_tb_ledger_active_window` | `(project,year,dataset,account,date,no,id) WHERE is_deleted=false` | 884 MB | **V222** |
| `tb_ledger` | `idx_tb_ledger_active_window_cover` | 同上 + `INCLUDE (debit,credit)` | 920 MB | **V283** |
| `tb_aux_ledger` | `idx_tb_aux_ledger_active_window` | `(+aux_type,aux_code)` | **2285 MB** | **V222** |
| `tb_aux_ledger` | `idx_tb_aux_ledger_active_window_cover` | 同上 + `INCLUDE (debit,credit)` | **2339 MB** | **V283** |

cover 是 plain 的**严格超集**（能承接 plain 的全部查询，另加 index-only scan）⇒ plain 纯冗余。
两表合计冗余 **3169 MB**，且 1831 万行的 `tb_aux_ledger` 每插一行要多维护一条索引。

**关键事实**：这 4 条索引**都只在迁移 SQL 里定义，ORM 完全不知道**（`TbLedger.__table__.indexes` 里没有）。
原因：部分索引 + `INCLUDE` + `text_pattern_ops` 不便用 ORM `Index()` 表达；V222 还把它们放在 `DO` 块的字符串里动态 `EXECUTE`。
⇒ 任何以 ORM 为入口的检查都会得到「索引不存在」的**假结论**。

## 2. 压测方法（零数据风险）

用 **回滚事务内 DROP** 模拟删除：PG 的索引 DDL 是事务性的，`BEGIN; DROP INDEX; ANALYZE; EXPLAIN ANALYZE; ROLLBACK` 后索引完整恢复。
比 hypopg 更贴近真实（真删真规划），且不需要额外扩展。

- 目标数据：`tb_ledger` 最大数据集（`account_code='2221.01.21'`，545,582 行）
- `tb_aux_ledger` 最大辅助维度（`aux_type='成本中心'`，545,582 行）
- 探针脚本按仓库规约放 `tmp_<任务>/`，跑完即删

## 3. 结果：删 plain 不丢能力，查询速度无可测变化

### 初版计时（每种查询删前、删后各跑一次）

| 表 | 查询 | 删前 | 删后 |
| --- | --- | --- | --- |
| `tb_ledger` | 窗口查询（LIMIT 200） | 2.2 ms | 1.4 ms |
| `tb_ledger` | 锚点聚合（SUM 游标前） | 35.2 ms | 32.5 ms |
| `tb_aux_ledger` | 窗口查询（按科目+aux_type） | 118.0 ms | 94.4 ms |
| `tb_aux_ledger` | 锚点聚合 | 61.9 ms | 61.0 ms |
| `tb_aux_ledger` | 浏览模式（无科目） | 4.1 ms | 1.0 ms |

### 🔴 勘误（2026-12-02 复盘）

1. **这些差异是测量顺序造成的，不是删索引的效果。** 浏览模式走的是 `idx_tb_aux_ledger_active_browse`，
   删不删 plain 窗口索引都不影响它的计划，却「快了 75.5%」。同一组测量里，计划不变的查询也能快 75%，
   说明「删前」那一次是冷缓存、「删后」是热缓存。初版据此写的「删后更快」「规划开销下降」都不成立。
2. **「plain 从未被优化器选中」不成立。** 真表 EXPLAIN（两条索引并存）：

   | 查询形态（陕西华氏 2025，253 万行数据集） | 优化器选的索引 |
   | --- | --- |
   | 精确科目翻页，取 200 行（大科目，要回表取摘要） | **`idx_tb_ledger_active_window`（plain）** |
   | 精确科目翻页（小科目） | `..._window_cover` |
   | 锚点汇总（大 / 小科目） | `..._window_cover`（index-only） |
   | 科目前缀翻页（`LIKE '1002%'`） | `idx_tb_ledger_active_browse` |

   `pg_stat_user_indexes` 也对得上：plain `idx_scan` 1953 次，cover 9 次。大科目翻页要回表，
   两条索引键序相同，优化器挑小的（plain 884 MB，cover 920 MB）。

**正确的结论**：两条索引键序逐列相同，cover 多带两列，任何能用 plain 的计划都能改用 cover，
所以删 plain **不丢能力**；唯一会换索引的形态是「大科目翻页」，代价差在索引大小的 4% 以内。
是否删除仍交 DBA 决定（见 §4），本文不再以「更快」作为理由。

## 4. 结论与处置

| 索引 | 判定 | 依据 |
| --- | --- | --- |
| `idx_tb_ledger_active_window` | **可删（884 MB）** | cover 键序相同、列是超集；大科目翻页会改走 cover |
| `idx_tb_aux_ledger_active_window` | **可删（2285 MB）** | 同上 |
| `idx_tb_*_active_window_cover` | **保留** | 承接全部窗口/锚点查询 |
| `idx_tb_*_active_browse` | **保留** | 浏览模式唯一排序索引（4.1 ms；无 aux_type 时窗口索引走不了） |
| `idx_tb_aux_ledger_active_account_prefix` | **待业务确认** | `text_pattern_ops` 前缀索引，132 MB；服务 `account_code LIKE 'x%'`，开发库 2 天 0 扫描 |
| `tb_*_pkey` | **保留** | 唯一约束 + 外键依赖 |

**预计收益**：省 **3169 MB** 磁盘；两张表各从 7 条索引（含主键）降到 6 条。
导入写入实测（附录复测 C 组）：压测表已有 200 万行时 COPY 50 万行从 11.3 s 降到 9.8 s，约快 13%。

### 建议的执行方式（生产）

1. **先 `CREATE INDEX CONCURRENTLY` 确保 cover 的 `indisvalid`**（避免依赖一个无效索引）：
   ```sql
   SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
    WHERE c.relname IN ('idx_tb_ledger_active_window_cover','idx_tb_aux_ledger_active_window_cover');
   ```
2. **低峰期 `DROP INDEX CONCURRENTLY`**（不阻塞写入）：
   ```sql
   DROP INDEX CONCURRENTLY IF EXISTS idx_tb_ledger_active_window;
   DROP INDEX CONCURRENTLY IF EXISTS idx_tb_aux_ledger_active_window;
   ```
3. **`VACUUM (ANALYZE)` 两张表**（释放空间 + 更新可见性映射）
4. **观察 24 小时**：`pg_stat_user_indexes` 看 cover 的 `idx_scan` 是否接管、`pg_stat_statements` 看窗口查询 P95

### 回退方案

```sql
-- 若发现问题，按 V222 的原始定义重建（事务内可执行，不需 CONCURRENTLY）
CREATE INDEX IF NOT EXISTS idx_tb_ledger_active_window ON public.tb_ledger
  (project_id, year, dataset_id, account_code,
   voucher_date ASC NULLS LAST, voucher_no ASC NULLS LAST, id ASC)
  WHERE is_deleted = false;
CREATE INDEX IF NOT EXISTS idx_tb_aux_ledger_active_window ON public.tb_aux_ledger
  (project_id, year, dataset_id, account_code, aux_type, aux_code,
   voucher_date ASC NULLS LAST, voucher_no ASC NULLS LAST, id ASC)
  WHERE is_deleted = false;
```

## 5. 未做 / 待决

| 项 | 状态 |
| --- | --- |
| 生产 DROP | ❌ **未执行** —— 开发库 2 天统计不足以代表生产；须 DBA 按本文证据操作 |
| `active_account_prefix`（132 MB） | ⚠️ **待业务确认** 是否需要「按科目前缀查辅助明细」 |
| 生产 `idx_scan` 基线 | ❌ 未取 —— 建议 DBA 先记录当前 `pg_stat_user_indexes` 快照，删后再对比 |
| 压测覆盖面 | ⚠️ 只测了 3 类查询形态（窗口 / 锚点 / 浏览）；未覆盖 `keyword` 过滤、`amount_dir` 过滤、深翻页 |
| 计时方法 | ⚠️ 删前删后各一次、未轮换顺序、未预热 ⇒ 只能看计划，不能看毫秒差（§3 勘误） |

## 6. 守卫

`backend/tests/test_ledger_index_redundancy_guard.py`（8 例）钉住：

1. `test_parser_finds_the_known_window_indexes` —— **防空转**：解析器必须真扫出 4 条索引
2. `test_redundant_pair_registered_with_decision` ×2 —— 每对必须写 `owner_decision`（只登记名字即红）
3. `test_redundant_pair_prerequisite_still_holds` ×2 —— **可伪证**：迁移 SQL 里「列相同 + INCLUDE 形态」必须真的成立
4. `test_no_unregistered_redundant_pairs_in_migrations` —— 反向断言：新的冗余对未登记即红
5. `test_same_index_name_has_identical_definition_across_migrations` —— 同名索引在多份迁移里出现（24 个）时
   定义必须相同：`IF NOT EXISTS` 只看名字，后来的迁移改了定义会在老库上静默失效
6. `test_divergent_redefinition_detector_flags_conflicts` —— 上一条的正对照（检测器必须抓得到冲突）

🔴 初版第 5 条 `test_index_names_unique_across_migrations` 遍历的是按名字去重后的字典，永远找不到重复，
找到了也只 skip ⇒ 恒绿，已替换为上面两条。

另：`backend/scripts/ops/build_ledger_query_indexes.py` 补了 V283 两条 cover 索引的并发预建项
（`--index ledger-window-cover --index aux-window-cover`）。V283 在迁移事务里直接 `CREATE INDEX`，
大库启动时会阻塞两张表的写入，**部署前须先并发预建**（V283 的 `IF NOT EXISTS` 届时为空操作）。
`test_build_ledger_query_indexes.py` 同时修了自 2026-11-12 起一直红的键集合断言（V269 加 browse 时未更新），
并新增「预建工具与迁移定义逐项一致」的比对。

守卫**不自动 DROP**（删索引是不可逆生产操作）；它负责让这件事不被遗忘。

---

# 附：批量导入时索引维护成本压测（2026-12-02）

> 这是**同一批索引的另一个用途**：不只影响查询，还影响**导入写入速度**。

## 问题

四表入库走 `COPY`（`writer.bulk_copy_staged` → `asyncpg.copy_records_to_table`，
阈值 `COPY_THRESHOLD_ROWS = 10000`，并 `SET LOCAL work_mem = '128MB'`）。
`COPY` 本身是二进制流灌入，**但每插一行都要同步维护表上全部索引**。

`tb_ledger` / `tb_aux_ledger` 各 7 条索引（6 条普通索引 + 主键）—— 这就是「写入放大」的来源。

## 压测方法（隔离表，零数据风险）

```sql
CREATE TABLE tb_*_ledger_bench (LIKE tb_*_ledger INCLUDING DEFAULTS INCLUDING CONSTRAINTS)
```

结构 / 约束 / DEFAULT 照抄（`LIKE` 不带 `INCLUDING INDEXES` 不会抄索引，6 条普通索引由脚本单独建、未建主键），
只在隔离表上跑；`finally` 里 `DROP TABLE`。🔴 **压测表是空表**：50 万行灌进空表、只在这 50 万行上重建索引 ——
真实导入不是这样（见文末复测）。
跑完核对：**bench 残留 0**、`tb_ledger` 8,405,414 行 / `tb_aux_ledger` 18,319,459 行
与测试前**完全一致**、4 条窗口索引全部存活。

## 结果

### `tb_ledger`（500,000 行 / 组，两次独立运行，相对关系一致）

| 组 | COPY | 重建索引 | 总计 | 相对 A |
| --- | --- | --- | --- | --- |
| **A 保留全部 6 索引** | 8,181 ~ 10,687 ms | 0 | **8,181 ~ 10,687 ms** | 1.00× |
| **B 全删后重建** | 1,615 ~ 1,968 ms | 2,186 ~ 2,436 ms | **3,801 ~ 4,404 ms** | **2.15 ~ 2.43×** |
| **C 只留 pkey + 2 核心** | 2,002 ~ 2,492 ms | 1,448 ~ 1,722 ms | **3,450 ~ 4,213 ms** | **2.37 ~ 2.54×** |

### `tb_aux_ledger`（500,000 行 / 组）

| 组 | COPY | 重建索引 | 总计 | 相对 A |
| --- | --- | --- | --- | --- |
| **A 保留全部 6 索引** | 9,921 ms | 0 | **9,921 ms** | 1.00× |
| **C 只留 pkey + 2 核心** | 2,422 ms | 1,953 ms | **4,375 ms** | **2.27×** |
| **B 全删后重建** | 1,665 ms | 2,808 ms | **4,473 ms** | **2.22×** |

## 结论

| 项 | 结论 |
| --- | --- |
| **COPY 拆解** | 删索引后 COPY 从 ~10 s 降到 ~1.7 s（**6×**）—— 索引维护是 COPY 的**主要成本** |
| **重建开销** | 6 条索引在 50 万行上重建约 2~2.8 s（`maintenance_work_mem` 未调；调大还能压） |
| **净收益** | 两表都 **2.2~2.5×**，与表无关，稳定复现 |
| **C 优于 B** | 只留核心索引后重建的量更少 ⇒ 略优（2.27× vs 2.22× on aux；2.54× vs 2.43× on ledger） |

## 建议（生产大批量导入）

> 🔴 **2026-12-02 复盘撤回本节建议**：下面的做法只对「往空表灌数据」成立，本库的真实导入会更慢，
> 理由与实测见文末「复测：表里已有数据时」。保留原文供对照。

**仅当单批 ≥ 数十万行时值得做**（小批重建开销盖过收益）：

```sql
-- 1) 导入前删非 PK 索引（CONCURRENTLY 避免锁写）
DROP INDEX CONCURRENTLY IF EXISTS idx_tb_ledger_active_window;      -- 若尚未按上文删除
DROP INDEX CONCURRENTLY IF EXISTS idx_tb_ledger_active_window_cover;
DROP INDEX CONCURRENTLY IF EXISTS idx_tb_ledger_active_browse;
-- ... 其余非 PK 索引

-- 2) COPY 导入

-- 3) 导入后重建（CONCURRENTLY，或导入窗口内直接建更快）
CREATE INDEX CONCURRENTLY ...;
VACUUM (ANALYZE) tb_ledger;
```

**风险**：删除期间**查询会退化**（窗口查询失去 index-only scan）。所以：
- 适合 **维护窗口 / 首次全量导入**（此时还没人查）
- **不适合**「线上增量导入」（增量通常远小于 10 万行，收益不抵风险）

## 未做 / 待决

| 项 | 状态 |
| --- | --- |
| `maintenance_work_mem` 调大后重建耗时 | ❌ 未测（当前默认值；调大 1~2 GB 预计再快 30~50%） |
| 千万行级（真实 1831 万行）的收益 | ⚠️ **外推**：50 万行测得 2.2×，千万级索引维护占比更高 ⇒ 收益只会更大，但未实测 |
| 增量导入（< 10 万行）的门槛值 | ❌ 未测 —— 建议按 10 万 / 50 万 / 100 万三档再测一次确定拐点 |
| 与 `COPY_THRESHOLD_ROWS = 10000` 的关系 | ⚠️ 该阈值决定走 COPY 还是 INSERT，**与是否删索引是正交的两件事** |

## 复测：表里已有数据时（2026-12-02 复盘）

### 为什么要复测

上面的压测往**空表**灌 50 万行、只在 50 万行上重建索引。而真实情况：

- `tb_ledger` / `tb_aux_ledger` **不分区**（`relkind='r'`，0 个分区），所有项目、所有年度、所有数据集共用一张表
  （`tb_ledger` 840 万行 / 堆 8.9 GB，`tb_aux_ledger` 1833 万行 / 堆 22 GB）；
- 导入把新数据集直接 `COPY` 进这张共用表（`writer.bulk_copy_staged`，`is_deleted=false`，靠 `ledger_datasets.status` 控制可见性）。

⇒ 「删索引再重建」要**重建整张表**的索引，而不是只重建这一批；删除期间**所有用户**的查账都失去索引。

### 方法

`tmp_review/bench_rebuild.py`（用完已删）：隔离表结构照抄 `tb_ledger`，按 `pg_get_indexdef` 原样建 7 条索引；
先预填 N 行真实数据（不计时），`CHECKPOINT` 后计时 COPY 50 万行（真实数据换新 id / dataset_id）。
每组单独起进程、单独建表。`maintenance_work_mem=512MB`，`max_parallel_maintenance_workers=2`。

| 组 | 做法 |
| --- | --- |
| A | 保留全部索引，COPY |
| B | 删 6 条普通索引 → COPY → 在整张表上重建 6 条 |
| C | 只删冗余的 plain 窗口索引（不重建）→ COPY |

### 结果（`tb_ledger`，新批次 50 万行）

| 表里已有 | A 保留全部 | B 删后重建 | C 只删 plain |
| --- | --- | --- | --- |
| 0 行（复现原压测） | 11.19 s | **7.37 s**（COPY 4.93 + 重建 2.41） | — |
| 200 万行 | 11.28 / 11.60 / 11.08 s | **17.38 s**（COPY 5.23 + 重建 12.06） | **9.92 / 9.75 s** |

- 空表时 B 快 1.5 倍（与原压测方向一致）；**表里有 200 万行时 B 慢 1.5 倍**：COPY 只省 6 秒，重建 250 万行要 12 秒。
- 重建耗时随整张表的行数增长（0 → 200 万行：2.4 s → 12.1 s）；COPY 带索引的耗时几乎不变（11.2 s → 11.3 s）。
  真实 `tb_ledger` 有 840 万行，B 只会更慢。
- C 组（A / C 交替各跑两次）：只删冗余的 plain 索引，COPY 从 11.3 s 降到 9.8 s，**约快 13%**，且不影响任何查询能力（§3）。

### 修订后的结论

| 做法 | 本库是否采用 | 理由 |
| --- | --- | --- |
| 导入前删索引、导完重建 | ❌ **不采用** | 表不分区，重建覆盖全部项目的数据，实测更慢；删除期间所有用户查账退化 |
| 删冗余 plain 窗口索引 | ✅ 建议（DBA 执行） | 不丢能力；省 3169 MB；导入 COPY 实测快约 13% |
| 删索引批量灌数 | 只限**空库首次迁移数据** | 此时表里没有别人的数据，也没有人在查 |

若以后要让单个大账套导入不受整表大小影响，方向是按 `project_id` / `year` 分区（新分区建在无索引状态、
灌完再建索引、再挂到主表），这是架构改动，需单独评估，不在本次范围。
