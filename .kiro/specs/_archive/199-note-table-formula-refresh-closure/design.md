# 附注表结构、公式与自动刷新闭环 — Design

## 1. 权威源与数据流

### 单体附注

`项目模板口径 → 同口径底稿披露 builder → sync-from-workpaper → 审定数 formula_push → binding refill → note_formula_generator`

- 国企项目只使用国企底稿披露 sheet 与 `note_template_soe.json`。
- 上市项目只使用上市底稿披露 sheet 与 `note_template_listed.json`。
- `note_workpaper_sync_registry.json` 是 wp_code、章节和披露 sheet 的生成式登记真源。
- 公式推送读取 `trial_balance.audited_amount`，即未审数、AJE、RJE 和底稿审定调整后的结果。

### 合并附注

`company_code + year 企业树 → 单体 DisclosureNote 最终显示表 → 标题行库选表/认列 → 明细规则 → 叶子拉取 → 差额公式 → 后序子树汇总`

合并项目没有底稿披露表。底稿只通过单体附注最终投影间接进入合并链；差额节点只记录调整/抵销，汇总节点只加直接下级已保存数与差额。

## 2. ADR

### ADR-NTR-001：首次生成先建骨架

现有顺序先 headless/push 后 generate，首次生成时目标章节不存在。改为 `generate → prepare → headless → push → refill/formula`。刷新与全部刷新保留现有顺序。

### ADR-NTR-002：持久 stale 是 UI 真源

目录树增加 `is_stale/stale_source`。前端本地事件 Set 只作即时增量，初始值和刷新后状态必须从目录树重建，不能用 local-only dismiss 抹掉数据库事实。

### ADR-NTR-003：模板类型只信项目

生成端点校验请求模板类型与项目解析结果一致；自定义模板仍要求项目已绑定。底稿拉取、生成、目录过滤使用同一标准化口径。

### ADR-NTR-004：不改当前模板种子

2026-12-01 四版 Word 与两类种子同步检查无漂移，结构守卫通过。本次不重写 JSON 或 Word；只补运行链和映射正确性。任意多级 header IR、逐表视觉样式指纹列为后续治理，不夹带进入本次修复。

### ADR-NTR-005：映射规则按结构组闭合

结构指纹纳入 `occurrence/group/group_occurrence`，使 selector 语义不同的企业先拆组；`_pushed_row_id` 只用于 exact_id 建议、不进指纹。前端从 `group.source_rows` 生成 selector 集，一次请求提交全部结构组；后端在同一事务内逐组重读真实来源，并逐企业验证：

- selector 必须唯一命中；
- 来源行必须恰好处理一次；
- 请求 selector 不得指向不存在行；
- 同目标多来源必须全部为 `map_merge`。

保留 v1 `source_structure_hash`，避免无迁移地使现有绑定整体失效。若同 hash 的实体分组不同，逐实体闭合校验会拒绝并要求拆组/重新预览，不再静默漏行。

### ADR-NTR-006：三类公式明确分工

- `formula_push_rules`：审定数到底稿及附注主表；
- `note_formula_generator`：附注表内合计、比例、账面价值及用户公式；
- 校验预设：只输出检查结果，不写金额。

公式管理沿用有效层级与 CAS，不另建第二套编辑器。生成/刷新结束只调用统一附注公式执行器一次。

## 3. 主要改动点

- `DisclosureEditor.vue`：调整首次生成顺序。
- `note_workpaper_pull_service.py`：人工 0 保护。
- `disclosure_engine.py`、`useNoteTree.ts`、`useNoteStale.ts`：持久 stale 接回目录树。
- `disclosure_notes.py`：模板口径一致性校验；退役或委托已知错数旁路。
- `ConsolNoteMappingDialog.vue`：按结构组筛映射，一次请求提交全部组，显式 map_merge、绑定失败可见。
- `consol_note_mapping_rule_service.py` 与确认路由：selector 进入结构指纹、来源行闭合校验、批量确认同事务。
- 现有 Word/底稿/标题行库与公式管理测试：作为不变量回归，不修改正确基线。

## 4. 兼容与回滚

- 无迁移；现有 JSON、Word、公式定义和映射记录不重写。
- 新校验只影响后续确认/升版，既有已确认规则仍可读取；重新确认时必须满足闭合规则。
- 前端增加字段均为 additive；旧后端缺 stale 字段时按 false 兼容。
- 如映射校验阻断真实合法案例，返回逐行缺口明细，不允许降级为静默放行。


## 5. 最终语义收口

### ADR-NTR-007：生成 pending 是跨阶段粘性状态

`generate(defer_formulas=true)` 先标 `note_generate_pending`。headless 同步与 formula push 调用 `clear_note_stale(..., preserve_sources=[note_generate_pending])`，不得提前清除；仅 final refill 对成功章节清理。`pendingWpCodes`、请求错误或 headless failed 均让编排停止。

### ADR-NTR-008：完整性按实际计入企业判定

apply 输出 `incomplete_entities`。stale binding、确认绑定但来源不可读、未绑定且来源缺失/陈旧/不可读均保持 `mapping_incomplete`；`excluded` 与 `not_applicable` 是仅有的安全零贡献。前端 warning 并保持映射弹窗。

### ADR-NTR-009：结构组与模板口径单一来源

建议行带 `source_structure_hash`，后端建议、历史规则、自动映射和前端编辑均按 hash 隔离。同 hash 必须一次提交完整企业分区，旧单组确认端点返回 410。附注模板口径统一由 `note_template_type_resolver` 从 wizard basic_info 只读解析；生成引擎的显式写操作仍可按原流程回填 custom 快照。

### 验证证据

- 后端最终选集：407 passed；真实 PG 临时 schema 的 V/R 演练通过。
- 前端最终选集：139 files、1708 passed、3 skipped；关键映射/刷新复跑 54 passed。
- Word/种子、标题行库、写入所有权矩阵、INDEX/CATALOG、Ruff、行数门、`git diff --check` 与 Vite production build 均通过。
- 区域 vue-tsc 候选与基线错误集合相同，候选新增 0。
- 候选环境 `3092 → 9992`：健康检查通过、浏览器 console error 0；真实生成请求携带 `defer_formulas=true`；formula push 后 6 个 `note_generate_pending` 章节逐项保持；单组确认 410、重复企业批量确认 409，均未留下规则。