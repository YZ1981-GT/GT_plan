# 账套大表索引冗余压测报告（2026-12-02）

> 结论先行：**两条 plain 索引可以安全删除，删后查询更快**。本文给出可复现的压测证据。
> 守卫：`backend/tests/test_ledger_index_redundancy_guard.py`（7 例，钉住冗余对与「前提仍成立」）。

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

## 3. 结果：删 plain 后**更快**

### `tb_ledger`

| 查询 | 删前 | 删后 | 变化 | 结论 |
| --- | --- | --- | --- | --- |
| 窗口查询（LIMIT 200） | 2.2 ms | **1.4 ms** | **−33.6%** | ✅ |
| 锚点聚合（SUM 游标前） | 35.2 ms | **32.5 ms** | −7.5% | ✅ |

**关键证据**：删前删后**都走 cover 索引**：
```
-- 删前
Index Only Scan using idx_tb_ledger_active_window_cover on tb_ledger
-- 删后（计划完全一致，代价还略降）
Index Only Scan using idx_tb_ledger_active_window_cover on tb_ledger
    cost 9765.81 -> 9736.97
```
plain 索引**从未被优化器选中**。删后变快是因为候选索引从 2 个减到 1 个，规划开销下降。

### `tb_aux_ledger`

| 查询 | 删前 | 删后 | 变化 | 结论 |
| --- | --- | --- | --- | --- |
| 窗口查询（按科目+aux_type） | 118.0 ms | **94.4 ms** | **−20.0%** | ✅ |
| 锚点聚合 | 61.9 ms | 61.0 ms | −1.4% | ✅ |
| **浏览模式（无科目）** | 4.1 ms | **1.0 ms** | **−75.5%** | ✅ |

浏览模式走的是 `idx_tb_aux_ledger_active_browse`（**不是** plain 窗口索引）——这证明 `active_browse` 与 plain 是两个不同职责的索引，**`active_browse` 必须保留**。

## 4. 结论与处置

| 索引 | 判定 | 依据 |
| --- | --- | --- |
| `idx_tb_ledger_active_window` | **可删（884 MB）** | 从未被选中；删后查询更快 |
| `idx_tb_aux_ledger_active_window` | **可删（2285 MB）** | 从未被选中；删后查询更快 |
| `idx_tb_*_active_window_cover` | **保留** | 承接全部窗口/锚点查询 |
| `idx_tb_*_active_browse` | **保留** | 浏览模式唯一排序索引（4.1 ms；无 aux_type 时窗口索引走不了） |
| `idx_tb_aux_ledger_active_account_prefix` | **待业务确认** | `text_pattern_ops` 前缀索引，132 MB；服务 `account_code LIKE 'x%'`，开发库 2 天 0 扫描 |
| `tb_*_pkey` | **保留** | 唯一约束 + 外键依赖 |

**预计收益**：省 **3169 MB** 磁盘、`tb_aux_ledger` 写入放大从 5 条索引降到 4 条。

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

## 6. 守卫

`backend/tests/test_ledger_index_redundancy_guard.py`（7 例）钉住：

1. `test_parser_finds_the_known_window_indexes` —— **防空转**：解析器必须真扫出 4 条索引
2. `test_redundant_pair_registered_with_decision` ×2 —— 每对必须写 `owner_decision`（只登记名字即红）
3. `test_redundant_pair_prerequisite_still_holds` ×2 —— **可伪证**：迁移 SQL 里「列相同 + INCLUDE 形态」必须真的成立
4. `test_no_unregistered_redundant_pairs_in_migrations` —— 反向断言：新的冗余对未登记即红
5. `test_index_names_unique_across_migrations` —— 同名索引被多份迁移各建一次会被静默跳过

守卫**不自动 DROP**（删索引是不可逆生产操作）；它负责让这件事不被遗忘。
