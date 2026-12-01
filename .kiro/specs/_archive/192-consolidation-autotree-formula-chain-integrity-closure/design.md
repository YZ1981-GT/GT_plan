# 合并自动树与公式全链路一致性收口 — 设计

## 1. 设计目标

本轮不重写合并模块。既有核心方向正确：项目三码是树真源，三角色节点是计算投影，`elimination_entries` 是差额唯一金额源，`CalcBasis` 是合并试算/报表/附注共同内核，四表与单体公式推送已事件化。

本轮只修四类真实断点：

1. 合并模块仍允许拖拽改集团关系，且树刷新/节点切换存在陈旧上下文。
2. `requested_actions` 被持久化但执行器忽略，运行中输入变化又会先写成功结果再标 stale。
3. 单体复杂披露 builder 仍只在页面或手工 headless 刷新时运行，四表事件无法无人开页完成全链。
4. 通用模板仍暴露四条不存在实现的直写入口，绕开权威链且带 `year or 2025`。

## 2. 现状到目标差距

| 领域 | 当前实现 | 本轮目标 |
| --- | --- | --- |
| 自动树 | 后端实时推导正确；合并总览仍可拖拽 PATCH 上级 | 合并模块只读，修改统一回项目模块 |
| 自引用 | 前端弹窗确认，后端只提示；批量只有 warning | 服务端确认合同，批量计划绑定确认 |
| 节点联动 | 大部分已接；删节点不回根、报表类型时序错、附注双订阅 | 单一冻结上下文与一次加载 |
| 合并推送 | 四步内核正确；actions 不生效；post-vector stale 补偿缺失 | 局部动作真执行、完整运行资格明确、stale 精确补偿 |
| 单体全链 | TB 事件自动 formula_push；复杂披露靠页面/手工 Node | TB 事件创建耐久复合 headless 任务 |
| 通用导入 | 四类幽灵直写路径仍可达，逐行 AttributeError 被吞 | 410 退役并移除 UI，保留专用入口 |

## 3. 架构决策

### ADR-CAFC-001：企业树是只读派生投影

- 继续以 `projects` 三码和 `relation_to_parent` 为唯一主数据。
- 合并模块只展示、筛选、下钻和触发计算，不写集团关系。
- `ConsolidationHub.vue` 移除 `draggable`、`allowDrag`、`allowDrop`、`onNodeDrop` 和 PATCH 调用。
- 节点菜单增加“去项目基本信息修改集团关系”；批量修改仍使用当前树导出回导。
- 后端 `PATCH /parent-code` 保留给项目模块/兼容调用方，不因移除合并 UI 而删除。

### ADR-CAFC-002：自引用确认是请求合同，不改项目表

新增确认值：

```text
none | self_top | self_ultimate
```

- `BasicInfoSchema.group_relation_confirmation` 为可选字符串。
- `prepare_group_fields()` 在规范化三码后计算既有 `self_reference_kind`：
  - 无自引用：确认值必须为空；
  - `top`：必须为 `self_top`；
  - `ultimate`：必须为 `self_ultimate`；
  - 缺失返回 428 `GROUP_RELATION_CONFIRMATION_REQUIRED`；不匹配返回 409。
- `BasicInfoStep` 沿用现有确认框，确认后把值随保存请求发送；回填时从 `wizard_state.steps.basic_info.data` 恢复，不再用“只要已保存就视为确认”。
- 确认字段随 `BasicInfoSchema.model_dump()` 保存到 `wizard_state`，无需迁移，也不加入 `projects` 列。

批量侧：

- `analyze_batch()` 生成 `dependencies.self_reference_confirmations`，元素为 `{company_code, kind, row_numbers, message}`。
- `BatchValidateResponse.summary` 增 `confirmation_required` 计数，状态接口原样返回。
- `BatchApplyRequest.confirmed_self_reference_codes` 是排序去重后的企业代码列表。
- apply 在年度锁和库存重验前比较“计划要求集合 == 请求确认集合”；缺项、多项或计划变化均 409。
- 回执与关系审计记录确认代码；Excel 列不变，模板版本不变。

### ADR-CAFC-003：节点切换只提交一个上下文

`ConsolidationIndex` 的当前上下文为：

```ts
{ projectId, year, nodeKey, reportType, noteSection, variant }
```

关键规则：

1. `loadGroupTree()` 先构建 fresh root，再解析旧 key。
2. 旧 key 不存在时调用同一个内部 `commitCurrentNode(root, reload=false)`，同时更新 `selectedNode/currentConsolEntity/noteEntity` 并广播。
3. 树加载函数不直接触发右侧重复请求；树提交后由当前 Tab 恰好刷新一次。
4. `onConsolTreeSelect` 若携带 reportType，先赋值再 `setCurrentNode`；同节点/同 Tab 也只读取一次。
5. `consol-catalog-select` 由父组件持有；`ConsolNoteTab` 删除全局订阅，只暴露 `onNoteNodeClick`。

### ADR-CAFC-004：空 actions 表示完整运行

`requested_actions` 的稳定语义：

| operation_type | actions | 语义 |
| --- | --- | --- |
| push | `[]` | 完整四步 |
| push | `["notes"]` | 仅合并附注 |
| push | 其他/混合 | 安全执行完整四步并记录 warning |
| refresh_all | 任意 | 完整 refresh_all |

queued 合并时，只要任一请求是完整运行，合并结果 actions 必须为空；仅两个局部请求才取并集。这样局部任务永远不能降级完整任务。

### ADR-CAFC-005：运行成功广播延迟到版本校验后

`push()` 当前逐步提交后立即写 `ConsolPushRun` 并广播，runner 随后才比较 post vector。改为：

1. `push(..., defer_broadcast=True)` 在 operation 路径只返回 `PushResult`，不广播成功。
2. runner 比较 post vector。
3. 未变化：完成 operation 后广播 `consol.pushed`。
4. 已变化：执行 `consol_operation_stale_service.compensate()`，提交后完成 operation=stale，并广播 `consol.push_stale`。
5. legacy 非 operation 调用继续由 `push()` 自行广播，保持兼容。

stale 补偿按本次结果引用精确执行：

- 所有本次实际完成 trial 的目标：`consol_trial.is_stale=true`。
- `report_run_ids`：`report_generation_run.status='stale'`。
- 当前报表行仅在 `financial_report.run_id == 本次 run_id` 时标 stale，防止误伤新 run。
- 所有本次执行 notes 的目标：使用新原因 `input_version_changed` 标记 `consol_note_data`。
- 历史 run、树版本和审计记录保留，不删除。

完整运行资格由 helper `is_full_operation_request()` 单一判断。签字、快照、归档、交付 readiness 查询最近成功 operation 时必须同时满足：完整请求、operation succeeded、被 operation 精确引用的 succeeded report run。

### ADR-CAFC-006：单体离屏刷新是一个复合耐久任务

新增 platform job operation：

```text
note_headless_refresh
```

执行顺序固定：

```text
prepare → applicable HEADLESS_PROVIDERS → formula push → final note formula refresh
```

不拆成两个 job，避免 builder 和 formula push 并行。复用 `tools/headless-disclosure`；Python 不复制任何披露 builder。

触发规则：

- `TRIAL_BALANCE_UPDATED` 单体项目创建/合并任务。
- `WORKPAPER_SAVED` 保持现有单底稿即时 formula push，不触发全项目 headless，避免保存回环和过度开销。
- 合并项目继续走 `consol_operation`，不进入本任务。
- 任务 key 优先使用 durable outbox 的 `extra.__event_id`；缺失时使用 `batch_id`；仍缺时生成本次事件 UUID。

合并规则：在项目年度 advisory lock 下，已有 queued 时合并来源事件与科目；已有 running 时最多保留一条 queued 补跑。worker 每次读取最新数据库值，因此不保存 TB 载荷快照。

自动任务身份：

1. `EventPayload.actor_id` 新增可选字段；能确定操作者的发布方必须填写。
2. 无操作者时，按 `project.created_by → 当前项目 active manager/partner` 顺序寻找仍在册且具 edit 权限的用户。
3. 找不到授权主体时任务失败并发 `sync.failed`；绝不使用全局 admin。
4. job 审计同时记录 `source_event=TRIAL_BALANCE_UPDATED` 和 `authorization_subject`，不把授权主体伪装成点击人。

执行器改造：

- `run_headless_refresh(strict=True, cancel_check=...)`。
- strict 模式把 provider failed、push error、最终公式错误映射为异常；manual/locked/ownership 跳过只计数。
- 每 1 秒检查 lease/cancel；失去围栏立即终止整棵 Node 进程。
- PG advisory lock 跨 worker 串行同一项目年度。
- 构建 manifest 校验保持在任何 HTTP 请求之前。
- platform worker 注册 executor；结果只存计数、失败摘要、manifest 摘要，不存业务正文。

事件 handler 在 job 成功入队后不再即时 `_push()`。入队失败发 `sync.failed`；不得回退到只跑 formula push 后却报告完整成功。

### ADR-CAFC-007：退役幽灵通用导入，不补不存在的 upsert

`ReportEngine.upsert_report_cell`、`DisclosureEngine.upsert_note_row`、`WorkingPaperService.upsert_wp_row`、`TrialBalanceService.upsert_trial_balance_row` 均不存在。补这些方法会重新打开权威旁路，因此：

- 把 `report/disclosure_note/workpaper/trial_balance` 加入 `_RETIRED_IMPORTS`。
- validate/import 在读文件和写数据库前返回 410。
- `/types` 返回 `writable=false`、`retired_reason`、`replacement`。
- 前端移除四个 `UnifiedImportDialog`；保留专用 `WpImportDialog`、四表 v2、调整和人员导入。
- `_dispatch_import()` 删除四个分支和四个死函数；`year or 2025` 删除，调整导入显式要求 year。

## 4. 后端改动

### 4.1 树与确认

- `models/audit_platform_schemas.py`：确认字段与校验枚举。
- `services/group_links.py`：`validate_group_confirmation()`，在 create/update 共用入口调用。
- `services/project_wizard_service.py`：确认随 wizard_state 持久化。
- `services/batch_project_plan.py`：计划确认清单。
- `services/batch_project_execution.py`：apply 集合相等校验与回执。
- `routers/batch_project.py`：请求 DTO 自动生效，不新增端点。

### 4.2 operation 与 stale

- `consol_operation_service.py`：actions helper、full 吸收规则、状态回执、完整运行查询。
- `consol_push_service.py`：可选步骤、affected targets、延迟广播。
- `consol_operation_runner.py`：消费 actions、post-vector 分支和广播。
- 新建 `consol_operation_stale_service.py`：精确补偿。
- `consol_report_run_service.py`：按 run id 标 stale。
- `consol_note_stale_state.py`：新 stale reason。
- readiness/snapshot/archive/signoff 消费方改用完整运行 helper。

### 4.3 单体复合任务

- `models/audit_platform_schemas.py`：`EventPayload.actor_id`。
- `formula_push/triggers.py`：TB 事件改为入队复合任务；WORKPAPER_SAVED 保持原行为。
- 新建 `note_headless_refresh_job.py`：入队合并、actor 解析、状态摘要。
- 新建 `note_headless_refresh_job_executor.py`：platform job executor。
- `note_headless_refresh_service.py`：strict、取消、lease 围栏、跨进程锁。
- `platform_job_worker.py`：注册 executor。
- Node `entry.ts/run.mjs`：strict 退出语义与结构化结果，不改 provider 业务算法。
- startup/health：显示构建 manifest 新鲜度和最近失败。

### 4.4 导入治理

- `routers/import_templates.py`：退役清单、types 元数据、删除死分发。
- `import_template_service.py`：保留模板定义供历史文件查看，不再宣称可写。
- 前端四个页面删除通用导入入口；WorkpaperList 保留专用底稿导入组件。
- 增 AST 守卫，禁止四个不存在的 `upsert_*` 名称回归。

## 5. 前端改动

### 5.1 自动树只读化

`ConsolidationHub.vue`：

- 移除拖拽属性和全部 reparent 逻辑。
- 工具栏显示“企业树由项目基本信息自动生成”。
- 节点操作提供“进入项目”“修改企业信息”；后者跳向导基本信息。
- 批量导入/当前树回导入口保留，因为它们属于项目主数据维护。

### 5.2 联动修复

`ConsolidationIndex.vue`：

- 抽 `commitResolvedNode()`；树刷新找不到当前 key 时回根并一次刷新。
- `onConsolTreeSelect` 先写 reportType，再切节点。
- 父组件成为唯一 catalog 订阅者；子组件只接 props/公开方法。
- 缓存清理按完整 scope key；树换根后清旧节点缓存。

`ConsolNoteTab.vue`：

- 删除 `consol-catalog-select` 全局订阅。
- 保留请求 guard、CAS、manual/locked 和多级表头逻辑。
- 为四版模板增加与权威列树的逐表对拍，不重写解析器。

### 5.3 确认 UI

- `BasicInfoStep` 确认后设置 `group_relation_confirmation`；三码变化立即清除旧确认。
- `BatchImportDialog` 在确认执行页显示需确认企业清单；全部勾选后才允许 apply。
- 暂存恢复同时恢复确认选择；计划变化后旧确认无效。

## 6. API 契约变化

### 6.1 基本信息

```json
{
  "group_relation_confirmation": "self_ultimate"
}
```

缺确认：HTTP 428，`error_code=GROUP_RELATION_CONFIRMATION_REQUIRED`，回执带 `required_confirmation` 和规范化三码。

### 6.2 批量 apply

```json
{
  "validation_id": "uuid",
  "idempotency_key": "uuid",
  "confirmed_self_reference_codes": ["9111..."]
}
```

状态/预校验新增：

```json
{
  "summary": {
    "confirmation_required": 1,
    "self_reference_confirmations": [
      {"company_code": "...", "kind": "ultimate", "row_numbers": [2]}
    ]
  }
}
```

### 6.3 operation 状态

`operation_payload` 新增：

```json
{
  "requested_actions": ["notes"],
  "is_full_run": false
}
```

### 6.4 通用导入类型

```json
{
  "type": "trial_balance",
  "writable": false,
  "retired_reason": "试算表由四表和调整分录自动生成，禁止直接导入覆盖",
  "replacement": "/api/ledger-import-v2/..."
}
```

## 7. 数据库与迁移

计划不新增业务表和迁移：

- 确认事实存现有 `wizard_state` / batch plan JSONB。
- operation actions 已存在 `request_payload`。
- stale 所需列已存在；只扩 reason 枚举文本。
- 自动任务复用 `platform_jobs`。

若实施中发现数据库 CHECK 限制新 platform operation，不修改历史迁移，按磁盘、远端、共享库三路现取新 V/R 迁移号。

## 8. 测试设计

### 8.1 树与确认

- 纯函数：standalone 不生成三角色；consolidated 恰生成三角色；母分递归与直接子节点恒等式。
- API：self_top/self_ultimate 缺确认 428、错确认 409、正确确认落 wizard_state。
- 批量：计划要求集合、缺项、多项、计划重放、关系 CAS、确认回执。
- 前端：合并树无 draggable/PATCH；确认值随请求；批量勾选恢复。

### 8.2 联动

- 挂载 `ConsolidationIndex`，真实触发中栏事件。
- 树刷新删当前节点：父/中栏/试算/报表/附注都回根且各只请求一次。
- 查看报表：请求参数使用新 node + 新 reportType。
- catalog 点击：章节模板和数据各只加载一次。
- 四版模板列树逐表对拍。

### 8.3 operation

- actions canonical/merge 判定表，含 `notes + full = full`。
- notes-only 只调用 notes；full 顺序保持四步；未知 action 不少跑。
- stale PG 用例：在 push 与 post-vector 之间修改每个 guard key，断言 trial/report run/current rows/note stale。
- 并发阴性对照：新 run 先完成后，旧 operation 补偿不得标旧新 run。
- readiness/signoff：notes-only 或 stale operation 不能满足正式门。
- 变异：删除 action 传递、改 full 吸收、漏任一补偿、提前广播均精确打红。

### 8.4 单体耐久链

- 同一 durable event 重放只建一个 job；运行中多个事件最多一个补跑。
- 正确顺序 `prepare → builders → push → refresh`；旧即时 push 不并行。
- 合并项目/错年度/归档/无 actor 不执行并如实失败。
- provider failed、push error、formula error 不得 succeeded；保护性 skipped 可成功。
- lease 丢失或取消杀子进程；旧 claimant 不再写请求。
- build manifest 变异在零 HTTP 请求前失败。
- 复用 manual/locked/ownership 保护套件从 durable executor 入口重跑。
- TestClient 真事件注册 + platform worker + 测试 DB 全链，不在测试里手工重写相邻阶段。

### 8.5 导入

- 四类 validate/import 参数化 410，断言未读上传体、未写 DB。
- types 元数据与前端可见入口对拍。
- 调整、staff、四表 v2、WpImportDialog 正向路径继续通过。
- AST 守卫禁止四个幽灵 upsert 名称。

## 9. 浏览器与数据验收

1. 使用 2098【测试】集团：核对根母公司、北京分公司、甲公司及上海分公司的自动层级和节点名称。
2. 依次点击合并户、差额户、母公司户、本部/分公司/子公司，核对右侧请求的 node_key 和可见内容。
3. 录入并审批一笔平衡抵销分录，等待 operation，核对合并试算、报表差额和附注差额同源；随后撤销并恢复。
4. 使用【测试】单体项目，在不打开底稿/附注页面情况下触发 TB 变化，等待 platform job，核对底稿披露与附注更新。
5. 所有写入先全表快照，结束后走正式 API 恢复；只用 PG 做只读对账。
6. 浏览器 console/page error 为 0；请求数与参数满足上述判据。

## 10. 影响面与 ROI

预计改动：后端 18~24 个文件、前端 10~14 个文件、测试 12~18 个文件、spec/索引 4 个文件；预期零迁移。

| 交付单元 | 收益 | 风险 | 决策 |
| --- | --- | --- | --- |
| 自动树只读 + 联动修复 | 消除用户二次维护和错节点显示 | 低 | 必做 |
| 确认合同 | 三码全等可审计，批量不漏确认 | 中 | 必做 |
| actions + stale 补偿 | 防局部任务冒充全量、陈旧结果被发布 | 高 | 必做，先单元/PG 后接 UI |
| durable headless | 真正无人开页完成披露链 | 高 | 必做，复用现成 Node 与 platform_jobs |
| 退役幽灵导入 | 消除假成功和权威旁路 | 低 | 必做，不复活死 API |

风险控制：每个高风险单元独立提交前候选测试；不改共享 PG schema；功能开关只用于回滚，默认目标态开启；失败必须可见，不以旧即时链静默降级。

## 11. 交付顺序

```text
A 树/确认 → B 联动 → C operation actions → D stale 补偿
                               ↘ E durable headless → F 导入退役
A~F → PG/浏览器全链 → PR 合入 dev1.0 → 清理隔离
```
