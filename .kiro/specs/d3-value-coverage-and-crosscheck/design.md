# D3 带值覆盖转正与勾稽口径收口（设计）

## 现状事实（2026-12-16 现扫）

- 33 条元数据 = 绑定 11 条值绑定（10 个 id）∪ REALTIME 22 条；`CHECK_BINDINGS = {}`。
- 数据分层（`d3_value_bindings.py` 模块头 + `linkage_d3.py`）：
  - `D3-adj`（审定表域）：`d3_value_sources` 写性质行审定 / 合计 / cross-check（B1/B2 已落）。
  - `D3-det-rows`（明细）：四表跟随 + 已审批调整带入；`d3_value_sources` 记明细派生。
  - `D3-ana-tb-*-total`（分析表试算表两格）：`d3_analysis_totals` 统一刷新写入、有值来源记录（`D3-ana-tb-*-total` 键存在），**但分拆行本身（借方 / 贷方发生额分析行）后端没有读取函数**。
  - D3-5/6/7（检查表）：`checklist_value_sources.SPECS["D3"] = []`；注释断言「D3-6 关联方 / D3-7 凭证检查是录入表」。前端 `useD3CrossSheet` 有 D3-2→D3-5/6 导入派生（`longTermRows` / `relatedPartyRows`），`d3LongTermDisclosure` 有 D3-5 派生回退——「录入表」断言指行级持久化数据，派生行是否值得记待任务 1 现算判定。
- 勾稽口径分裂证据：页面 `d3-1.tb-diff` = `agingSubtotal.currentAudited - trialBalanceAmount.value`（账龄合计 vs 试算表锚点）；后端 `d3_note_main.tb_gap` 按性质合计核对。三处注释佐证（`formula_subjects.py` / `d3_value_bindings.py` / 试点 spec design C1）。
- `checklist_value_sources.py` 现 790 行 / 上限 800；F 循环已改登记表分派（`f_cycle_registry.records_for`）。D3 若补检查表层记录，**优先新建 `d3_checklist_records.py` 伴生模块 + 照 F 循环挂分派**，不往 790 行的主文件里塞。

## 设计决策

### C1 盘点先行（任务 1，停下等确认）

一次性脚本（`tmp_d3_value_coverage/_probe.py`）产出逐条表：id / 数据在哪（条目 + 字段）/ 后端可否同口径重算 / 改动文件 / 风险。
判定纪律照 D3 试点 Q4「扫漏才出来」教训：不只看 REALTIME 登记理由，回前端 composable 找页面真实计算函数逐个核对。
输出交用户确认（对账检查点），确认前不写生产代码。

### C2 写入方范式选择

- 明细 / 审定域缺口（若 D3-4 分拆行数据源成立）：扩 `d3_value_sources`（它已是 D3 值来源唯一写入方，`all_records` 一处实现）。
- 检查表层缺口：新建 `d3_checklist_records.py`（照 `checklist_d1_details` 纯函数 + `d2_value_sources.save` 落库），
  `checklist_value_sources.records` 的 D3 分支从 `[]` 改为分派到它（或直接照 F 循环走 `wp_table_linkage` 的 detail_items 挂钩，实施时按数据实际存储形态定）。
- 一律 `labels_source=False`（来源标签写入方自拼），宁缺勿造：为 0 / 无数据不写。

### C3 勾稽（方向 a 时）

新模块 `d3_aging_tb_check.py`（或并入 `d3_extra_checks` 若立起来）：
- 纯函数：输入 checklist 快照 + 试算表行，输出 `{check_id, ok, diff, warn=False, message}`；
- check_id 如 `d3.aging_tb_diff`，`CHECK_BINDINGS = {"d3-1.tb-diff": "d3.aging_tb_diff"}`（期末）；期初同 id 或另立，实施时按页面两条 id 定；
- 挂接点二选一：`formula_subjects.SUBJECTS["D3"].check_producer`（现在为 None，D2 已示范）或 subject_checks 追加（D1 范式）——
  试点 spec 曾以「口径不同」为由留 None；若两侧口径核实同源，check_producer 是更干净的出口；
- 容差照 D3 既有 0.005（页面 `Math.abs(diff) < 0.005` 已 PIN）；试算表锚点没写 / 明细为空 ⇒ 不产出（照 D1 `_quiet` 三态）；
- 守卫：`test_d3_value_bindings.py` 的「无勾稽产出」断言（`check_producer is None`）同步改写。

### C4 守卫与夹具同步清单（每批转正都要过一遍）

1. `d3_value_bindings.py`：REALTIME 删条 / BINDINGS 增条。
2. `tests/fixtures/d3_value_source_keys.txt`：新键重采（同口径：Host_WP wp 域去重）。
3. `test_d3_value_bindings.py`：`_no_record` 的第一档豁免集合、`len(bound) == 11` 计数、REALTIME 移出断言。
4. `test_d3_surfaced_catalog_parity.py`：绑定完备性自动覆盖；PIN 若涉新公式片段补钉。
5. 对拍夹具（vitest 挂真 composable）：B 类值逐值断言（照 D1 36 个 B 类 id 范式）。
6. 推送链路（勾稽）：`detail.checks` 含新勾稽、`warnings` 文字不变（照 D2 `test_d2_value_bindings.py` 引擎级用例）。

## 风险

- **共享库行数门**：`checklist_value_sources.py` 790/800 ⇒ 伴生模块是硬约束不是风格选择。
- **并发会话**：`wp_formula.py` 白名单 / `checklist_value_sources.py` / memory.md 都有他会话未提交改动 ⇒ 实施前看 mtime，提交时只挑自己文件。
- **重药安徽刷新需触发统一刷新才有新值来源**：只读核查时区分「没有写入方」与「写入方在但没刷新过」。
- **勾稽方向 (a) 若两侧取数不同源**：不要硬凑一个勾稽——先向用户摆出口径差异，宁可走方向 (b)。

## 回退

每条转正独立成批：BINDINGS 增条 + REALTIME 删条是纯登记变更，回退 = 反向改登记；写入方多写的键由 `prune_stale` 前缀清理，无残留。