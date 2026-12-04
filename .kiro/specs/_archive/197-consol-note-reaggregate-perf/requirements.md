# 合并附注重汇总性能收口 — 需求

> 承接 2026-12-01 真实测量（`【测试】公式同步集团有限公司_2025` / 422 章节 / 5 节点树 / 260 报表行 / 53~111 条附注公式）。
> 两个缺陷同源：**合并附注重汇总把「与章节无关的量」按章节重算**。

## 现状测量（可复现）

| 指标 | 实测值 |
| --- | --- |
| `reaggregate_subtree` wall | 2373 ~ 2665 ms（3 次中位） |
| SQL 语句 / DB 时间 | 324 条 / 261 ms = **3.8% of wall** |
| `evaluate_formula_result` 调用 | **25,690 次** / 1123 ms = **47.3% of wall** |
| `consol_note_tables` 调用 | **3,434 次** / 440 ms = **18.5% of wall** |
| `report_values` 调用 | 225 次 |
| **总行实例** | **58,765** |
| **不同 row_code** | **281** |
| **平均重复度** | **209×**（`BS-001` 等各被处理 225 次） |
| `node_report` 调用 | 45 次，**measures 指纹唯一（1 种）** |

`_ensure_row_types` / `_ensure_columns` 各被调用 **1,449,148 次**（= 3434 × 422），但两者都有幂等早退 ⇒ 代价是**遍历 422 section 的循环本身**。

## 需求 1：模板归一化结果必须缓存（P0-1）

**1.1** `consol_note_tables(template_type)` 对同一 `template_type` 在同一进程内、模板文件未变时，返回**同一份已归一化**的结果，不重复遍历 `_ensure_columns` / `_ensure_row_types` / `_column_groups`。

**1.2** 缓存失效判据必须是**模板文件内容变化**（沿用 `_load_json` 的 mtime 语义），不是进程生命周期。

**1.3** 返回值仍是 `list[dict]`，**调用方不得修改**（既有契约不变，10+ 调用方零改动）。

**1.4** 归一化必须是**幂等**的且与既有逐次归一化结果**逐值相等**（同一 JSON 输入 ⇒ 同一输出 dict）。

## 需求 2：报表行求值必须提到章节循环外（P0-2）

**2.1** 一次 `reaggregate_subtree` 运行内，**报表行**（`report_rows`）的值只计算 **1 次**，不随章节数增长。

**2.2** 每个章节只计算**该章节自己的附注行**（`note_rows(formulas)`），加上复用的报表行值。

**2.3** 求值顺序必须保持：**报表行先算完，附注行后算**（附注公式可用 `REPORT()` 引用报表行值，既有语义不得改变）。

**2.4** 子节点（`children`）的合并数度量值同样与章节无关，只计算 1 次。

**2.5** 行为等价：修复前后同一输入的 `note_cell_values` 返回值**逐值相等**（含 `linear` / `note` / `children` 字段）。

## 需求 3：结构守卫（不用耗时断言）

**3.1** 守卫断言「`report_values` 调用次数与章节数**无关**」：N 个章节运行时，调用数恒等于 `MEASURES 数 + 子节点数`，不是 `N × (MEASURES 数 + 子节点数)`。

**3.2** 守卫断言「模板归一化只发生一次」：连续调用 `consol_note_tables` 多次，`_ensure_row_types` / `_ensure_columns` 的实际执行次数为 1（不是 N）。

**3.3** 守卫必须能捕获回归：把缓存去掉 / 把 hoist 退回循环内时，守卫必须打红。

**3.4** 禁写耗时断言（`process_time` 在 Windows 上 15.6 ms 量化，422 章节累计会虚高 ⇒ 不可作判据）。

## 需求 4：诚实标注未验证项

**4.1** 真库当前 `consol_trial` 全库仅 6 行（记忆：「PG 0 个 consolidated 项目」）⇒ **非空合并数据下的收益无法实测**，必须如实登记。

**4.2** 本次收益数字（216× / 99.5%）来自**理想化外推**（260 真实行 + 53~111 真实公式 + 空 measures 值），必须在 design 中标注外推口径与外推公式，不得写成「已实测」。

## 非目标

- 不改合并数口径（`individual_sum + adjustment + elimination`）。
- 不改 `PassState` / `RowValue` / `BasisResolver` 的语义。
- 不动 `note_rows` 的 `row_type` 排序语义。
- 不引入 Rust / 新依赖。

## 需求 5（业务铁律，用户 2026-12-01 强调）：附注必须从底稿披露表取值

**5.1** 本 spec 的改动**只做求值编排层的复用，不得改变任何取数来源**。附注数据的权威来源仍是
「底稿（工作簿）的**附注披露 sheet**」→ 前端披露 Tab `buildXSyncPayload` 现算 →
`wp_disclosure_sync_service.sync_from_workpaper` 写进 `disclosure_notes.table_data.sub_table_data`
→ 合并侧经 `consol_note_standalone_reader._tables_of()` 把 `sub_table_data` 投影成 `_tables` 读取
（`note_sub_table_projector.project_sub_tables`，fail-closed，不回退陈旧模板表）。

**5.2** 具体约束：

| 层 | 职责 | 本 spec 是否触碰 |
| --- | --- | --- |
| 底稿 xlsx 的附注披露 sheet | **权威数据源**（用户 2026-10-16「表格以底稿 xlsx 为准」、2026-10-24「单体都按底稿披露表格式」） | ❌ 不改 |
| `note_workpaper_disclosure` / `note_workpaper_sync_registry.json` | 底稿 → 附注章节 + 披露 sheet 名的注册表 | ❌ 不改 |
| 前端 `buildXSyncPayload` → `sync_from_workpaper` | 披露表 → `sub_table_data` 的写入路径 | ❌ 不改 |
| `consol_note_standalone_reader` | 从 `sub_table_data` 读表 / 认列（标题行库） | ❌ 不改 |
| `apply_detail_refresh` | 按已确认映射把单体附注 → `consol_note_data` | ❌ 不改 |
| **`note_cell_values` / `node_report` / `report_values`** | **纯求值编排**（配方金额 → 报表行值 / 附注公式值） | ✅ **仅此处复用报表行值** |

**5.3** `consol_note_report_snapshot.py` 必须是**纯计算模块**：禁出现 `sub_table_data` /
`disclosure_notes` / `table_data` / `ConsolNoteData` / `workpaper` 任何字样（守卫断言，见 tasks 2.7）。

**5.4** 报表行值（`REPORT('BS-002')`）来自 `node_measures(basis)` 的度量金额，**不是**底稿披露表；
底稿披露表的明细（账龄 / 坏账 / 前五名……）本就由 `apply_detail_refresh` 的明细映射路径提供，
两条路径互不替代（`note_workpaper_pull_service` 文件头 ADR-1：「只有披露表才有的明细由前端离屏同步负责，
后端算不出」）。

**5.5** 若将来要让合并附注**直接读底稿披露表**（而非经单体附注中转），属**另一条链路**，
必须另立 spec 并先在 `note_workpaper_sync_registry.json` 登记配对，不并入本 spec。
