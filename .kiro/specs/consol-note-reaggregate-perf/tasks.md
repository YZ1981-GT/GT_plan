# 合并附注重汇总性能收口 — 任务

> 测量数据见 requirements.md §现状测量；方案见 design.md §2；判定 `.kiro/specs/INDEX.md`。
> 行数门约束：`formula_service` 余 55 行 / `subtree_reaggregate` 余 13 行 / `report_values` 余 38 行。

## 阶段 1：P0-1 模板归一化缓存

- [x] 1.1 在 `consol_note_formula_service.py` 新增 `_note_tables_normalized(template_type, stamp) -> tuple[dict, ...]`（`@lru_cache(maxsize=8)`），把现有归一化循环整体搬进去；`consol_note_tables` 改为 `list(_note_tables_normalized(tt, path.stat().st_mtime))`
  - 判据：`_ensure_row_types` / `_ensure_columns` 对同一 `template_type` 只执行 1 次（design §2.1）
  - 判据：模板文件 mtime 变化后返回新结果（进缓存键）
  - 判据：文件不存在 ⇒ 返回 `[]`（与现状一致）

- [x] 1.2 守卫 `test_consol_note_tables_normalized_once`：连续调 `consol_note_tables('listed')` 100 次，用计数器断言 `_ensure_row_types` 实际执行 **1** 次
  - 变异：去掉 `@lru_cache` ⇒ RED

- [x] 1.3 守卫 `test_consol_note_tables_callers_cannot_mutate`：取返回值后 `append`，再次调用返回值长度不变（缓存未被污染）
  - 变异：`consol_note_tables` 直接返回缓存 tuple/list ⇒ RED

- [x] 1.4 守卫 `test_consol_note_tables_mtime_invalidation`：改写模板文件（临时 mtime 变更），断言返回新内容
  - 说明：不改真模板，用 monkeypatch `DATA_DIR` 指向临时目录

## 阶段 2：P0-2 报表行值一次算好

- [x] 2.1 新建 `backend/app/services/consol_note_report_snapshot.py`（预算 ~90 行），导出：
  - `_HoistedReportValues`：持有 `{measure: {row_code: RowValue}}`（报表行部分）+ `{child_key: {row_code: RowValue}}`
  - `build_hoisted(report_rows, measures, categories) -> _HoistedReportValues`：对报表行跑 1 次 `node_report`（5 度量）+ 1 次 `report_values` per child
  - 判据：该模块内**不出现**对 `note_rows` 的引用（附注行不在它的职责内）

- [x] 2.2 在 `consol_report_values.py` 给 `_Pass` 加 `seeded(report_state)`：把报表行结果作为起始 cache/done/known，再只跑附注行
  - 判据：种子行的 `row_code` 必须在 `done` 里（否则 `REPORT()` 引用会报「尚未计算」）
  - 判据：附注行仍排在报表行之后（`ordered_rows` 的 row_type 顺序不变）

- [x] 2.3 改 `note_cell_values` 加可选参数 `hoisted: _HoistedReportValues | None = None`：
  - `hoisted is None` ⇒ 走原路径（**保证既有 3 个调用方零回归**）
  - `hoisted` 非空 ⇒ 报表部分复用，只算 `note_rows(formulas)`，结果与报表部分合并成原来的 `by_measure` / `per_child` 形态
  - 判据：两条路径返回值逐值相等（见 2.5 守卫）

- [x] 2.4 改 `consol_note_subtree_reaggregate._Run`：加 `self._hoisted = None` + `_seed()`（5 行，主体在新模块），`_elim` 与 `_refresh_exact_record` 传 `hoisted=await self._seed()`
  - 判据：净增 ≤ 10 行（行数门余 13）

- [x] 2.5 守卫 `test_consol_note_cell_values_seed_equivalence`：同一 `(report_rows, formulas, measures, children)` 下，`hoisted=None` 与 `hoisted=build_hoisted(...)` 两次调用结果**逐值相等**（含 `linear` / `note` / `children` / 五个度量金额）
  - 变异：种子里漏 `done` ⇒ RED（`REPORT()` 会失败）
  - 变异：种子里漏某个 measure ⇒ RED

- [x] 2.6 守卫 `test_consol_note_report_rows_computed_once`：用假 `report_values` 计数器跑 N=3 与 N=10 个章节，断言调用数**相等**且等于 `len(MEASURES) + len(children)`（与 N 无关）
  - 变异：把 hoist 退回每章节重算 ⇒ RED

## 阶段 3：回归与收尾

- [x] 3.1 跑 `backend/tests/test_consol_note_formulas.py`、`backend/tests/services/test_consol_note_subtree_reaggregate.py`、`backend/tests/test_consol_reaggregate_batch_prefetch.py`、`backend/tests/test_consol_note_writers_guard.py` 全绿
  - 判据：相对 HEAD 基线新增失败 **0**（用干净 worktree 对照）

- [x] 3.2 全量变异：阶段 1 的 3 条 + 阶段 2 的 2 条守卫各自打红后逐字节恢复

- [x] 3.3 实测复核：用 `【测试】公式同步集团有限公司_2025` 重跑一次重新汇总，记录 wall / `evaluate_formula_result` 调用数 / `consol_note_tables` 调用数
  - 判据：`evaluate_formula_result` 调用数从 25,690 **显著下降**（预期降到千级以下）
  - 判据：`consol_note_tables` 调用次数不变但**归一化执行次数**为 1
  - 诚实标注：`consol_trial` 全库仅 6 行 ⇒ 非空数据收益仍未验证

- [x] 3.4 更新 `.kiro/specs/INDEX.md`（三件套链接 + 一行摘要），按 CRLF + `(?<!\\)\|` 口径校验

- [x] 3.5 收尾：清理 `tmp_*` 探针；核对行数门（`check_file_size.py` 三个文件均不超 +5%）

## 完成判据

1. P0-1：模板归一化同进程同文件只执行 1 次，10+ 调用方零改动。
2. P0-2：报表行值一次运行只算 1 次，与章节数无关；附注行仍能 `REPORT()` 引用报表行。
3. 5 条结构守卫全部能打红（变异验证）。
4. 相关回归新增失败 0。
5. 未验证项（非空 `consol_trial`）如实登记，不写成已实测。

## 阶段 2.7：业务铁律守卫（附注必须从底稿披露表取值）

- [x] 2.7 守卫 `test_consol_note_report_snapshot_is_pure_compute`：断言
  `consol_note_report_snapshot.py` 源码中**不出现** `sub_table_data` / `disclosure_notes` /
  `table_data` / `ConsolNoteData` / `workpaper` / `wp_disclosure`（大小写不敏感）
  - 依据：requirements §5.3（用户 2026-12-01「附注还是要从底稿的披露表来获取值」）
  - 变异：在模块里塞一行 `table_data = {}` ⇒ RED
  - 判据形态：源码静态断言（不跑业务），避免引入 DB 依赖

- [x] 2.8 守卫 `test_note_cell_values_does_not_read_db`：断言 `note_cell_values` 及其调用的
  `report_values` / `node_report` / `build_hoisted` 全链路**不含** `await db.execute` /
  `db.execute(` / `select(` —— 它们只做纯计算，取数在 L2 编排层
  - 变异：在 `build_hoisted` 里加一次 `await db.execute(...)` ⇒ RED

---

## 验收记录（2026-12-01 实测）

### 真项目实测（`【测试】公式同步集团有限公司_2025` / 422 章节 / 5 节点 / 260 报表行）

| 指标 | 修复前 | 修复后 | 削减 |
| --- | --- | --- | --- |
| wall | 2,665 ms | **865 ms** | **−67.5%** |
| `evaluate_formula_result` 调用 | 25,690 | **830** | **−96.8%** |
| `report_values` 行实例 | 58,765 | **1,565** | **−97.3%** |
| 模板归一化执行（预热后） | 每次调用都跑 | **0 次** | −100% |

### 变异验证 8/8 KILLED（全部红在预期用例）

| # | 变异 | 打死它的守卫 |
| --- | --- | --- |
| M1 | 去掉模板 `lru_cache` | `test_consol_note_tables_normalized_once` |
| M2 | 缓存直接返 tuple（可被调用方污染） | `test_consol_note_tables_callers_cannot_mutate` |
| M3 | mtime 不进缓存键 | `test_consol_note_tables_mtime_invalidation` |
| M4 | `seed` 不进 `known` | `test_consol_note_cell_values_seed_equivalence` |
| M5 | 不传 `seed_blank` | `test_consol_note_cell_values_seed_equivalence` |
| M6 | 子节点统一用主表金额 | `test_consol_note_children_use_own_values` |
| M7 | 报表行退回每章节重算 | `test_consol_note_report_rows_computed_once` |
| M8 | 快照模块碰 `sub_table_data` | `test_consol_note_report_snapshot_is_pure_compute` |

每条变异后逐字节恢复 + sha256 校验（4 个文件哈希与基线一致）。

### 回归

- `test_consol_note_reaggregate_perf.py`（新）12 passed
- `test_consol_note_formulas.py` 37 passed
- `services/test_consol_note_subtree_reaggregate.py` + `test_consol_reaggregate_batch_prefetch.py` + `test_consol_note_writers_guard.py` 31 passed
- 合计 **80 passed / 0 failed**
- `check_file_size.py` exit 0（4 个改动文件均未超限：796/800、1536/1543、771/800、133/800）

### 守卫写完当场抓到的 2 个实现真 bug（记录以备后查）

1. **`seed` 只进 `cache`/`done` 不进 `known`** ⇒ `inputs()` 先判 `ref not in known` 直接报「引用的行不存在」，种子值取不到。
2. **种子不区分「留空」与「不存在」** ⇒ 原路径对「算过但为 None」的行报「引用…留空」，而种子路径报「不存在或尚未计算」，**语义不等价**。修复：`report_values` 增加 `seed_blank`，`HoistedReportValues` 增加 `blank_for()` / `child_blank()`。

### 🔴 未验证（如实登记）

| 项 | 状态 |
| --- | --- |
| 非空 `consol_trial` 下的绝对收益 | ❌ 未实测（全库仅 6 行，记忆「PG 0 个 consolidated 项目」仍成立） |
| 真实项目 `note_rows` 非空时的削减比例 | ❌ 未实测（该项目 `note_rows=0`，111 条模板公式未落到它） |
| `per_child` 在非空 values 下跨章节恒定 | ⚠️ 理论成立（来自 `node_measures`），未实测 |

**结论**：结构性问题（209× 重复、measures 指纹唯一）已确证并修复；绝对收益数字来自本项目的空合并数据，
真实合并数据 UAT 时需复核。

### 🔴 勘误（2026-12-02 复盘）：报表行快照按所选节点共用，差额节点取错值

- **缺陷**：`_Run._hoist` 用 `self.node`（本次所选节点，通常是汇总节点）的度量算出一份快照，给子树里**所有**差额节点共用；`_elim` 计算的是每个差额节点 `node` 自己的度量 ⇒ 差额节点附注里 `REPORT()` 取到的是上级合并数。设计稿 §2.2 写的「报表行值全树只算一次」本身就错：报表行值与**章节**无关，但与**节点**有关。
- **为什么守卫没抓到**：2.5 / 2.6 两条守卫只在单节点上比对 `hoisted` 与原路径；没有一条用例让「所选节点 ≠ 被计算的差额节点」。
- **真库实测**（只读、事务回滚）：某测试集团有限公司_2098（4 个差额节点）236 格中 8 格不一致（例：consol_elim 五-5-1 个别数原路径 0.00、复用快照 1870.00）；【测试】公式同步集团有限公司_2025（1 个差额节点）52 格中 2 格不一致。修复后两项目均 0 差异。
- **影响面**：v1.0.423 之后真库没有任何差额节点的附注记录被写过（`consol_note_data` 中 node_key 含 elim 且 updated_at > 2026-11-30 的行为 0），无脏数据需要回滚。
- **修复**：`_hoisted` 改为按差额节点 `node_key` 各缓存一份（每个差额节点仍只算一次，与章节数无关的性质保持）。
- **守卫**：`test_run_hoist_is_per_elim_node_not_selected_node`（所选节点 1001=1000，两个差额节点 -30 / -70，各自必须取自己的值且与原路径逐值相等；每个差额节点只建一次快照）。变异：把缓存键改回 `self.node.node_key` ⇒ RED。
