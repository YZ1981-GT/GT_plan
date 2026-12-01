# 公式可解释性与可运维性收口 — 设计

## 1. 现状实证（2026-12-01 现读，不引用历史文档）

实施前已逐处现读确认，下列是**代码事实**而非推测：

| 事实 | 位置 |
|---|---|
| 来源端点已返回 `run.error_summary`、`envelope.last_calculation`（含 `error_code`、`inputs`） | `routers/reports.py:204-281` |
| 前端 `ProvenanceAttempt` 接口未声明 `error_code` / `inputs`，`ProvenancePayload` 未声明 `run`，模板未渲染 | `components/report/ReportProvenanceTooltip.vue:55-80, 15-45` |
| 过期判定四条分支已存在但只返回布尔 | `report_freshness.py:is_effectively_stale` |
| `row_status()` 返回仅 `is_stale` / `calc_error` / `blank_reason` | `report_freshness.py:row_status` |
| 五个底稿求值调用方**均已**判 `errors` 后放弃取值 | `coordinator.py:188`、`wp_formula.py:522,1064`、`tier_a_seed.py:111`、`prev_wp_field.py:184` |
| 附注失败 run 只 `flush` 不 `commit`，随调用方回滚消失 | `note_formula_provenance.py:execute_with_run` except 分支 |
| 公式推送失败 run 另开事务 `commit`（正确样板） | `formula_push/persistence.py:record_failure` |
| 传播状态已返回 `retrying` / `gave_up` / `dead_letter` / `recent_failures[].outbox_id` | `formula_settings/propagation_status.py` |
| 前端仅 `state === 'running'` 续轮询；有 failed 时 `state='failed'` ⇒ 自动重试期间停止轮询 | `FormulaPropagationStatus.vue:refresh()` |
| 唯一派发口 | `ImportEventOutboxService.publish_one` |
| 公式菜单角色白名单缺 `eqcr` / `signing_partner`，而路由无权限 meta | `ThreeColumnLayout.vue:480`、`router/domains/system.ts:14-21` |

## 2. 决策记录

### ADR-FEO-01：过期原因在 `report_freshness` 内派生，不建第二套判据

`is_effectively_stale` 已按固定顺序走四条分支。新增 `stale_reason(row, formula, hash)`
**复用同一组分支**并返回首个命中的类别码；`is_effectively_stale` 改为
`stale_reason(...) is not None` 的薄包装，确保两者永不漂移。

否决方案：在 `row_status` 里重写一遍判定（两处判据必然漂移，memory 铁律「同一判据写了两份，
变异只改一份、守卫照绿」）。

### ADR-FEO-02：底稿求值的安全入口是薄封装，不改原函数签名

`evaluate_wp_formula_expression` 有 20+ 调用方（含 render 策略注入、函数支持矩阵声明），
改签名风险远大于收益。新增 `evaluate_wp_formula_value()` 薄封装：

```python
async def evaluate_wp_formula_value(db, **kwargs) -> tuple[Decimal | None, list[str]]:
    """errors 非空或未得数 ⇒ (None, errors)；安全是默认值。"""
```

五个写值调用方改调它。**行为逐值等价**：它们现在就是"有 errors 则不落值"，封装只是把这个
判断移进一个地方。

否决方案 A：把原函数返回类型放宽成 `Decimal | None`（会让未迁移调用方在算术处 TypeError 炸）。
否决方案 B：只加守卫不加封装（安全仍靠自觉，守卫只能发现不能预防）。

### ADR-FEO-03：附注失败留痕用独立会话，原事务那条任其回滚

照 `record_failure` 同形：`except` 分支里**不再**依赖原事务的 run 行（它会随回滚消失），
改为用 `async_session()` 新开会话插入一条 failed 记录并 commit。

去重由此自然成立：原事务回滚 ⇒ 只剩独立会话那条；原事务提交 ⇒ 需避免两条。处理方式见 §3.4。

### ADR-FEO-04：传播重试复用派发口，只改状态机入口

重试 = 把 `failed` 行的消费权归还（状态回 `pending`、清 `last_error`）后调
`publish_one`。不自写 `_deliver`，不绕 `_release_locks_before_deliver`。

死信重投 = 读 DLQ 行 → 用原 payload 重新 `enqueue` 一条公式域事件 → 标 DLQ 行 `resolved_at`。
不就地复活 DLQ 行（它已脱离 outbox 状态机）。

### ADR-FEO-05：分页只许加参数，不改默认返回量

发布记录与历史的现有调用方不传分页参数时，返回条数与现行默认（100 / 200）一致。
新增 `offset` 与 `total`，`limit` 保留现有上限校验。

## 3. 实现方案

### 3.1 R1 来源展示（纯前端）

`ReportProvenanceTooltip.vue`：

1. `ProvenanceAttempt` 补 `error_code?: string | null`、
   `inputs?: Array<{ kind?: string; key?: string; value?: unknown; source_ref?: string | null }>`。
2. `ProvenancePayload` 补 `run?: { error_summary?: string | null; status?: string; failed_rows?: number } | null`。
3. 新增三个 computed：
   - `errorCodeText`：`last_calculation.calculation_status !== 'succeeded'` 时取 `error_code`，
     无码显示「未记录错误码」。
   - `runErrorText`：`run.error_summary`，与单格错误码分行展示。
   - `inputRows`：`inputs` 前 12 项，`{ label: kind·key, value }`；超出给「另有 N 项」。
4. 模板：失败时增「失败原因」「运行错误」两行；输入摘要行下方展开逐项列表。
5. 截断与脱敏提示并存（现实现只在 `inputs_redacted` 时提示，`inputs_truncated` 只拼在摘要文本里）。

附注侧 `CellTraceDialog` 同口径展开，放在 R1 的第二步（它读 `note_cell_sources` 的
`provenance`，字段形状与报表一致）。

### 3.2 R2 过期原因（后端 + 前端）

`report_freshness.py`：

```python
STALE_REASONS = {
    "marked": "已标记待重算",
    "calc_version": "计算版本已升级",
    "definition_hash": "公式定义已变化",
    "formula_text": "公式文本已变化",
}

def stale_reason(row, effective_formula, definition_hash=None) -> str | None:
    """首个命中的过期原因；未过期返回 None。判定顺序与 is_effectively_stale 同一实现。"""
```

- `is_effectively_stale()` 改为 `stale_reason(...) is not None`（**唯一判据**）。
- `row_status()` 追加 `stale_reason` / `stale_reason_label`（未过期为 `None`）。
- `status_note()` 的「已过期」改「已过期（<中文>）」，无类别时仍为「已过期」。
- `ReportProvenanceResponse` 追加 `stale_reason` / `stale_reason_label`，端点透出。
- 前端过期提示改 `结果已过期：{label}`。

守卫：`stale_reason` 四类各一例 + `is_effectively_stale` 与 `stale_reason` 的等价性断言
（任一分支改动都会让等价性断言红）。

### 3.3 R3 安全求值入口 + 守卫

`wp_formula_eval_service.py` 末尾新增：

```python
async def evaluate_wp_formula_value(db, **kwargs) -> tuple[Decimal | None, list[str]]:
    value, errors = await evaluate_wp_formula_expression(db, **kwargs)
    return (None, errors) if errors or value is None else (value, errors)
```

五个调用方改造（**可观测行为不变**）：

| 调用方 | 改造前 | 改造后 |
|---|---|---|
| `coordinator.py::_eval` | 返回 `(value, errors)`，由 `eval_failed` 判 | 保持原样（`plan_batch` 需要 errors 原样参与 `scope_failures.detail`） |
| `wp_formula.py` 保存回填 | 求值后 `if eval_errors: evaluated_value = None` | 改调安全入口，删掉那行判断 |
| `wp_formula.py::_evaluate_tier_a` | `if errs: return None` | 改调安全入口 |
| `tier_a_seed.py` | `if errs: continue` | 改调安全入口，`value is None` 时 continue（日志保留） |
| `prev_wp_field.py` | `if errors: return PrevFieldValue(None, …)` | 改调安全入口，原因文案不变 |

`coordinator` 刻意不改：它把 `errors` 文本并入失败详情给用户看，换成安全入口会丢掉这段原因。
这属于"已正确消费 errors"，守卫按合规处理。

守卫 `backend/tests/formula_hub/test_wp_formula_eval_error_consumption.py`：

1. AST 扫全 `backend/app`，找出直接调 `evaluate_wp_formula_expression` 的函数；
2. 对每个调用点，要求同一函数体内出现对 errors 变量的消费（`if` 条件、`extend`/`append` 到
   返回值、作为实参传出、或并入字符串）；
3. 不满足的记入 `_UNCONSUMED_BASELINE`（棘轮，只许变短），并断言基线不虚高（基线项必须确实
   扫不到消费）；
4. 另断言：安全入口 `evaluate_wp_formula_value` 自身在 errors 非空时返回 None（行为判据，
   不只是静态扫描）。

变异靶点（磁盘注入，逐字节恢复）：
- M1 摘掉 `prev_wp_field.py` 的 errors 判断 → 守卫必红
- M2 摘掉 `tier_a_seed.py` 的 errors 判断 → 守卫必红
- M3 安全入口改成恒返回 value → 行为判据必红
- 阴性对照：只删一行注释 → 必须保持全绿

### 3.4 R4 附注失败独立留痕

`note_formula_provenance.py` 新增：

```python
async def record_run_failure(
    *, project_id, year, note_section, trigger, triggered_by, error,
) -> None:
    """原事务回滚后另开会话记失败 run；留痕失败不掩盖原异常。"""
```

`execute_with_run` 的 `except` 分支改为：

1. 原事务内那条 run（若已建）**不再**改状态（它要么随回滚消失，要么由步骤 2 的标记避免重复）；
2. 调 `record_run_failure(...)` 用 `async_session()` 独立写入并 commit；
3. 原异常照常 `raise`。

**去重**（验收标准 R4.3/R4.4）：独立会话写入时带 `error_summary` 前缀与原 run 的 `id`
（`detail` 里记 `superseded_run_id`）；同时把原事务内那条 run 的 `status` 保持 `running`
不动 —— 若调用方提交，它会以 `running` 留存（表示"这次执行没有正常收尾"），与独立会话那条
`failed` 不构成两条 failed。`ck_note_formula_run_status` 允许 `running`，无需迁移。

判据（真实事务行为，不是 mock）：
- 用例 A：body 抛异常 + 调用方 `rollback()` → 查到恰 1 条 `failed`。
- 用例 B：body 抛异常 + 调用方 `commit()` → `failed` 恰 1 条（另有 1 条 `running`，不算 failed）。
- 用例 C：`record_run_failure` 自身抛异常 → 原异常类型与消息不变（不被留痕异常替换）。
- 变异：删掉 `record_run_failure` 调用 → 用例 A 必红。

### 3.5 R5 传播重试与死信

后端 `backend/app/services/formula_settings/propagation_retry.py`（新）：

```python
async def retry_failed(db, project_id, *, outbox_ids=None, user_id=None) -> dict
async def requeue_dead_letters(db, project_id, *, dlq_ids=None, user_id=None) -> dict
```

- `retry_failed`：按 `propagation_status._filters` 同一组条件选 `status='failed'` 行
  （强制 `project_id` + `event_type=FORMULA_CONFIG_CHANGED` + `payload.origin=ORIGIN`），
  指定 `outbox_ids` 时取交集 —— 不属于本项目的 id 直接拒绝（不静默跳过）；
  归还消费权（`status=pending`、`last_error=None`，**不动** `attempt_count`）后逐条
  `ImportEventOutboxService.publish_one`。
- `requeue_dead_letters`：读未处理 DLQ 行 → `DurableEventOutboxService.enqueue` 同 payload →
  标 `resolved_at` / `resolved_by`。
- 两者都写审计（`formula.propagation_retried` / `formula.dead_letter_requeued`，含条数与 id）。

路由 `routers/formula_settings.py` 追加（项目级，`require_project_access("edit")`）：

```
POST /api/projects/{project_id}/formula-settings/propagation/retry
POST /api/projects/{project_id}/formula-settings/propagation/dead-letters/requeue
```

前端 `FormulaPropagationStatus.vue`：

1. 续轮询判据改为 `state === 'running' || (status.retrying ?? 0) > 0`（R5.5）；
2. 失败表格加「重试」列（单条）+ 面板底部「重试全部失败」；
3. `dead_letter > 0` 时显示「重新入队」按钮；
4. 新增 `canEdit` prop（宿主传 `!formulaReadOnly`），只读时不渲染写操作按钮。

### 3.6 R6 只读与角色

- `FormulaManagerDialog.vue`：把现有 `formulaReadOnly` 绑到按钮 `:disabled`，并给 `title`
  说明原因。涉及：新增公式、保存、应用自动运算、表格「编辑」列、「恢复全局」。
  `guardFormulaMutation()` 保持不动（纵深防御）。
- `ThreeColumnLayout.vue:480`：`roles` 追加 `eqcr`、`signing_partner`。
- 守卫：组件测试断言只读时上述按钮 `disabled`；菜单角色集合与路由可达性对拍
  （路由无 permission meta ⇒ 菜单不得比路由更窄）。

### 3.7 R7 分页

- 发布记录：`GET /api/formula-settings/publishes` 追加 `offset`（≥0），返回
  `{ items, total, limit, offset }`；`list_publishes` 相应返回总数。
  现有调用方不传 `offset` 时与现行一致。
- 公式变更历史：`GET /api/formula-audit-log/{pid}/{year}` 追加 `offset`，返回体从裸数组改为
  `{ items, total, limit, offset }` —— **这是破坏性变更**，须同步改前端 `FormulaHistoryTab`
  并保留对裸数组的兼容读法（后端先发、前端同批）。
- 上限：`limit ≤ 200`（历史）/ `≤ 200`（发布记录），超出 422。

### 3.8 R8 陈旧残留清理

脚本 `backend/scripts/fix/clear_stale_report_calc_errors.py`：

1. 现算校验：当前全部 `report_config`（未删）中 `'发生额'` 写法条数必须为 0，否则中止
   （说明这不是陈旧残留而是现行定义问题）；
2. 选行：`calc_error LIKE '%列名「发生额」未注册%'`；
3. 项目白名单校验：命中行所属项目必须是 `甲测试有限公司_2098` 与
   `【测试】安徽链路复刻有限公司_2025` 两个，出现其他项目即中止；
4. 备份：`row_to_json` 全文写 `backend/backups/stale_calc_error_<ts>.json`；
5. 处置：这些行已 `is_stale=true`，只清 `calc_error`（置 NULL），**不改金额**、不改 stale；
6. 默认 dry-run，`--apply` 才写，附 `--check` 复核残留为 0。

## 4. 验证计划

| 批次 | 内容 | 验证 |
|---|---|---|
| 批 1 | R3 + R4 | 后端用例（含真实事务回滚）+ 4 个变异靶点 + 阴性对照 |
| 批 2 | R1 + R2 | 后端 `stale_reason` 等价性 + 前端 tooltip 组件测试 + 2 个变异 |
| 批 3 | R5 + R6 + R7 | 端点级用例（鉴权 + 跨项目拒绝）+ 轮询判据测试 + 禁用态测试 + 变异 |
| 批 4 | R8 + 收口 | 真库 dry-run → 用户放行 → `--apply` → `--check`；全量回归差集 |

**回归纪律**：每批对同一组文件在干净 HEAD worktree 跑一次基线，按失败集合做差集，
新增必须为 0。全量 `vue-tsc` 用 40GB 堆与 HEAD 对比（added 必须为 0）。

**不做的验证**：不启动主实例、不改共享库 schema、R8 之前不写任何真库数据。

## 5. 待拍板

1. R7 公式变更历史返回体从裸数组改为分页信封是破坏性变更。若不接受，退化方案 =
   只加 `offset` 参数、返回体仍为裸数组（前端无法显示总数，只能"还有更多"）。
2. R8 `--apply` 需用户明确放行后执行（涉及真库写入，即便只动测试项目）。
