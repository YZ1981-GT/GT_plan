# Design: D1 金额型勾稽接入 consistency_gate

## 现状事实（2026-12-16 现扫）

- `ConsistencyGate`（`backend/app/services/consistency_gate/_impl.py`）：`run_all_checks` 顺序拼 5 基础项 + E1/D4/F/H/I/G/J/K/L/M/N 三角勾稽，每项 `@_guarded` 装饰（异常转 CheckItem 不级联）。`CheckItem` 形状：check_name / passed / severity / status / details / would_block_when_enforced。
- D1 勾稽产出：`d1_disclosure_extract.subject_checks(entries, tb_rows) -> list[CheckResult]`，`CheckResult = {check_id, ok, diff, message, warn?}`（warn 缺省 True；`_quiet` 产出的 warn=False）。它已是 `formula_subjects.SUBJECTS["D1"].check_producer`。
- entries 取法参照 `formula_push/bindings/tier_a.py::entry_checks`：从 checklist_responses 组装 `{item_id: remark}` 叠加层 + `code_note_rows` 取 tb_rows（试算表不可用时 tb_rows=None）。
- 项目内 D1 底稿定位参照 `d1_note_export_confirmation.py::_read`（`linkage_fcycle.find_wp_ids(db, project_id, "D1")`）。
- consistency_gate 消费方：`chain_workflow.py`（sign-readiness / consistency-check 端点）、`export_package_service.py`（导出包 warnings + checks 快照）、`dashboard_aggregator_service.py`（仪表盘五态计数）。

## 设计

### 1. 新文件 `backend/app/services/consistency_gate/_d1_check.py`

不塞进 `_impl.py`（该文件已很长，且各循环勾稽都是独立 `check_*_reconciliation` 方法 + `_d1_check.py` 同目录伴生，符合现有分层——G/H/I/J/K/L/M/N 三角勾稽也都在包内分文件）。

```python
D1_BLOCKING_CHECK_IDS: frozenset[str] = frozenset({
    # 金额型硬勾稽（左−右同向、容差 0.005~0.01）：不通过 ⇒ blocking
    "d1.provision_gap",      # 审定表坏账区 vs D1-4 坏账准备合计
    "d1.gross_vs_d1_2",      # 审定表原值小计期末未审 vs D1-2 合计期末未审
    "d1.tb_check_current",   # 净值小计审定数 vs 试算表(1121−1231-01) 期末
    "d1.tb_check_prior",     # 同上 期初
})

async def build_d1_check(db, project_id, year) -> CheckItem:
    # 1. find_wp_ids(db, project_id, "D1") → 空 ⇒ 不适用 CheckItem(status="not_applicable")
    # 2. 读该底稿 checklist_responses → entries 叠加层（与 tier_a 同取法）
    # 3. tb_rows = code_note_rows(...)（试算表缺 ⇒ None，subject_checks 内部自会跳过 tb 类）
    # 4. results = d1_disclosure_extract.subject_checks(entries, tb_rows)
    # 5. 空结果（全部缺数据不产出）⇒ status="not_executed"
    # 6. 逐条映射：ok=True ⇒ passed；ok=False 且 check_id ∈ 白名单 ⇒ severity="blocking"
    #    否则 severity="warning"；details 带 check_id/diff/message/warn
    # 7. 多项失败合成一个 CheckItem：passed = 全部 ok；details = 逐条列表
```

### 实施修正记录（2026-12-16，实施中偏离原稿处）

1. **blocking 判据最终 = 金额型白名单**（维持原稿）。实施中一度改为「warn=True 且不通过 ⇒ blocking」
   （与推送告警口径一致、不写死 id），但真库只读演练（【测试】安徽 64a7549f，证据
   `tmp_d1_review_probe/db_out6.txt` / `db_out7.txt`）证明该判据下 blocking 恒为 0：
   15 项产出中 8 项失败，其中 6 项是 C 类 `_quiet`（warn=False）、`tb_check_current/prior`
   两条金额型也是 warn=False，唯一 warn=True 的 provision_gap 当时已通过——门禁拦不到任何东西，
   违背本 spec 核心诉求。故回退白名单方案，代价（白名单项不通过时体系 B 无对应告警文字）
   在代码 docstring 与本节如实记录。真库最终效果：tb_check 两条失败 ⇒ blocking 失败数 = 2（拦截生效）。
2. **文件名为 `_d1_checks.py`**（复数，对齐 `_d4_checks.py` / `_e1_checks.py` 惯例），不是原稿的 `_d1_check.py`。
3. **每条勾稽一个 CheckItem**（不是原稿第 7 点的「多项失败合成一个」）：与 D4/E1 现有惯例一致，
   仪表盘/导出包能逐条显示差异金额；check_name = `D1 应收票据勾稽:{check_id}`。
4. **底稿定位没走 `linkage_fcycle.find_wp_ids`**：它是同步/别的循环形态，伴生模块直接用
   `wp_index(wp_code='D1') → working_paper` 两查（未删、按 updated_at 取最新）。
5. **not_applicable 与 not_executed 分开**：「无底稿 / 已裁剪」⇒ not_applicable；「未编制 / 勾稽空产出」
   ⇒ not_executed（同用 `.nodata` 分支 ID，AST 双射守卫按 ID 不算多出口）。
6. **`_impl.py` 行数**：改动前 2015 行已超 2000 软上限（并发会话所致，HEAD 即超限），本次 +33 行
   至 2048；`@_guarded` 方法体已完全委托伴生模块，压缩空间有限，拆分留给后续会话（见收口报告）。

### 2. `_impl.py` 接线（最小改动）

- `run_all_checks` 里追加一行：`checks.append(await self._guarded_d1(project_id, year))`，放在 N 循环之后、Property 10 汇总之前。
- 方法体直接委托 `_d1_check.build_d1_check(self.db, ...)`；`@_guarded` 同款异常兜底。

### 3. 严重级与 enforce 语义

- `severity="blocking"` 的 CheckItem 在 enforce 模式参与 `overall` 判定与 V217 逐项确认（acknowledged 后豁免）——全部复用现有机制，零新造。
- observe 模式只影响 `would_block_when_enforced` 展示。

### 4. entries/tb_rows 取数的复用方式

优先直接调用现成函数而不是复制逻辑：
- `linkage_fcycle.find_wp_ids`（定位底稿）
- checklist_responses 表查该 wp 全部行 → `{item_id: remark}`（`tier_a.entry_checks` 的 overlay 同构；若 tier_a 有可直接复用的组装函数则复用，实施时先 grep 确认）
- `formula_push/bindings/note_direct.code_note_rows`（tb_rows）

**风险点**：`subject_checks` 输入是"推送叠加层"（含 formula_push_state 覆盖后的值），门禁侧直接读 checklist_responses 可能与推送后状态有细微差异。实施时对照 `tier_a.entry_checks` 的调用点确认 overlay 组装函数是否可在门禁侧原样复用；若组装依赖推送运行时上下文，则以 checklist_responses 现值为准并在 CheckItem.details 注明口径（可接受——门禁校验的是"底稿当前数据是否自洽"，不是"推送是否成功"）。

### 5. 消费方影响

- sign-readiness / consistency-check 端点：自动多一项，无端点改动。
- export_package：`failed_checks` warnings 文本自动包含 D1 失败项；导出包 checks 快照多一条。
- dashboard：`_infer_cycle_from_check(check_name)` 需要能识别 D1 项 ⇒ check_name 用「D1 应收票据勾稽（公式中心）」样式，并在 `_infer_cycle_from_check` 补 D1 → D 循环映射（一处小改，守卫 `test_dashboard` 系跑一遍）。

## 测试设计

| 用例 | 断言 |
|---|---|
| 无 D1 底稿 | status=not_applicable，overall 不含 D1 |
| 勾稽全过 | passed=True |
| provision_gap 不过 | passed=False，severity=blocking |
| 非白名单项（如 d1.note_type_vs_subtotal）不过 | severity=warning，不 blocking |
| subject_checks 空产出 | status=not_executed |
| 白名单成员守卫 | D1_BLOCKING_CHECK_IDS ⊆ subject_checks 可能产出的 check_id 全集（防手误拼错 id） |
| db 异常 | @_guarded 兜底为 error CheckItem，不级联 |

pg 端点用例按 `test_consistency_gate_endpoints_pg.py` 现有样板补一条（可选，标 `*`）。

## 明确不做

- 不改体系 B（formula_push/公式中心）任何行为。
- 不移植 note.internal-checks。
- 无迁移、无新表、无新配置项。