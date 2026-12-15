# 设计：公式管理数据中枢收口

## 1. 现状核对（2026-12-07 现读代码）

| 环节 | 写入函数 | 触发 | 来源记录 |
|---|---|---|---|
| 四表 → 未审数 | `TrialBalanceService.recalc_unadjusted` | `DATA_IMPORTED` / `LEDGER_DATASET_ACTIVATED` / `MAPPING_CHANGED` | 无 |
| 调整 → 调整列 | `recalc_adjustments` + `recalc_audited`（审批同事务） | 审批 / 撤回 / CRUD 事件 | 无 |
| 底稿 → 审定数 | `tb_audited_writer.publish_rows` / `write_audited_row` | 发布门（人工确认） | 无 |
| 试算表 → 报表 | `ReportEngine.regenerate_affected` | `TRIAL_BALANCE_UPDATED` | `financial_report.provenance` |
| 试算表 → 底稿 / 附注 | `formula_push.engine`（81 码） | `TRIAL_BALANCE_UPDATED`（离屏任务）/ `WORKPAPER_SAVED` | `formula_push_state.provenance` |
| 报表 → 附注 | `DisclosureEngine.update_note_values` | `REPORTS_UPDATED` | 附注 `_formula_provenance` |

两套刷新：
- `DraftRefreshOrchestrator`：范围勾选、PG 事务咨询锁、幂等、快照回滚；路由 `require_role(partner, admin)`。
- `ChainOrchestrator`：五步 + 依赖补齐；锁是进程内 `asyncio.Lock`；执行记录事后写；SSE 回调在
  `execution_id_holder` 赋值前全部丢弃（前端只能靠轮询）。

D~N 审定表：后端推送只写单值锚点和审定合计（`balance_adj_extract.AUDITED_SOURCES` 逐码声明前端行清单键）；
审定表分类行由前端组合函数定义（如 H1 `H1_FA_CATEGORIES` 固定分类 + TB 子科目预填），与明细表 `H1-2-rows`
只做合计交叉核对。

## 2. 统一刷新（R1）

新模块 `backend/app/services/formula_hub/refresh.py` + executor `formula_hub/refresh_executor.py`（operation
`formula_hub_refresh`），路由 `backend/app/routers/formula_hub.py`。

步骤（顺序即执行顺序）：

| 步骤键 | 实现 | 依赖 |
|---|---|---|
| `recalc_tb` | `ChainOrchestrator._step_recalc_tb` | — |
| `generate_workpapers` | `ChainOrchestrator._step_generate_workpapers` | recalc_tb |
| `generate_reports` | `ChainOrchestrator._step_generate_reports` | recalc_tb |
| `generate_notes` | `ChainOrchestrator._step_generate_notes` | generate_reports |
| `link_workpapers` | `formula_hub.table_linkage.run_linkage`（R5） | recalc_tb |
| `push_formulas` | `ChainOrchestrator._step_push_formulas` | recalc_tb |
| `apply_runtime` | `DraftRefreshOrchestrator.generate(scopes=...)` | — |
| `refresh_notes` | `note_disclosure_refresh_service` 全部章节按底稿刷新 | push_formulas |

执行模型：每步一个会话 + 提交（步骤间结果不互相回滚）；整个任务持
`pg_advisory_lock(hashtextextended('formula_hub_refresh:{pid}:{year}'))` 会话级锁（SQLite 跳过），拿不到即
任务失败「项目正在刷新」。幂等交给 `platform_job_service.create_or_get_job`（请求哈希 = 步骤 + 年度 + 范围）。
进度：每步开始 / 结束调 `report(current, total, message, stage)`；步骤明细写进 `result_ref.steps`。

旧入口：`execute-full-chain` 创建同一任务并返回 `{execution_id: job_id, status, job_id}`；
`draft-refresh` 与其回滚端点改为项目 edit（删 `require_role`）；前端 `useChainExecution` 改轮询中枢任务，
`GtRefreshScopeDialog` 改提交中枢任务（勾选范围 → `apply_runtime` 的 scopes）。

## 3. 值来源入库（R2）

迁移（号实施时现取）：

```sql
CREATE TABLE IF NOT EXISTS formula_value_run (
  id UUID PRIMARY KEY, project_id UUID NOT NULL, year INT NOT NULL, domain VARCHAR(32) NOT NULL,
  trigger VARCHAR(64) NOT NULL, triggered_by UUID NULL, status VARCHAR(16) NOT NULL DEFAULT 'succeeded',
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ NULL, summary JSONB NULL);
CREATE TABLE IF NOT EXISTS formula_value_provenance (
  id UUID PRIMARY KEY, project_id UUID NOT NULL, year INT NOT NULL, domain VARCHAR(32) NOT NULL,
  value_key VARCHAR(512) NOT NULL, value JSONB NULL, provenance JSONB NOT NULL,
  run_id UUID NULL REFERENCES formula_value_run(id) ON DELETE SET NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (project_id, year, domain, value_key));
```

键格式：`tb:{company}:{code}:{unadjusted|wp_adjustment|audited}`、`adjustment:{company}:{code}:{aje|rje}`、
`wp:{wp_id}:{item_id}[:{row_id}:{field}]`。

记录器 `formula_hub/value_provenance.py`：
- `record_tb_components(db, project_id, year, company_code, account_codes, components, trigger)`：一次查询取
  叶子余额（与 `recalc_unadjusted` 同一过滤：`get_active_filter` + `leaf_condition` + `resolved_standard_code`）、
  一次查询取已审批分录组（与 `recalc_adjustments` 同口径，另按 `entry_group_id` 分组），按科目组装 `InputAtom`，
  `build_attempt` + `advance_final_value` 后批量 upsert；整段在 `begin_nested()` 里，失败记降级日志不上抛。
- 定义身份：`definition_identity(kind="tb_rule", layer="system", source_id="trial_balance:{component}",
  snapshot={"rule": 口径说明文本})`。
- 调用点：三个 recalc 函数末尾（各记自己的分量 + 审定数）、`publish_rows` / `write_audited_row` 之后
  （底稿调整 + 审定数，取数明细为发布来源）。

## 4. 统一来源查询与链路状态（R3 / R4）

`formula_hub/source_service.py` 按域分派：

| 域 | key | 来源 |
|---|---|---|
| tb / adjustment / wp | 值键 | `formula_value_provenance` |
| report | `{report_type}:{row_code}` | `financial_report.provenance` |
| push | addr_id | `formula_push_state.provenance` |
| note | `{section}!{target}` | `disclosure_notes.table_data._formula_provenance` |

`upstream` 由 `InputAtom` 推出：`TB_BALANCE` → 四表叶子（ledger 穿透链接）、`ADJUSTMENT` → 分录组、
`TB_COMPONENT` / `TB`（报表取数 `trial_balance:{code}`）→ `tb:*` 键、`WP_ROW` → `wp:*` 键。

`chain-status`：未审数（试算表行数 + 最近 `tb` 运行）、调整（已审批分录组数 + 待审批数）、审定（发布确认数）、
报表（`report_generation_run` 最近一次 + `is_stale` 计数）、底稿（`prefill_stale` 计数 + 推送最近运行 +
关联未覆盖数）、附注（`is_stale` 计数 + 最近 `NoteFormulaRun`）。

前端：`components/formula/panels/FormulaHubPanel.vue`（链路状态 + 刷新 + 任务进度）、
`components/formula/panels/FormulaValueSourcePanel.vue`（来源面板，复用 `utils/provenanceDisplay.ts`）；
公式管理只加一个页签与挂载点（文件已超行数门，逻辑全部在新组件）。

## 5. 审定表与明细表关联（R5）

注册表 `backend/data/wp_table_linkage.json`（每码一条）：

```json
{"wp_code": "H1",
 "detail": {"item_id": "H1-2-rows", "group_field": "category", "normalizer": "fa_category"},
 "blocks": [{"item_id": "H1-1-cost-rows", "row_id_prefix": "row-c-",
             "sum": {"detailEnd": ["costEndAud", "originalCostEnd"], "detailBegin": ["costBegin"]}},
            ...],
 "fill_empty": {"unadjusted": "detailEnd", "beginBalance": "detailBegin"}}
```

引擎 `formula_hub/table_linkage.py`：
1. 读明细行清单（`checklist_responses.remark` JSON），按分组字段（经归一化器）分组求和（字段候选按顺序取第一个出现的）。
2. 对每个审定块：读现有行；缺少的分组补行（`rowId = prefix + 分组`、`isEditable: true`）；为每行写
   `detailAmount` / `detailBegin` 与 `detailDiff = audited − detailAmount`、`detailMissing`（明细无此分组）；
   行全空（与前端 `rowEmpty` 同判据：期初、借、贷、未审、AJE、RJE 全 0）才按 `fill_empty` 补值。
3. 内容不变不写（按规范化 JSON 比较）；写入记 `wp` 域来源。

前端只读这些新字段（显示「明细合计 / 差异」），不再自行推导写回。

## 6. 附注动态行（R6）

现状核对后不重做：`_archive/198-disclosure-dynamic-rows-from-workpaper` 已交付附注按披露表实际内容出行
（`note_dynamic_rows` 去全空行、`note_row_title_library` 按标题插回、`note_dynamic_segments` 按内容出段）。
统一刷新的 `refresh_notes` 步骤直接调离屏刷新 `run_headless_refresh`，与附注页「🔁 全部刷新」、`TRIAL_BALANCE_UPDATED`
触发的离屏任务同一写入口。关联写回的审定行沿用前端存储键与行结构（`rowId` / `category` + 金额字段），披露 builder 无需改动即可读到新增分组。

## 6.1 关联清单（R5.5）

`backend/scripts/gen/gen_wp_table_linkage_inventory.py` 输出 `backend/data/wp_table_linkage_inventory.json`（`--check` 幂等）：
81 个 D~N 主编码，现算审定合计来源分布 anchor 51 / key 8 / rows 7 / unavailable 4 / key+unavailable 3 / fixed_rows 3 /
rows+unavailable 2 / by_mode 1 / dynamic_rows 1 / sections 1；已关联 1（H1）。守卫：已关联数只升（≥1）、读不到审定合计数只降（≤9）。

## 7. 验证

- 后端：各模块单测（SQLite）+ 真 PG 用例（来源写入与试算表重算同事务、锁、幂等）；变异：删记录器调用、
  改关联判据、改步骤依赖各自应红。
- 前端：面板单测 + 区域 vue-tsc；浏览器实测用【测试】项目。

## 8. D1 应收票据链路修复（样板，2026-12-07）

### 8.1 复盘结论（修复前）

| 环节 | 修复前 | 修复后 |
|---|---|---|
| 明细表 → 审定表 | 前端打开 D1-1 才同步；不打开页面库里不跟明细 | 后端 `formula_hub/linkage_d1.py` 逐函数移植 `syncD1DerivedIntoRows`（中枢「底稿表间关联」步骤 + D1 保存事件），明细条目缺失时落四表种子；逐格四态不覆盖人工值 |
| 调整表 → 审定表 | 只有「带入调整」弹窗手工分配；页面开着时浏览器事件 | 已审批调整由后端自动带入分配无歧义的部分（`d1_adjustment_bringin.py`，台账 `D1-adj-central-applied` 防重复；审批 / 撤回事件触发）；弹窗不再列出已带入组 |
| 审定表 → 披露表主表 | 前端读审定表；后端推送 `D1.note.main` 读 D1-2 明细 ⇒ 两条写入路径口径不同，推送拥有格还会盖掉同步值 | 后端主表推送改读审定表模型（`d1_disclosure_extract.adjudication_totals`，前端 `readD1AdjudicationTotals` 的移植，夹具对拍）；动态票据种类（信用证）补行，合计含它 |
| D1 其他底稿 → 披露表子表 | 权威模板这些子表无跨表公式，平台全靠手工录入 | 20 条推送规则 `D1.disc.{soe,listed}.*`（可编辑三态），从 D1-12 / D1-8 / D1-7 / D1-15 / D1-4 / D1-16 / 审定表取数写 `D1-disc-*`；来源无数据不写 |
| 披露表 → 附注 | 离屏刷新 `buildD1SyncPayload` 推全部子表（已通） | 不变；后端写出的子表经契约用例证明前端认得、能推到附注 |

**两条附注写入路径**：同一节附注（国企 八、4 / 上市 五、4）的 `sub_table_data` 有两个写入方——①离屏 / 披露页
同步（`sync-from-workpaper`，写全部子表，主表取审定表）；②公式推送 `D1.note.main`（只写主表六列，归属矩阵把这六列判给
推送，同步后 `reapply_pushed_cells` 把推送值重放回来）。修复前②读明细表，审定表上录的调整进不了附注且盖掉①的正确值；
现在两条同读审定表模型。

**子表取数口径**（`d1_disclosure_extract.TABLES`）：质押 ← D1-12 按票据类型汇总质押金额；背书贴现 ← D1-8 两区票面金额按是否
终止确认分列；转应收 ← D1-7 逾期行的逾期转应收金额；单项计提（期末）← D1-15 单项区；变动表 ← D1-4（本期调整并入计提，
收回并入转回，「其他」按披露减项轧差使期末 = D1-4 期末审定）；转回 / 核销 ← D1-16；核销金额 ← D1-4 核销合计（无 D1-4 取
D1-16）；分类表 ← 审定表（只在全部按组合计提、且审定表坏账 = D1-4 合计时取数）。上市单项上年末、组合明细（ECL 无银承
/ 商承之分）保持手工。

**真库结论（重药安徽，回滚事务实测）**：主表三类（含信用证期初 55,021,577.23）合计期末 20,209,198.18 / 期初
131,550,200.96 与试算表一致；变动表、核销金额由 D1-4 种子取数写出；分类表因 D1-4「按票据种类小计」未填（审定表坏账 0
≠ D1-4 合计 1,162,288.03）不写并告警；其余子表来源底稿为空，跳过并写明原因。

### 8.2 推广到其他科目的修复步骤

每个科目按下面顺序做，每步都要有代码证据，不凭命名推断：

1. **盘点链路**：读该科目前端组合函数，列出 审定表 / 明细表 / 调整表 / 披露表各子表的存储键（`item_id`）、行结构、
   派生口径（哪些列落库、哪些读时现算），以及权威模板（`backend/wp_templates/`）各 sheet 的跨表公式。
2. **查后端现有路径**：`formula_push_rules.json` 里该科目的规则、binding 的 `note_rows` 读哪张表；
   `note_write_ownership_matrix.json` 里附注各格归谁；离屏 provider（`components/workpaper/headless/providers/*`）
   与 `buildXSyncPayload` 读哪些键。凡同一附注格有两个写入方且读的不是同一份数，就是要修的口径分叉。
3. **真库核对**：查该科目各存储键在真库的实际形态与条数（`checklist_responses`、`disclosure_notes.table_data` 的
   `sub_table_data` / `_tables`），确认哪些子表有来源数据。
4. **明细 → 审定表**：结构是通用「分组求和 + 补行」的登记进 `wp_table_linkage.json`；前端已有完整同步逻辑（如
   四态覆盖）的，写专用处理器（`HANDLERS`）逐函数移植，配前后端对拍夹具（前端 vitest 用真函数生成）。
5. **审定表 → 附注主表**：附注主表推送改读审定表模型（与披露表主表同一来源），动态行标 `dynamic_row` 补行。
6. **底稿 → 披露子表**：逐张子表找来源底稿，写 `disclosure_value` 式的取数函数（产出与前端持久化行同形），
   登记可编辑推送规则（`stage=source`、`policy=editable`、`kind=derivation`，按附注模板只写一版）；来源无数据不写。
   用后端生成的夹具跑前端真组合函数 + `buildXSyncPayload` 做契约用例。
7. **调整 → 审定表**：只自动带入分配无歧义的已审批调整，台账防重复，弹窗排除已带入组；有歧义的留给手工。
8. **种子与并发写**（复盘二，§8.3）：种子落库必须带「上次种子」记录，否则四表重导后明细冻结；后端写入会被不带版本校验的
   前端整批保存冲掉的格，记写入检查点；底稿侧任何后端写入（关联 / 披露子表）之后，附注刷新在推送前先跑底稿阶段。
9. **扫「可推导却要录入」的格**（复盘三，§8.4）：逐 sheet 列出模板的录入格（无公式的金额格），逐个问「它能不能从本表或
   别的表已有的明细算出来」。典型是**第二维度小计**：明细按 A 维度拆（如计提方法），小计按 B 维度拆（如票据种类），模板因
   明细行没有 B 维度列只好让人再录一遍。做法：给明细行加 B 维度属性（显式选择 > 行名写明 > 只有一个候选时推断），小计
   = 同属性明细行逐列求和（SUMIF 等价），前后端各一份并对拍；推断不出的行**不计入、单独点名**，不按比例分摊（没有审计依据）；
   小计区界面改只读，旧的录入值不再作取数源（只为 OO 静态区与后端读取保存派生值）。
10. **复核表间公式，不只逐行对拍**：除明细 → 审定表的逐行同步外，把模板里的跨 sheet 引用（`='某表'!B23`）、勾稽格
   （R22 = R23 + R24 这类）、期初列逐个对到平台实现，列出「已实现 / 只实现一半（如只有期末差异）/ 未实现」；模板自身的
   错误（区间漏行、少一类、精度不一、引用序号列）登记进 `scripts/fix/fix_template_formula_defects.py` 或本设计，
   不在平台侧悄悄绕开。
11. **验证**：单测 + 推送端到端（SQLite 真 ORM，含人工改过不覆盖）+ 磁盘变异全红 + 与 HEAD 基线 worktree 比失败集合 +
   真库回滚事务实测 + 区域 vue-tsc；生成物 `--check`（推送覆盖率、独占键、关联清单）。

### 8.3 D1 复盘二（2026-12-07）：发现与修复

| # | 问题 | 修复 | 守卫 |
|---|---|---|---|
| 1 | 四表种子落库后，渲染时的临时种子不再触发（`_has_persisted`），四表重导后 D1-2 / D1-4 停在旧数 | `linkage_d1.plan_seed`：旁路条目 `D1-seed-meta` 记上次落库种子的规范串（`seed_canonical`：只比有内容的字段，零 / 空不算，金额按分取整）；条目缺失 / 全零骨架 / 现值仍等于上次种子而新种子变了 ⇒ 换新；现值与上次种子不同（有人改过）⇒ 不动 | `test_seed_*`、`test_link_writes_seed_meta` |
| 2 | 审定表保存不带版本校验：页面拿旧数据整批保存（`flushAdjItems`）会冲掉后端刚带入的 AJE / RJE，台账仍记已带入 ⇒ 调整丢失 | 台账加写入检查点 `_cells = {"rowKey\|field": [写前值, 写后值]}`；现值 = 写前值 ⇒ 补回差额（结果 `restored`）；现值既非写前也非写后 ⇒ 接受为人工修改并停止跟踪。前端 `readD1CentralAppliedGroupIds` 跳过 `_` 开头的键，手工带入原样保留检查点 | `test_stale_page_overwrite_is_restored`、`test_user_edit_after_bringin_is_accepted`、`d1CentralAppliedLedger.spec.ts` |
| 3 | 附注推送读的是推送前的底稿：同一次推送写的 `D1-disc-*`、关联写的审定表要晚一轮才进附注；底稿保存触发的推送不排附注刷新 | ①附注刷新准备阶段（`pull_sections` phase=prepare / all）先跑已登记的底稿关联，再只推底稿规则（`engine.run(..., note_stage=False)`），推送前先提交关联写入；②`triggers.on_workpaper_saved` 推送写了 `*-disc-*` ⇒ `enqueue_note_refresh`；③关联处理器（底稿保存 / 调整审批撤回）写了审定表 ⇒ 同样排刷新。都 fail-open；引擎写入不发 `WORKPAPER_SAVED`，不回环 | `test_prepare_*`、`test_workpaper_saved_disclosure_write_enqueues_note_refresh`、`test_linkage_handlers_enqueue_*`、`test_note_stage_false_pushes_workpaper_only` |
| 4 | 变动表把 D1-4 期初调整轧进「其他」、D1-4 与 D1-16 核销合计不一致时无人知晓 | `d1_disclosure_extract.disclosure_warnings` → 推送告警（不阻断） | `test_disclosure_warnings_*` |
| 5 | 已知限制：`useD1Disclosure` 只在挂载时读一次行；披露页开着时后端写了子表，用户在旧数上编辑后会变成人工值 | **已按设计关闭（2026-12-12 收口）**：宿主订阅 `formula.pushed`（commit 0437ff2f7，2026-12-09 落地）→ 提示条「后台已按公式推送更新 N 项数据」→ 用户点「载入最新数据」走 `reload()` + `dataEpoch` 整体重挂 ⇒ 子表重读；切 sheet 兜底 `reload({onlyIfChanged})`；`rawEventRecovery` 正式登记 `manual_dirty_safe_reload`（不静默覆盖用户正在编辑的内容，设计选择非缺陷） | `d1-push-notice` data-testid + `useD1FormData.reload/dataEpoch` |

**限制**：问题 2 的检查点只覆盖「台账键在页面打开时还不存在」的情况；页面打开时台账已存在，旧页面会连台账一起存回旧版，
下次关联把该组当成未带入、在旧值上重新带入，结果同样正确。根治仍是审定表保存改 CAS。

**真库（重药安徽，回滚事务）**：关联写 D1-2 / D1-4 种子 + `D1-seed-meta` + 审定表；再跑 `unchanged`；告警
「审定表坏账准备期末 0.00 与 D1-4 坏账准备合计 1,162,288.03 不一致」。共享库未执行 V285（`formula_value_provenance` 缺表），
来源记录按设计 fail-open 只记日志。

**推广要点**：已并入 §8.2 第 8 步。

### 8.4 D1 复盘三（2026-12-07）：「按票据种类小计」改为推导 + D1 公式全面复核

**D1-4 的结构**：明细按计提方法拆（R13–16 单项、R18–21 组合），R22 合计；R23/R24「按票据种类小计」（银承 / 商承）在模板里是
录入格（B/C/D、F–J、L/M 手填，只有 E/K/N 是公式），因为明细行没有票据种类列。D1-1 审定表坏账区直接引用它
（`B12='D1-4'!B23`、`F12=K23`，第 13 行取 R24）。⇒ 审计员要把同一笔坏账按另一维度再录一遍，录错就是审定表坏账与 D1-4
合计对不上。

**修复**：明细行加「票据种类」列（`noteType`，下拉候选 = D1-2 的票据种类）。小计 = 同种类明细行逐列求和
（前端 `deriveD1NoteTypeRows`，后端 `linkage_d1.derive_note_type_rows`，夹具 `d1_adjudication_sync_parity.json` 对拍）。
行归类次序：显式选择 > 行名含种类（取最长命中）> D1-2 只有一种票据有余额；显式选了 D1-2 没有的种类、或都判不出 ⇒ 未归类，
不计入小计，勾稽提示与推送告警点名这些行。界面小计区只读、去掉删行；D1-1 坏账区与附注主表都从派生值取；后端关联写回
`D1-bd-notetype-rows`（只为 OO 静态区与后端读取，旧录入值不再作取数源）；OO 侧对 R23/R24 的编辑会被派生值覆盖
（契约模式不改，改了要换契约身份并重发布）。否决：保留手工录入；按原值比例分摊（没有审计依据）；允许 D1-2 没有的种类（D1-1 无落点）。

**真库（重药安徽，回滚事务只读探针）**：种子组合行「按组合计提」期末 1,162,288.03、期初 3,037,132.25，D1-2 有银承 / 商承 /
信用证三类余额 ⇒ 判不出种类，未归类；`provision_gap` 报「D1-4 有 1 行明细没有票据种类（按组合计提），未计入按票据种类小计」。
即：这家要由审计员在 D1-4 明细行选一次票据种类，之后小计、审定表、附注自动跟随，不再录第二遍。

**D1 公式复核（模板 vs 平台）**：

| 类别 | 项 | 现状 |
|---|---|---|
| 未实现 / 只实现一半 | D1-1 期初试算表差异（E19/E20） | 只有期末差异（`useD1Adjudication.trialBalanceDiff`），期初未比 |
| | D1-13 G48–G50 检查比率 | 平台未核对 |
| | D1-6 B21 四问 IF 与 `determineReportItem` 字符串匹配 | 未逐分支核对 |
| 重复录入 | D1-3 与 D1-2 | 无勾稽 |
| | D1-12 质押与 D1-7 O 列 | 未推导 |
| | D1-15 | 只从 D1-4 预填 |
| | D1-8 | 可从 D1-7 导入 |
| | D1-16 转回 / 核销与 D1-4 | 同步按钮补列（`patchD1PortfolioChangeColumns`）+ 推送告警，已缓解 |
| 模板缺陷 | D1-1 第 8/9、12/13 行只有两类票据 | B10/B14 漏 D1-2 R12 财务公司（平台按动态类别补行） |
| | D1-1 D12/D13/H12/H13 | 未链接 |
| | D1-4 | 无财务公司行；无 R22 = R23 + R24 勾稽（平台已加） |
| | D1-7 Q 列 | 期初只取上年；SUMIFS 只覆盖两类 |
| | D1-13 G48 与 G49/G50 | 取整精度不一、无 IFERROR |
| | D1-15 H25 | 求和区间含序号列 |
| | 披露分母 | 上市 C53:C61 用 $B$47、国企 C16/C18，待核 |
| 已修 | `fix_template_formula_defects.py` §2-12 / §2-20 / §2-21 | — |
| 已核对无误 | D1-4 G/J 对应 | G ↔ `currentOther`、J ↔ `currentRecovery`（按加减方向，见 `phase5_d1_04_bad_debt.py`） |

上表「未实现 / 重复录入 / 模板缺陷」各项未在本轮修，按 §8.2 第 9、10 步另立任务。

### 8.5 D1 复盘四（2026-12-07）：票据种类按实际内容出行 + §8.4 复核表逐项收口

**原则**：票据种类不写死银承 / 商承。D1-2 的种类（模板三个固定行 + 按客户科目表出现的信用证等）是唯一来源，
其余各表的候选、分组、小计都从它取（`readD1Categories` / `readD1NoteTypeOptions` / `matchD1NoteTypeCategory`，
后端 `linkage_d1.read_categories` 同口径）。模板预置但本项目没有数的「财务公司承兑汇票」不进审定表和附注。

| # | 表 | 修复 | 守卫 |
|---|---|---|---|
| 1 | D1-2 | 🔴 同步契约的行身份原为 `key`、A 列 json_key 为 `noteType`，写入方落库的是 `rowId` / `category` ⇒ 对任何真实载荷都抛错，整册 OO 投影失败（守卫因真库无载荷列为 UNVERIFIABLE，长期没被发现）。改为 `rowId` + `category`；固定行 = 模板三行（银承 / 财务公司 / 商承，与 D1-1 引用 R11/R13 对齐），其余种类插在固定行之后；前端 `normalizeD1CategoryRows` 与种子 `D1_FIXED_CATEGORY_ROWS` 同序 | `test_d102_real_frontend_payload_projects_and_round_trips_extra_note_types`、`test_d102_is_stable_key_fixed_rows_not_dynamic` |
| 2 | D1-6 | 🔴 业务模式判定与模板 B21 分支不一致 ⇒ 按模板四问 IF 逐分支重写（`determineBusinessMode`），四问全空返回空 | `useD1FormulaEngine.spec.ts` |
| 3 | D1-1 | 🔴 前端「调整分录创建 → 写 D1-1 AJE」把未审批草稿记入、贷方符号反、重复发布累加，且与后端带入重复计数 ⇒ 删除该路径，只留后端 `d1_adjustment_bringin`（已审批、有台账）与手工分配 | — |
| 4 | D1-1 | 期初试算差异（模板 E19 / E20 = E18 − E19）：render 下发 `tb_opening_amount`（`trial_balance.opening_balance` 1121 − 1231-01 期初，与期末同为净额），审定表显示期初 / 期末两组核对，手工值 `D1-adj-tb-amount-prior` 优先；导入导出「试算平衡表数」行的期初列落同一键；期初与期末一样进公式管理：Tier A 预设 + 推送规则 `D1.adj_tb_amount_prior` = `TB('1121','年初余额') - TB('1231-01','年初余额')`（可按项目改写，试算表更新时推送；render 的 `tb_opening_amount` 只作公式缺失时的回退） | `test_net_tb_amount_nets_opening_balance_too`、`d1DynamicNoteTypes.spec.ts` |
| 5 | D1-3 ↔ D1-2 | 合计勾稽：期初审定 G21 ↔ E14、期末审定 O21 ↔ K14（全部种类，不受搜索过滤） | `d1DetailCrossChecks` + spec |
| 6 | D1-12 ↔ D1-7 | 质押票据金额 H18 ↔ 备查簿「是否质押 = 是」的票据金额（两个分桶，不计小计行） | 同上 |
| 7 | D1-13 | 检查比例 R48~R50：账面取 D1-2 合计（本期增加 / 本期减少 / 期末审定），检查金额取凭证检查借方 / 贷方与期后检查合计，账面为 0 留空、4 位小数；原「核查笔数 (G32) / 核查金额合计 (H32)」标注错格，已去掉 | 同上 |
| 8 | D1-8 | 从备查簿导入只带截止日尚未到期的票据（模板 W：`IF(I<$B$10,0,…)`），到期日没填的仍带入；替换已有行前确认，提示跳过张数 | 同上 |
| 9 | D1-7 | 存储仍按 OO 两个受管区分桶（区一银承，区二其余全部种类），展示 / 小计 / 未到期汇总按实际票据种类分组；新增行按种类下拉；年初余额 Q 改为「截止年之前收到」（原式只取上一年，漏两年前的票） | 同上 |
| 10 | 附注 | 分类表按每个实际种类出「按组合计提-{种类}」行（前端 `withCategoryClassRows`、后端 `d1_disclosure_extract._class`，原先遇到第三种票据整表不取数）；国企账龄对其他种类出小计行 | `test_class_rows_add_one_row_per_actual_note_type` |
| 11 | 明细表下拉 | 背书 / 贴息 / 质押 / 监盘 / 抽凭 / 核销的票据种类候选改读 D1-2（`useD1NoteTypeOptions`） | — |

**模板修订**（`fix_template_formula_defects.py` §2-34~§2-39，`--check` 通过，模板哨兵 `6d834112…` → `c149b1a9…`，契约 / golden /
快照 / manifest slice / 三参 PREV 定位表随改）：D1-7 Q13:17、Q19:23；D1-15 H25 清空；D1-13 G48~G50 → `IF(E=0,"",ROUND(F/E,4))`；
D1-3 K21 补 `SUM`；上市附注 C53~C61 分母改 `$B$62`、B58 / D58 = 两类合计；国企 C16~C18 改 `$B$18`、C23~C25 改 `$B$25`。

**未做（框架限制）**：OO 侧固定区插行 —— D1-1（两行固定，E19 / I19 在插入点下方）、D1-4 R23/R24、D1-7 两区按种类分节，
插行引擎遇插入点下方有静态字段即拒（`contract_static_row_below_insertion`），需要「相对标记行定位的静态字段」能力。
在此之前：HTML 侧按实际种类展示与计算；OO 侧 D1-7 非银承都在「商业承兑汇票」区（合计正确、区名不准）；D1-1 OO 两行
只显示银承 / 商承；模板 SUMIFS H29:I32 仍只两类。

**真库（重药安徽，只读）**：render 下发期初 TB 净额 128,513,068.71（1121 期初 131,550,200.96 − 1231-01 期初 3,037,132.25）；
浏览器（拦截全部写请求）看到期初差异 3,037,132.25，正是 D1-4 未归类的组合行期初坏账 —— 与 §8.4 一致，选一次票据种类即消。
已按新契约重发布（用户放行）：`republish_entry_from_template.py` 直接跑会因冻结 bundle 仍是旧契约被拒（`StaleAdapterError`），须用 `fix_d1_republish_representation.py` 先发新 template / instrumentation / contract / bundle 再发新版（revision 10→11）；整册真栈门通过，界面恢复「在线编辑」，提示 OO 真实验收证据待按新身份重录。

**验证**：后端 D1 相关 1111 例与基线逐例比对新增失败 0（基线 62 例预存红不变）；前端 1292 例新增失败 0；磁盘变异 11 / 11 红、
阴性对照绿；区域 vue-tsc 相对基线新增 0；生成器 / store 双向 / coverage_guard 通过。`gen_template_formula_parity.py --check`
在基线上就崩（B22A-4-1 sheet 名带空格，`source_ref` 不匹配 ⇒ 行号 0），不在本轮范围。

### 8.6 D1 复盘五（2026-12-09）：公式管理里看得到 D1 每个值的来源

**评估结论（修复前，现读代码 + 共享库只读 + admin 调 GET 接口）**：后端链路能从四表刷到附注，但公式管理里看不到 D1 的来源。

| # | 问题 | 修复 | 守卫 |
|---|---|---|---|
| 1 | 选中行只对报表行设来源目标，底稿 / 推送 / 附注域后端有接口、前端没接 | 「数据链路」页签按底稿列出已有来源的值（新端点 `GET …/formula-hub/sources?wp_id=`：底稿关联值 + `wp_id` 为本底稿或规则编号以本底稿编码开头的推送目标），点一行在下方看来源；D1 节点点「试算平衡表数」两行（推送独占）即以 push 域为目标（Tier A 绑定带 `push_addr_id`）；查试算表科目改为从试算表选 | `FormulaHubPanel.spec.ts`、`FormulaManagerPageWiring.spec.ts`、`test_sources_endpoint_requires_membership` |
| 2 | 附注主表来源只有一条「派生 d1_note_main」，追不到审定表 | D1 附注取数行 emit 本格输入（`wp-item:D1-adj-rows:{gross|bd}-{种类}:{期间}-aud#note:{行}.{期间}`）；`persistence.rule_inputs` 按附注目标标记只给本格（合计格取同一期间全部），并把本底稿条目引用换成 `wp:{wp_id}:…` 值键；底稿没打开过时合计行取试算表，记 TB 输入；披露子表记取自哪几张底稿表（`WP_TABLE`，`d1_disclosure_extract.TABLE_SOURCES`） | `test_note_inputs_are_scoped_to_their_cell_and_bound_to_paper`、`test_note_cell_traces_back_to_detail_row` |
| 3 | 底稿域只记「审定表期末未审 = 明细合计」一类 | 新模块 `formula_hub/d1_value_sources.py`（`link_d1` 末尾写入）：D1-2 / D1-4 明细行 ← 四表叶子（行内容与本次种子相同，`d1_detail_seed.seed_sources` 同一口径给逐行叶子）或手工录入；审定表各票据种类期初 / 期末 未审 ← 明细行或人工覆盖、审计调整 / 重分类 ← 台账记录的已审批分录组（带分录编号）+ 手工差额、审定 = 三分量；展示名写进定义快照（`definition_snapshot.label`），来源查询优先用它 | `test_detail_row_equal_to_seed_points_to_four_table_leaf`、`test_unadjusted_follows_detail_and_audited_sums_parts`、`test_overridden_unadjusted_is_manual`、`test_adjustment_cell_points_to_approved_group_and_manual_rest` |
| 4 | 推送来源把预载的每个科目每一列都记成输入（期末公式也列年初、本期发生额） | `FormulaSources.context_for(context, expression)` 按公式里的 `TB(…)` / `SUM_TB(…)` 引用只记被引用的科目 × 列（`PREV(TB(…))` 不算本年）；解析不出引用照旧全记；5 个 binding 调用点传表达式 | `test_tb_references_only_referenced_columns`、端到端用例断言 D1.adj_tb_amount 输入只有期末余额 |
| 5 | 试算表「年初余额」输入被映射到审定数记录（点开是期末审定数的来源） | 年初 / 期初列不可再追溯（没有分量记录） | `test_upstream_marks_opening_and_workpaper_tables_not_drillable` |
| 6 | Tier B 说明过期（仍写按「银行」/「商业」匹配、锚点 `bank|commercial`） | 改为按 D1-2 实际票据种类出行、坏账按明细行票据种类求和 | — |
| 7 | 关联落种子只看子开关，与渲染种子（主 ∧ 子）门控不一致 | `_seed_missing_details` 改主 ∧ 子 | — |

**链路**：附注格（push 域）→ D1-1 审定表期末审定（wp 域）→ 期末未审 / 审计调整 / 重分类 → D1-2 / D1-4 明细行 → 四表叶子科目（「查四表」跳查账）；调整格 → 分录组。D1 试算平衡表数（push 域）→ 试算表审定数（tb 域）→ 四个分量 → 未审数 → 四表叶子。

**限制**：值来源在「底稿表间关联」运行时写入（统一刷新、D1 保存、调整审批 / 撤回）；没运行过的项目清单为空，面板提示先刷新。D1-2 行内容与本次种子不同即记手工录入（审计员改过一格也算）。年初余额没有分量记录，链路到试算表年初余额为止。共享库至今没跑过关联与新推送规则（`formula_value_provenance` 0 行），真实数据上的端到端走查待用户放行写库后做。

### 8.7 共享库统一刷新实测（重药安徽 2025，2026-12-09，用户放行）

**做法**：刷新前把受影响的 8 张表按项目全文备份（`backend/backups/anhui_hub_refresh_before_20261209.json`，row_to_json）；
以 admin 提交默认步骤（重算试算表、生成报表、底稿表间关联、公式推送、附注从底稿披露表刷新；不含生成附注、公式运行时）；
前后逐行对比。

**单向核对**（附注只接收、不回写）：试算表 / 调整分录 / 底稿主表 0 行改动；报表只更新来源记录（金额不变）；底稿条目改动只有
D1 关联（四表种子 + 审定表）、H1 关联、E1 推送，全是「四表 / 试算表 → 底稿」方向；附注 71 节改动来自推送与离屏同步。
代码侧同样单向：离屏执行器写请求名单只有取数 / 披露同步 / 重算端点（`headlessWriteAllowlist`）。

**实测发现并修复**：

| # | 问题 | 修复 |
|---|---|---|
| 1 | 离屏执行器构建产物过期（D1 前端改过未重建）⇒「附注从底稿披露表刷新」失败 | 重建执行器（`dist` 不入库） |
| 2 | 🔴 D1-4 组合坏账没选票据种类 ⇒ 审定表坏账 0 ⇒ 附注主表逐种类坏账写 0、合计坏账按 0 重算：账面价值合计 20,209,198.18 ≠ 报表 19,046,910.15（刷新前附注取试算表是对的） | `_d1_note_rows_from_entries`：坏账对不上（`provision_gap`）时逐种类坏账 / 账面价值不写并给原因，另出合计行直接写 D1-4 合计（= 试算表）；附注合计回到 19,046,910.15 / 128,513,068.71，与报表一致 |
| 3 | 附注主表金额带浮点尾数（12460611.290000021） | 推送与前端 `buildD1SyncPayload` 主表都按分取整 |
| 4 | 统一刷新把公式推送标成「已跳过」：推送摘要里 `skipped` 是跳过的格数（95），按真值判；重试还会把它当未完成重跑 | `refresh.run_refresh` 只认 `skipped is True` |
| 5 | 来源链在为 0 的格上断（审定表坏账 0、信用证期末 0 不记录；试算表调整分量为 0 没有记录）⇒ 点开 404 | 审定表有这一行的全零格也记，坏账 0 的原因写成「说明」；为 0 的试算表分量不给「继续追溯」 |

**结果**：附注 八、4 银行承兑汇票期末 → D1-1 审定 → 未审 → D1-2 明细行 → 四表 1121.01；合计 → 三个种类审定 + D1-4 坏账明细 → 四表 1231.01；
试算平衡表数 → 试算表审定数 → 未审数 → 四表叶子，全程无 404（`trace` 只读探针）。

**仍需审计员处理**：D1-4 那 1 行按组合计提的坏账要选票据种类（期初有银承 / 商承 / 信用证三种余额，平台不按比例分摊）。
选之前附注逐种类坏账为 0、合计取 D1-4，附注表内逐行之和与合计账面价值差 1,162,288.03；D1-1 期初 / 期末试算核对差异
3,037,132.25 / 1,162,288.03 同因。

**范围外观察（未改）**：每次离屏刷新先由前端同步写合计、再由推送重放，D1 / D2 / F2 等合计格每轮都记一次写入（终态正确）；
G2 与 G3 同写 八、9 合计（0 与 290,885,933.03）、K3 与 M1 同写 八、42 合计，同一轮内互相覆盖；D2 推送合计 597,623,623.29 与
前端同步 650,427,062.83 不一致；E1 其他货币资金期初按叶子口径取 0（试算表 1012 父级 6,000,001.09、下级全 0），与报表一致。

### 8.8 D2 应收账款链路（2026-12-09，按 §8.2 推广；共享库重药安徽实测）

**盘点（§8.2 第 1~3 步）**：D2-1 审定表在前端读时由 D2-2 `D2-detail-rows` 按 `creditRiskClassification` SUMIF 现算，没有持久化的审定行；
坏账取 D2-3 `D2-bd-{individual|aging|customer}-rows` 固定小计行。附注 八、5 / 五、5 主表（账龄表）两个写入方：离屏同步写账龄段与结构行，
推送 `D2.note.main` 写小计 / 减：坏账准备 / 合计（试算表 1122 / 1231-02）。安徽：1260 行明细全部未填信用风险组合方式（D2-1 分类行全 0），
没有 D2-3 行，账龄只有期初 1年以内 8,667（期初合计 527,338,132.41）。

| # | 问题 | 修复 | 守卫 |
|---|---|---|---|
| 1 | 🔴 离屏刷新把 八、5 合计写成 650,427,062.83（= 小计 + 坏账准备），推送随后改回 597,623,623.29：前端载荷「小计」没标合计行，同步后 `reapply_pushed_cells` 用 `note_writer.total_formula` 朴素求和（跳过合计行、把「减：坏账准备」当明细加） | `total_formula` 改按 `note_total_terms` 构成求值（新 `resolved_total`：构成里的小计先按自己的构成重算、明细全空再用格里的数，`fixed` 指定直接用格值的行；判不准仍退回旧求和）；`reapply_pushed_cells` 把推送写的小计当数据格恢复、合计构成里固定它；前端 `buildD2SyncPayload` 给「小计」「1年以内小计」标 `is_total` + `row_type: subtotal`（与附注模板同）。三个有附注的项目推送 dry-run 新旧口径逐格比较：差异只有浮点尾差（固定资产合计 31221226.549999997 → 31221226.55） | `test_aging_subtotal_contra_total_keeps_subtotal_minus_provision`、`test_total_formula_subtracts_contra_row_after_subtotal`、`d2NoteSectionMap.spec`；变异 5 条全红 |
| 2 | 审定表页与披露表两套 D2-1 口径：页面「明细优先」，披露表 `adjudicationForDisclosure` 「手工优先、明细兜底」（`\|\|`）⇒ 页面上看不到的旧手工值进附注 | 新 `d2AdjudicationModel.readD2AdjudicationTotals`（纯函数）两处同读；后端移植 `formula_hub/d2_adjudication.py`，夹具 `d2_adjudication_parity.json` 前后端逐值对拍（含 JS `parseFloat` / 真值 / 旧列名 S·Z·AA / 坏 JSON） | `d2AdjudicationParity.spec.ts`、`test_d2_adjudication.py` |
| 3 | 附注主表只读试算表，来源只有一条「派生 d2_note_main」 | `formula_hub/d2_note_main.py`：审定表模型完整（明细都分了类、D2-3 有小计行）⇒ 小计 = D2-1 原值审定、坏账 = D2-3 小计行、合计 = 二者之差，逐格记输入（小计 ← 各分类审定，坏账 ← 各区小计，合计 ← 两者）；不完整 ⇒ 仍取试算表（与报表同数，不按不完整的审定表写 0），来源记 1122 / 1231-02 与原因，推送告警点名 | `test_d2_push_note.py` 两例 |
| 4 | 公式管理看不到 D2 底稿值从哪来 | 「底稿表间关联」登记 D2（处理器 `d2_adjudication` → `linkage_d2.link_d2`，只记来源、不写底稿、状态恒 unchanged）；`d2_value_sources`：D2-1 各分类各期间 未审 / 调整 / 审定 ← D2-2 分类汇总（列金额最大的 30 行）或手工、原值合计、净值、D2-3 各区小计；D2-2 明细合计 ← 试算表 1122（一致时）或「录入 / 导入，差 X」；未分类行在分类未审上写明行数与金额 | `test_note_cell_traces_through_d2_1_to_detail_and_trial_balance`；关联清单 linked 3 → 4 |
| 5 | 1260 行逐行下拉选信用风险组合方式不现实 | D2-2 工具栏「设置未填的 N 行」（选定一类、确认后一次落库；已填的行不变）；平台不按金额 / 比例推断 | `d2TbReconciliationBasis.spec` 新例 |

**模板复核（§8.2 第 10 步，D2-1 / D2-3）**：

| 类别 | 项 | 现状 |
|---|---|---|
| 已实现 | D2-1 F/G/H 8~11 = SUMIF(D2-2 AI, 类, S / Z / AA)、E = B+C+D、I = F+G+H、J、K（变动率） | 模型与模板同式；分类严格相等（「账龄组合 」带空格不算） |
| 平台推导（模板为录入） | D2-1 期初未审 B8~B11 | 取 D2-2 同分类期初审定；期初调整只取手工 |
| | D2-1 二、坏账准备 15~19 | 取 D2-3 三区小计行（模板手填） |
| 未实现 | D2-1 R12「……组合」第四类 | 平台只有三类 |
| 已补（§8.9） | D2-1 E52 / E53 期初试算差异 | 推送规则 `D2.adj_tb_amount_prior` |
| | D2-1 R28~R51 账龄组合原值 / 坏账 / 净值分段 | 页面原已有附表，但取全部行且读不到 nested 账龄（恒 0），§8.9 修正 |
| 结构差异 | D2-3 模板两段（单项 / 信用风险组合）、平台三个存储键 | 已知（`phase5_d2_03_bad_debt.py`） |
| 已核对无误 | D2-3 K = B + SUM(F:G) − SUM(H:J)、N = K + L + M、R22 = R12 + R17 | `useD2BadDebt.recalcRow` 同式 |

**共享库实测（重药安徽 2025，用户放行；备份 `backend/backups/anhui_d2_refresh_before_20261209.json`）**：默认五步全部完成；
D2 关联 unchanged、来源 22 条，原因「1260 行未填信用风险组合方式（期末审定合计 624,025,343.06）」；附注 八、5 小计 / 坏账 / 合计
624,025,343.06 / 26,401,719.77 / 597,623,623.29（期初 527,338,132.41 / 12,052,106.46 / 515,286,025.95），与报表一致；按离屏载荷形态
在回滚事务里调一次 `sync_from_workpaper`，同步后合计直接是 597,623,623.29（§8.7 观察里的 650M 来回写已消除）。单向：底稿条目、试算表、
底稿主表 0 改动，报表只更新生成时间与来源记录、金额 0 改动。接口追溯：小计 → 试算表 1122 → 未审 → 四表叶子（1122.01 / .04 / .21），
合计 → 1122 + 1231-02，均带原因说明，无 404。

**仍需审计师处理**：D2-2 选定信用风险组合方式（一次设置即可）、填 D2-3 坏账准备明细；之后附注主表自动改读审定表。账龄段（D2-2 账龄列）
四表没有维度可取，平台不臆造，需审计师填写或另做序时账账龄分析。

### 8.9 D2 续：期初试算差异、账龄附表、测试数据实测（2026-12-09）

**测试数据（用户 2026-12-09：账龄按 5 年段、明细账龄主要为 1 年；账龄 / 票据种类 / 信用风险组合方式测试时默认选一个，
只为测公式管理，审计师实际编制按实际填写）**：安徽 2025 账龄配置 D2 由 3 年段改为 5 年段（平台 PUT 接口）；D2-2 1260 行按 rowId
哈希写入信用风险组合方式（约 5% 单项计提、10% 客户类型组合、其余账龄组合）与 5 年段账龄（期末未审 / 期末审定 / 期初审定同一规则，
约 80% 1年以内，其余五段在期末、期初都有金额，逐行各段之和 = 该行金额）；D2-3 按试算表 1231-02 期初 / 期末生成三区坏账（单项 10%、
账龄组合 70% 按 5 段、客户类型组合 20%，合计 = 试算表）；D1-4 那行按组合计提默认「银行承兑汇票」。写前备份：
`backend/backups/anhui_d2_detail_rows_before_test_aging_20261209.json`、`anhui_d2_d1_test_seed_before_20261209.json`。

| # | 问题 | 修复 | 守卫 |
|---|---|---|---|
| 1 | D2-1 只有期末试算差异，模板 E52 / E53 期初未做（§8.8 复核表） | 推送规则 `D2.adj_tb_amount_prior` = `TB('1122','年初余额') - TB('1231-02','年初余额')` 写 `D2-adj-tb-amount-prior`（Tier A 预设、锚点登记、推送独占键同步）；审定表显示期初净值审定 / 期初试算平衡表数 / 差异，没写入时不比 | `test_d2_subtraction_uses_only_subcode`、`d2TbReconciliationBasis.spec` 期初例 |
| 2 | 🔴 `useD2CrossSheet` 把 D2-2 行映射成旧扁平字段、丢了 nested 账龄 ⇒ D2-1「账龄组合列示」与 D2-5 账龄分布在现行存储下恒 0（附注账龄另读原始行，不受影响） | 映射带上 `agingPrior / agingCurrent / agingAudited` | 同上，变异「映射丢 nested」红 |
| 3 | D2-1 账龄组合附表取全部明细行的账龄（含单项 / 客户类型 / 未分类），小计与上表账龄组合（模板 R35 vs R10）对不上 | 新 `agingGroupFromDetail` 只取「信用风险组合方式 = 账龄组合」的行 | 同上 |
| 4 | D2 附注载荷金额带浮点尾数（510369332.3699999），与推送值差一个尾差就被当成「被改过」、同步后合计按尾差值重算 | `buildD2SyncPayload` 末尾按列定义把金额列按分取整；D1 分类子表推送行同样取整 | `d2NoteSectionMap.spec` 取整例 |
| 5 | 公式管理看不到 D2-2 账龄（附注账龄段的来源） | `d2_value_sources.aging_records`：按项目账龄配置逐段记期末审定 / 期初审定（列金额最大的 30 行），各段之和与合计不一致另记差额说明 | `test_aging_records_sum_segments_and_name_the_gap` |

**实测（两轮统一刷新，备份 `anhui_d2_aging_refresh_before_20261209.json` / `…refresh2…`）**：五步全部完成；D2 审定表模型完整
⇒ 附注 八、5 小计 / 坏账 / 合计改按审定表（624,025,343.06 / 26,401,719.77 / 597,623,623.29，期初 527,338,132.41 / 12,052,106.46 /
515,286,025.95，与报表一致）；六个账龄段期末、期初都有数且之和 = 小计；分类表三类与 D2-1 一致；D1 选了票据种类后 八、4 银承坏账
1,162,288.03，逐行之和 = 合计。单向：试算表 / 调整 / 底稿主表 0 改动、报表金额 0 改动；第二轮底稿条目 0 改动。接口追溯：附注小计 →
D2-1 三分类期末 / 期初审定 → 未审 → D2-2 分类汇总 → 明细行；坏账 → D2-3 小计；期初试算平衡表数 → 1122 / 1231-02 年初，0 个 404。

**验证**：后端 260 文件 4818 例（3 红：2 例 PBT 需真库、`test_d2_import_export` HEAD 同红），前端 137 文件 1306 例全绿，变异 8 / 8 红，
区域 vue-tsc 候选与 HEAD 同为 1114 条（改动文件 9 = 9，均为原有）。

**范围外发现（未改）**：`PUT /api/projects/{id}/aging/config` 只校验登录、不校验项目成员（任一登录用户可改任一项目账龄配置）。

### 8.10 D2 复盘：测试数据覆盖了公式管理的哪些格（2026-12-09）

用户 2026-12-09「账龄配置接口不需要修。你继续修复 D2 底稿，注意刚才的底稿明细行的测试填充，主要验证公式管理功能，你再复盘下」。
按「附注 八、5 每一格 → 公式管理能不能刷新、能不能看到来源」逐表核对，复盘矩阵：

| # | 表 / 格 | 复盘前 | 处置 |
|---|---|---|---|
| C | 八、5 由离屏同步写的格（账龄段、分类表、变动表、单项明细、核销、前五名…） | 🔴 溯源停在「底稿披露表同步」，看不到底稿口径与上游；公式管理只有附注公式格（`_formula_provenance`）有来源 | **已修**：见下 |
| D | 单项计提明细 · 账面余额 | 🔴 恒 0：`deriveIndividualRows` 写死「账面余额两期都要人工填」，而 D2-2 同名「单项计提」行就是它 | **已修**：取 D2-2 同名单项行期末 / 期初审定（同名多行相加，组合行不算）；没有同名单项行仍为 0 并在来源里写明 |
| E | 前五名 | 🔴 空：只认 D2-5 前十名（纯手工录入） | **已修**：前十名没录时按 D2-2 客户期末审定取前 5 名（同额按名称排序），坏账准备取 D2-3 同名单项子行；组合计提客户没有逐户坏账准备 ⇒ 0，来源写明需人工填 |
| F | 国企「组合计提项目：…」分表 | 只能在披露表手工「加组合」 | 未改：模板分表名是按客户类型（中央企业 / 海外企业）划的组合，与 D2-3 三区不是一一对应，平台不猜 |
| G | 测试数据自洽 | D2-3 单项区只有 2 个子行（D2-2 有 70 户单项）；变动表核销 245,700.02 而核销明细表空 | **已补**（只为测公式管理）：单项子行覆盖 70 户，坏账按各户审定余额占比分摊（最大余数法，合计逐分 = 原小计）；D2-11 补 1 行核销 245,700.02（账龄组合户），备份 `anhui_d2_g_seed_before_20261209.json` |
| H | 调整分录 → D2-1 | 安徽 0 条调整，D2 没有后端带入（D1 有） | 未测、未做：登记为后续（需有调整的项目实测） |
| I | 四表 → D2-2 | 只有前端「从余额表导入」，统一刷新不重算 D2-2（D1 有四表种子 + seed-meta） | 未做：登记为后续 |

**缺口 C 的修法**（`formula_hub/d2_note_sync_sources.py`，由 `linkage_d2` 调用）：

1. 按披露表同一口径（`useD2DisclosureNote` 取数 + `d2DisclosureDerive` 派生）算出每个金额格应有的值，记来源
   `wp:{底稿}:note-sync:{附注子表名}|{行名}:{列}`（键生成 `value_provenance.note_sync_key`，溯源同一函数）；上游指向 D2-2 账龄段、
   D2-1 分类审定、D2-3 小计 / 变动列（新记 `D2-bd:{区}:current-provision|reversal|writeoff`）已有的值键，可一路追到试算表；
   披露表手工覆盖（`D2-disc-{口径}-overrides`）记「披露表手工覆盖」并附自动取数时的值，披露表自己录的明细行记「披露表录入」；
   金额全 0 的明细行不记（同步时 `prune_empty_rows` 不让它进附注）；比例 / 损失率等百分比列不记；本底稿不再产生的旧记录下次关联时删掉。
2. 只读底稿条目、不读附注：关联在「附注从底稿披露表刷新」之前跑，此刻附注可能还是上次同步的值；比对放在溯源时做。
3. `note_cell_sources.diagnose_cell`：投影格按表名 / 行名 / 列查回这条记录，返回 `sync_origin`（底稿口径、值、上游），
   「底稿披露表同步」一步补上底稿口径；附注当前值与底稿推算差一分以上 ⇒ 冲突 `sync_differs`（人工 / 锁定 / 整节覆盖不报）。
   查来源记录放保存点里，表不存在只当没有记录。
4. 单元格溯源弹窗嵌公式管理的统一来源面板（`FormulaValueSourcePanel`），从附注格「继续追溯」到 D2-2 明细行；
   公式管理底稿来源清单把 `:note-sync:` 单列一组「同步到附注」。

**实测（共享库重药安徽 2025，刷新前备份 `anhui_note_8_5_before_sync_sources_20261209.json`）**：两轮统一刷新均成功；八、5 投影表
178 个金额格中 171 个有底稿来源、与附注当前值 0 处不一致，其余 7 个是只能手工录的表（转回累计计提、终止确认、其他组合方法）的合计格；
`cell-sources` 与 `formula-hub/source` 0 个 404；单项计提明细 46 户（70 户中金额全 0 的 24 户不进附注）账面余额改为 D2-2 审定、
前五名按 D2-2 取 5 户合计 194,261,392.03、核销明细 245,700.02 与变动表一致。单向：试算表 / 调整 / 底稿主表 0 改动，报表只有生成
时间与运行号变化（金额 0 改动），第二轮底稿条目 0 改动（第一轮 D1 披露表一条按分取整后更新，属底稿内部关联）。浏览器（拦截全部
写请求）：附注 八、5 账龄表「1年以内（含1年）」期末格右键溯源 → 底稿取数「D2-2 各行期末审定账龄「1年以内」之和」→ 继续追溯到
D2-2 明细行（648 行有数，列金额最大的 30 行），控制台 0 错误。

**验证**：后端 188 文件 3599 例（7 红：`test_d2_import_export` HEAD 同红、PBT 与 5 个 `_pg` 用例需真库），前端 398 文件 4781 例
全绿（之后只改了后端清理旧记录 / 跳过全 0 行，D2 相关 22 例复跑通过）；磁盘变异 后端 10 + 前端 5 全红（其中 1 条首轮存活，补断言后转红）；区域 vue-tsc 改动文件 3 条错误均在未改动行（HEAD 既有）。

**仍未做**：H 调整分录带入 D2-1、I 统一刷新重算 D2-2 四表种子、F 组合计提分表、D2-5 前十名仍是手工录入（前五名已不依赖它）、
转回明细的累计计提列不记来源。

### 8.11 D2 逐项修复与复盘（2026-12-09~10）

用户 2026-12-09「你根据建议逐一修复，修复后再复盘下，是否还有修改的地方，修改后你一定要满意才行」。按 §8.10 的「仍未做」与复盘建议逐项修：

| # | 问题 | 处置 |
|---|---|---|
| J | 附注同步来源（§8.10 C）是后端照前端口径重写的，没有对拍；百分比列、分类表「其中」子行、1年以内小计、手工表的格没有来源；同名行（继续涉入两行同名）键撞 | **已修**：前端 `d2NoteSyncParity.spec.ts` 经真实 `d2HeadlessProvider` 生成夹具 `d2_note_sync_parity.json`（6 例：国企 / 上市、5 年段 / 3 年段 / 自定义拆 1年以内、覆盖、披露表录入行、组合分表、手工表、同名行），后端 `test_d2_note_sync_parity.py` 双向核对（每条记录对得上载荷某格；载荷每个金额 / 百分比格都有记录，豁免清单为空）；`d2_note_sync_sources` 重写 + 新 `d2_note_sync_lists`；同名第 n 行键为 `行名#n`（`note_cell_sources._row_identity` 同规则）；国企单项合计计提比例原写死 0，改按合计算 |
| I | 统一刷新不重算 D2-2 | **已修**：`d2_detail_seed` 按客户名跟随四表，只动「期初未审 / 借方 / 贷方」三列；种子记录 `D2-seed-meta`；手工改过 / 同名多行 / 人删掉的行不动；四表读取另开会话（共享件失败会 rollback 整个会话）；写入走底稿 CAS。首次跟随时与四表不一致又没有种子记录的行按手工算，来源说明点名并给入口：D2-2「从余额表导入」检测到不一致时问一次是否用余额表覆盖（原来只补空格，改不回跟随） |
| H | 已审批调整分录不进 D2 | **已修**：后端 `d2_adjustment_bringin`：1122 已审批分录组只在科目名 / 摘要恰好写到一个 D2-2 客户（被更长名包含的短名不算）时写该客户行 AJE / RJE，台账 `D2-adj-central-applied`（与 D1 同形 + 写入检查点 `_cells`），撤回 / 金额变化按差额冲回；读调整失败整步不做（按空列表算会冲回已带入的）；`ADJUSTMENT_LINKED["D2"]`。前端 D2-1「带入调整」原写审定表分类格，D2-2 有行时这些格不参与 SUMIF ⇒ 带入后什么都没变，改为选 D2-2 客户行（`d2DetailBringIn`），猜不到留空不兜底；弹窗合计只算选了目标的分录，没选的点名「本次不带入」，空格常显占位文字。新增 D2-3「带入调整」（1231-02 坏账准备-应收账款，贷方为正；目标 = 子行，分类没子行时选小计行；台账 `D2-bd-adj-central-applied`）。带入只改调整与期末审定，审定账龄不推算，前后端都提示到 D2-2 分配 |
| K | 审定表与试算表不一致（调整没分配 / 试算表还没按调整重算）时附注主表跟审定表 | **已修**：`d2_note_main.tb_gap` 不一致 ⇒ 附注主表按试算表（= 报表）列示并告警写明差额与原因 |
| L | 公式管理里 D2 附注子表的公式看不到也改不了 | **决定不改推送规则**：D2 披露表是读时现算 + 用户覆盖，改成推送规则会有两个写入方（D1 的 `disc` 规则同为派生类，公式本身同样不可改写）。可见性：来源清单加「口径」列、按类别 / 关键字筛选、「共 N 项」，覆盖格说明里写恢复入口 |
| M | D2-5 前十名纯手工 | **已修**：「从 D2-2 带入」（与前五名兜底同序，保留已录信用期 / 逾期，金额按分取整） |

**实测**：①共享库重药安徽统一刷新：D2 `unchanged`（只写 `D2-seed-meta`，1260 户与四表逐户全等）；试算表 / 报表 / 底稿主表 / 调整 0 改动；八、5 249 / 249 个格有来源、0 处不一致、0 个 404；来源清单 310 项均带口径。②回滚事务（安徽 0 条调整，插一组 AJE「应收账款-万春街道新苑社区卫生服务一站」12,345.67）：带入该客户行，审定 3,000 → 15,345.67；再跑 `unchanged`；撤回审批后冲回 3,000；试算表未重算时 `tb_gap` 告警「差 12,345.67」；回滚后持久化 0 变化。③浏览器（拦截写请求，调整列表用假数据）：D2-1 弹窗按客户名猜中、可搜「阜阳市人民」1 条命中、带入后审定表分类调整列随 D2-2 变化；D2-3 弹窗选「按账龄组合 · 1年以内」带入 8,000，小计跟着变；D2-5 带入前 10 名；D2-2 余额表不一致时弹确认；公式管理「数据链路」关键字筛选、占比格追溯到分子 / 分母；控制台 0 错误。

**验证**：后端 251 文件 4999 例通过，22 红均在 HEAD 干净检出同红（调整导出 / 导入 / 状态机 / D4-4 / D2 导入导出既有失败，`d2_sync_retirement` 9 例因 HEAD 仍跟踪 `d2_sync_router.py`，PBT 与集成用例需真库）；前端 545 文件 6842 例 0 失败；磁盘变异 30 / 30 红；区域 vue-tsc 改动文件相对 HEAD 新增 0；离屏执行器已重建。

**仍未做**：D2-3 调整的后端自动带入（坏账调整一般不写客户，只做了手工带入）；调整带入后审定账龄不推算；组合计提分表（§8.10 F）；来源清单按键名排序（同一附注表的合计行可能排在客户之间，用筛选定位）。

### 8.12 D1 / D2 再复盘（2026-12-10，承接 `adjustment-detail-dimensions`）

用户 2026-12-10「继续，你满意不 D1\D2」。§8.11「仍未做」的前两项已由 `adjustment-detail-dimensions` 交付
（D2-3 调整按明细维度后端带入、账龄段推到审定账龄）。复盘时发现后端写入与开着的页面之间还断一环：

| # | 问题 | 处置 |
|---|---|---|
| 1 | 公式中枢关联 / 调整带入 / 明细跟随四表写了底稿，**不通知开着的页面**（只有公式推送发 `formula.pushed`）：审批调整时 D1 / D2 开着，页面一直显示旧数，审计员在旧数上改完保存才发现 | `table_linkage.broadcast_linked`：底稿保存、调整审批 / 撤回、统一刷新的关联步、附注刷新准备阶段，**提交之后**发 `formula.pushed`（`stages: ['linkage']`、`wp_ids`、`changed_items`，只含写了条目的底稿；通知失败不抛）。D1 宿主原有提示条按 `D1-` 前缀直接生效 |
| 2 | D2 没有后台更新提示，保存被 CAS 拒（409 / 428）时只弹「保存失败，请稍后重试」—— 重试必然同样失败，是死路 | 新 `useLinkagePushNotice`：D2 宿主订阅 `formula.pushed`（`D2-` 前缀），提示「后台已更新本底稿 N 项」；保存冲突转成红色提示「刚才的修改没保存」。「载入最新数据」先放弃这几条的本地修改、只重载这几条（其余未保存的编辑保留），各页随 `epoch` 重挂重读 |

**验证**：后端 `tests/formula_hub` + 附注刷新 1550 passed；新增后端 2 例（广播只含写了条目的底稿、通知在提交之后）+ 前端 4 例；
磁盘变异 10 / 10 红（首轮 1 条存活：fixture 缺「有底稿 id 但没写条目」的结果，补后转红）；前端相关 400 文件 5446 例 0 失败；
区域 vue-tsc 改动处 0 新错；浏览器（拦截写请求）重药安徽 D2-1 / D2-2 / D2-3 在新容器内正常渲染、控制台 0 错误。

**仍未做 / 不做**：组合计提分表（§8.10 F，模板按客户类型分的组合与 D2-3 三区不一一对应，不猜）；来源清单按键名排序
（来源记录不存行序）；H1 / I1 宿主还没接后台更新提示（后端已发事件，接法同 D2）；D1-4 按组合计提行选票据种类仍是审计员操作。

### 8.13 重药安徽调整分录端到端测试（2026-12-10）

用户 2026-12-10「你可以先编制相关底稿表，假设一个口径……目标主要是测试公式管理」。在重药安徽按测试口径编 8 组调整（AJE 7 / RJE 1，
带客户 / 账龄 / 计提方式 / 类别维度，含新客户插行、不带维度按摘要猜、不带类别不猜、跨 D1 / D2 重分类），以临时编制人经平台接口
新建 → 提交 → 批准 → 统一刷新，核对后撤回 → 删除，测试前全文备份逐值对比复原。

**推送结果（批准后）**：D2-2 老客户 AJE +15,000 / RJE −10,000、账龄 1 年以内随动；新客户「【测试】新增客户甲」按调整插行；
不带维度的组按摘要定到阜阳市人民医院 +3,000；D2-3 账龄 1-2 年 +3,000、单项 临泉县中医院 +1,000，小计跟随；D1 银承 RJE +10,000；
H1 运输设备 +8,000、不带类别的组跳过并写「不猜」；I1 审定表插「专利权」行 +6,000；试算表调整列与分录一致、来源追到分录组；
附注（`sub_table_data` 投影）八、4 合计 20,219,198.18 / 八、5 合计 597,639,623.29 / 八、22 固定资产 23,139,361.79 / 八、27 原价
期末 4,906,426.62；开着的 D2 页面提示「后台已更新本底稿 5 项数据」，「载入最新数据」后消失。撤回后上述全部冲回，插的行删掉。

| # | 问题 | 处置 |
|---|---|---|
| 1 | I1 主表规则地址写章节名「无形资产」，章节里的子表键是模板表名「无形资产情况」：推送写入按 `_main_sub_table_name` 映射，同步后恢复推送格（`reapply_pushed_cells`）只认精确表名 ⇒ 打开 I1 披露页同步一次，原价合计退回底稿值 | `note_push_ownership._sub_table_key` 与 `locate_table` 同口径（精确优先、主表规则再映射、`.note.subtable_` 子表规则只认精确） |
| 2 | 贷方科目调整来源显示「-8,000 + -6,000 = 14,000」（分录组净额借 − 贷原样列出）；没有调整的贷方科目显示「-0.00」 | `value_provenance._directed_inputs`：各组之和与列值互为相反数才翻成列的方向；`_dec` 与重算循环去负零 |
| 3 | 底稿值来源只 upsert：调整撤回、插行删掉后，「D2-1 客户类型组合 · 期末审计调整 15,000」「D1 银承 · 期末重分类调整 10,000」仍列在公式管理底稿来源清单里，与表上的 0 对不上 | `value_provenance.prune_wp_values`：D1 / D2 记录器与通用表间关联按各自拥有的 `wp:{底稿}:{条目}:` 前缀删本次不再产生的键（D2 原有 note-sync 清理并入同一函数）；真库刷新后 8 条残留自动删除 |
| 4 | 附注 八、81「筹资活动产生的各项负债的变动情况」的「公允价值变动」列被写成与「期末余额」同一个数（短期借款 236,912,472.13）：绑定生成器把表头含「公允价值」的列识别为 `fair_value` 并按试算表期末余额取数；九、5 三个公允价值层次列同样各写一遍余额。今天离屏执行器重建后附注刷新链首次跑通才暴露，与测试分录无关 | `scripts/generate_note_template_bindings.py`：`fair_value` 改为手工占位（试算表给不出公允价值变动 / 层次拆分），重生成绑定（仅 208 处 fair_value 格由试算表改手工）；守卫 `test_fair_value_columns_never_take_trial_balance_balance` |

**验证**：`tests/formula_hub` + 附注推送 / 同步 + 绑定 + 试算表 1603 passed；磁盘变异 M1~M10 + 绑定文件回退共 11 条全红（首轮 M2 /
M3 / M9 存活：子表规则分支没有用例、`_directed_inputs` 没接到重算集成用例、H1 插行带 `detailMissing` 本就不记来源 ⇒ 补用例后转红）。
清理后底稿条目 / 试算表 / 报表 / 附注 / 来源记录与测试前逐值一致（八、81 除外，见下）。

**残留（如实）**：8+3 组调整分录与明细为软删、11 条复核任务仍是 `approved` / `withdrawn`（撤回复核与删除分录都不改任务状态，
任务列表按 `pending` 过滤，界面不显示）；临时编制人软删（分录 `created_by` 引用）；I1 测试明细与关联生成的条目、三个底稿的调整带入台账
（只剩写入检查点）、测试新增的 26 条来源记录没有删除接口，按备份直接删除（删前存 `tmp_formula_test/cleanup_backup.json`）。

**待用户定**：①八、81「公允价值变动」列已写入的错值（重药安徽、和平物流、甲测试上海分公司、【测试】安徽链路复刻 4 个项目各 4 行）——
绑定已改手工后刷新不再写，但也不会清掉已写的值，需要一次性清理；②损益类调整不进资产负债表「未分配利润」（BS 未分配利润取
`TB('4104')` 且账已结平，调整 6602 / 6702 后资产与负债和权益差 3,500 = 损益调整净额；权益变动表用 `ROW('IS-019')` 已变）；
③H1 / I1 附注变动表只读明细表，不吸收审定表调整（八、22 同一章节内「固定资产」与「固定资产情况」账面价值差 8,500）。
**运维缺口**：前端改动后离屏执行器构建产物过期，附注刷新全部失败（本次 28 个任务），须手工重建。

### 8.14 公式变动才改数据 / 浮动行列 / 未分配利润 / H1·I1 变动表（2026-12-10）

用户 2026-12-10「按理都是通过公式管理功能来刷新数据……除非公式变动才会覆盖数据」「合计行的预设公式应该保留吧，最多是 0」
「注意对预留浮动行或浮动列在求和求差的过程中如何处理，并考虑动态，比如 excel 中就可以实现」。

**① 模板撤掉公式的自动格，刷新时清空**（`note_binding_retire`，`refill_sections` 调用）：原先刷新遇到没有公式的格一律保留原值，
八、81「公允价值变动」列在绑定改手工后错值刷新不掉。现在全部成立才清：绑定还在（读不到绑定文件不算撤掉）、格子显式 auto、
`_cell_meta.binding_id` 正是「章节.行名.列语义」、当前表头认出的列语义与元数据一致、附注公式与推送都没写过它。
同列合计格保留预设公式：有数的先置 0 再按剩下明细重算，原本空白的仍空白。4 个项目各刷新一次八、81，每个只改 4 格（该列 4 行），
合计列为 0。变异 11 / 11 红（首轮 R11「空白合计不补 0」存活，补用例；补的用例本身先写错过一次，基线不绿时变异「红」不算数）。

**② 浮动行 / 浮动列现状**（只登记，未改）：附注合计 / 小计每次按当前行数组现算构成（`note_total_terms.total_terms`，前后端同口径），
预设 `SUM(a:b, c)` 是执行时按结构生成的派生物、不落库 ⇒ 插行删行后自动跟随，与 Excel 区间随行扩展等价；底稿 HTML 合计是数组 computed 求和。
按行号 / 列下标写死、插删后会错位的：用户公式 `_user_formulas`（目标与表达式都是行号）、`_formula_provenance` / `_formula_last_values`
的键（不随插行迁移、旧键不清）、合并勾稽模式 A 的固定列下标 / 模式 B 按模板表头认列（列数与模板不符整章跳过、不提示）、
编辑器 `addColumn` 不重算合计、推送合计判不准时退回「合计行之前全部非合计行」。① 的判定按行名 + 表头语义认格，插列 / 移列对不上宁可不清。

**③ 未分配利润公式（待用户确认后再改）**：单体两套预设（`soe_standalone` BS-088 / BS-125、`listed_standalone` BS-088）现为
`TB('4104','期末余额')`。建议 = `TB('4104','期末余额') + Σ收益类(AJE调整 + RJE调整) − Σ费用类(AJE调整 + RJE调整)`，科目与利润表
各行取数同一组（收益 6001~6099 / 6101 / 6111 / 6113 / 6115 / 6117 / 6301；费用 6401~6499 / 6601~6604 / 6701~6702 / 6711 / 6801）。
在批准时的快照上用平台公式内核离线求值：旧 212,442,513.14 → 新 212,439,013.14，差 −3,500 正好补平资产与负债和权益差额。
前提与现公式相同（已结账，4104 已含本年未审利润）；合并口径不改（调整走差额表）。

**④ H1 / I1 变动表**：两张表由前端披露 builder 只读 H1-2 / I1-2 明细生成，审定表调整一处没读；附注公式取不到 HTML 底稿条目（`WP()` 只读
`parsed_data.cells`），底稿公式只认 Excel 格 ⇒ 现在接不进公式管理。I1 更糟：`I1.note.main` 把变动表四个合计行直接改成试算表数，
表内「期初 + 增 − 减 ≠ 期末」「Σ分类 ≠ 合计」。推荐照 D1 先例（`D1.disc.soe.movement` + `d1_disclosure_extract._movement`）：新增推送规则
`H1.disc.soe.movement` / `I1.disc.soe.movement`（底稿域、可编辑三态），后端按分类把审定表 aje + rje 计入本期增加 / 减少写底稿披露条目，
离屏同步带到附注；规则在公式管理「公式推送」页可看、可改、可停。约后端新增 2 个模块 + 改 `balance_adj` 与规则 json + 生成文件 + 对拍；
要先定：已存快照按人工值保留还是由规则首次接管、页面「取数」按钮改同一口径。
