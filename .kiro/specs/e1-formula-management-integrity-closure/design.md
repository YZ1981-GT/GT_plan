# 设计：E1 公式管理可诊断性与完整性最终收口

## 1. 现状链路与根因

### 1.1 勾稽状态

```text
E1 check function -> None
  -> subject_checks 过滤
  -> E1Binding.entry_checks 看不到该 check_id
  -> RunResult.detail.checks 缺项
  -> _latest_checks 只能得到“缺项”
  -> attach_check 压成 ok=null
  -> 前端显示“未刷新”
```

当前协议只接受 `ok: bool`，`RunResult.add_check` 还会把 `None` 强转成 `False`。
因此必须先扩展 wire schema，不能直接让现有 producer 返回 `ok=None`。

### 1.2 值来源一致性

```text
前端 batch-save
  -> T1 commit checklist_responses
  -> EventBus 500ms 防抖
  -> T2 独立会话 save provenance + prune
```

进程若在 T1 与派发之间退出，事件尚未持久化。另一条统一刷新链为
`link_workpapers -> push_formulas`，后者可能在来源生成后改 E1 键。
同时 `save_and_prune` 当前忽略实际保存返回值，保存失败仍 prune，并返回计划条数。

### 1.3 行身份

缺 id 在页面加载时只生成内存随机 id；重复 id 导致 update 只改第一行、remove 删除全部同 id 行。
后端逐行来源只取第一行，但合计包含全部行，故可能出现合计与逐行追溯不相加。

## 2. 数据协议

### 2.1 CheckOutcome

旧形状不变：

```json
{"check_id":"e1.tb_diff","ok":true,"diff":0,"message":"..."}
```

E1 新形状：

```json
{
  "check_id":"e1.tb_diff",
  "status":"not_executed",
  "ok":null,
  "diff":null,
  "reason_code":"missing_tb_amount",
  "reason":"E1-1 尚无试算平衡表数，请先统一刷新",
  "message":"数据不足：E1-1 尚无试算平衡表数",
  "warn":false
}
```

`RunResult.add_check` 只在显式 `status=not_executed` 时接受 `ok=None`；未知 status 抛结构错误，
由既有留痕 fail-open 捕获。旧布尔记录的 JSON 形状逐字段不变。

### 2.2 原因码

| check | reason_code | 条件 |
|---|---|---|
| `e1.tb_diff` | `missing_adjudication_rows` / `missing_tb_amount` | 审定行缺 / TB 键缺 |
| `e1.check_balance` | `missing_adjustment_rows` | E1-5 无行 |
| `e1.reconciliation_diff` | `missing_reconciliation_rows` | E1-6 无行 |
| `e1.statement_cross_check` | `missing_reconciliation_rows` / `missing_bank_rows` / `no_matching_account` | 两表条件 |
| `e1.adjudication_vs_stored_total` | `missing_adjudication_rows` / `missing_stored_totals` | 两侧条件 |

## 3. 勾稽实现

`e1_extra_checks.subject_check_outcomes(entries, tb_rows=None)` 始终返回五个 outcome。
现有 `subject_checks` 调它后只保留 `status != not_executed` 的项目，故一致性门禁行为不变。
`E1Binding.entry_checks` 改调 rich 入口，使运行记录能保留原因。

读取端：

- `_check_of` 同时解析 legacy bool 和 rich not_executed；
- `attach_check` 只给 rich `not_executed` 透传 `status/reason/message`；legacy bool 继续严格保持 `{ok,diff,at}`，缺 id 仍表示“未刷新”；
- 前端 `surfacedCheckBadge` 优先判 `status=not_executed`，显示“数据不足”与可见原因；
- 未知或损坏状态由读取层按失败降级，不猜结论。

未映射第五项不新建元数据，继续只在运行记录里作为诊断证据。

## 4. 值来源可靠性

### 4.1 保存后同步 + 事件兜底

`_publish_checklist_saved` 在 E1 保存成功后先调用独立事务 `on_e1_saved`：

- 返回 `int` = 成功（0 也可表示正确无输出）；
- 返回 `None` = 失败；
- 成功时事件 extra 带 `e1_sources_synced=true`，`table_linkage` 跳过重复处理；
- 失败时仍发布普通事件，由 500ms handler 再试一次；两次都失败也不回滚 T1。

这消除正常保存路径的事件丢失窗，同时保留 fail-open 与异步恢复。

### 4.2 公式推送后重建

`formula_push.persistence.execute_and_commit` 在主推送提交后、附注 follow-up 与领域通知之前执行可选
`_after_commit` callback。`engine.run_and_commit` 只在结果里存在 `status="pushed"` 的 E1 底稿时，
经 callback 调 `rebuild_e1_sources`：它另开事务重建并提交 E1 来源，失败只给本次结果加 warning，
不反向回滚已经成功的主推送。dry-run、失败/冻结/冲突底稿与非 E1 均跳过。
这覆盖一键刷新、手工推送、耐久任务、公式配置传播等所有 `run_and_commit` 调用方，
又不把来源查询计入主推送 SQL 棘轮。

### 4.3 save/prune 安全语义

`checklist_value_sources.save_and_prune`：

1. `recs` 非空时保存并取实际 `written`；
2. `written != len(recs)` 时记 warning、跳过 prune、返回实际值；
3. 保存完整或 `recs` 为空时才 prune；
4. prune 失败仍保留新值并 fail-open。

防止“新值没写成，旧值却被删”，并让 `sources_written` 不再假报。

## 5. SourceHealth

新模块 `e1_source_health.py` 在公式 GET 时只读计算：

```json
{
  "status":"fresh",
  "text":"E1 值来源已同步",
  "reason":"当前 213 条来源与底稿数据一致",
  "expected_count":213,
  "actual_count":213,
  "invalid_row_count":0,
  "source_updated_at":"...",
  "provenance_updated_at":"..."
}
```

算法：

1. 读取本底稿全部 `E1-%` response（含 `updated_at`）；
2. 调生产 `checklist_value_sources.records(..., "E1")` 得 expected；
3. 来源时间只取**真实计算输入 item**：`SPECS["E1"]` 的现金/调节表、银行明细，以及
   `e1_adjudication_values.adjudication_input_items()` 枚举的跨表合计、本地调整与大厅调整键；
   `E1-adj-rows` 是 provenance 输出身份，不是假装存在的 checklist 输入；
4. 按 `prune_prefixes` 查 actual provenance，比较完整 key 集、数值（容差 `1e-6`）、旧键，
   并用 actual 最旧更新时间对 source 最新更新时间；
5. 先检查银行行 id，异常优先为 `invalid`；
6. expected 非空而 actual 空为 `missing`；键值或时间不一致为 `stale`；
   两边空且无有效源为 `no_source`；完全一致为 `fresh`；查询异常返回 `unknown`。

时间判据不能用全部 `E1-%`，否则无关说明项保存也会假报 stale；也不能从 provenance 输出前缀反推，
否则真实的 E1-1 标量输入会漏掉。真库事务探针已分别证明：相关输入时间推进 ⇒ stale，
无关 E1 条目不参与 freshness。naive / aware / SQLite ISO 时间统一归一到 UTC。

### 5.1 E1 实例挂点

E1 沿用通用实例管线，不新增自定义 `instance_ops`：

- `formula_subjects.SUBJECTS["E1"].facts_loader` 指向 `e1_formula_instance.facts_loader`；
- loader 只读调用 source health，把结果放进 `Snapshot.facts["source_health"]`；
- 通用 `formula_instance.build_entries` 检测该 fact 后，给本次 E1 surfaced 条目附同一个 `source_health`。

前端从当前 surfaced rows 取第一个 `source_health`，在覆盖度条上方显示单一 alert：
`fresh=success`、`no_source=info`、`stale/missing=warning`、`invalid/unknown=error`。

## 6. 行 id 完整性

### 6.1 前端 canonicalizer

导出纯函数 `canonicalizeBankRowIds(rows)`：

- trim 后的第一个非空唯一 id 原样保留；
- 缺 id / 后续重复 id 用 `generateRowId(section, group)` 循环生成未占用 id；
- 返回新数组，不修改入参；二次调用结果不变。

`loadFromResponses` 在重算后 canonicalize；`persistToResponses` 保存前再 canonicalize 并更新内存，
保证任何程序化插行也被修复。默认合法真实项目不会产生保存差异。

### 6.2 后端写边界

新纯函数 `bank_row_identity_issues(raw)` 解析 JSON，返回 `invalid_payload / missing_id / duplicate_id`。
checklist batch-save 仅对非空的 `E1-bank-detail-rows` 调用（`null / ""` 保留为合法未填写态，`[]` 为合法空数组）；
在任何 UPSERT 前先预检整批，有问题返回结构化 422，因此坏项即使排在批次后部也不会先写前项。
不在通用 router 静默补 id，防止服务端生成与前端不可见的身份。

health 复用同一校验；provenance 层保留 seen 防御，避免旧坏数据生成冲突键。

## 7. 公开计算 API

在 `e1_calc` 把 `_parse_row_list` / `_normalize_bank_row` 提升为
`parse_row_list` / `normalize_bank_row`，内部调用方同步；旧私有名不保留。
`e1_bank_values` 本地处理 Mapping / 文本小逻辑，不再访问 `_as_dict` / `_js_truthy_str`。
前后端 parity 与 owned-key 守卫保护行为不变。

## 8. 文件与改动规模

| 域 | 主要文件 | 预计 |
|---|---|---|
| rich checks | `e1_extra_checks.py`, `bindings/e1.py`, `results.py`, `formula_instance.py`, `formula_values.py` | 约 150 行 |
| UI | `formulaSurfacedRowView.ts`, `FormulaManagerDialog.vue` | 约 60 行 |
| health | 新 `e1_source_health.py`, `e1_formula_instance.py` | 约 220 行 |
| 保存可靠性 | `checklist_responses.py`, `table_linkage.py`, `linkage_e1.py`, `engine.py`, `checklist_value_sources.py` | 约 100 行 |
| row id/API | `useE1BankDetail.ts`, 新 identity 模块, `e1_calc.py`, `e1_bank_values.py` | 约 120 行 |
| 测试/文档 | 后端/前端定向测试、旧 spec 归档 | 约 500 行 |

不新增依赖与迁移。生产改动约 650 行、跨前后端，故先立本 spec。

## 9. 风险、降级与切换点

| 风险 | 对策 / 降级 |
|---|---|
| rich status 破坏旧科目 | 只有 E1Binding opt-in；旧 bool 形状不加字段；未知形状读取降级 |
| 数据不足误进门禁 | `subject_checks` 继续过滤 rich not_executed，门禁回归钉死 |
| 健康检查增加 GET 延迟 | 单底稿两次定向查询；异常 fail-open 为 unknown；不扫全项目 |
| E1 保存变慢 | 来源刷新独立事务；失败不阻断，事件兜底；验收记录时延 |
| 推送后重建递归 | linkage 只写 provenance，不触发公式推送 / WORKPAPER_SAVED |
| row id 自动变化 | 只修非法 id；合法 id 原样且 canonicalizer 幂等 |
| 主文件行数门 | 新逻辑放伴生模块；大文件只加调用点 |

关闭点：若健康检查查询开销超预算，可只隐藏 UI alert，不撤销同步与安全写入；
若同步来源异常，事件兜底仍在，source health 会显示 stale/missing。

## 10. 验证

- 单元：协议、原因码、门禁兼容、health 五态、row id、save/prune 故障注入；
- 性质/变异：`ok=None` 不变 false、缺 check id 不变数据不足、保存失败不 prune、重复 id 不保留；
- 回归：候选与干净 HEAD 同选集失败集合差；新测试单列；
- PG：事务内制造 stale/missing/invalid 并回滚；真实项目只读 fresh 核验；
- 浏览器：真实 E1 公式中心显示“数据不足+原因”和“值来源已同步”，0 console / page / request error；
- 文档：旧 spec 需求裁决同步、归档、INDEX/CATALOG 守卫。
